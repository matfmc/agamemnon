"""Análise de processos de autoria desconhecida: termos, bens, minuta do edital e pontos de atenção.

    uv run python -m agamemnon.autoria transcrever <origem> --pasta <pasta> --rodada <nome> [--piloto 20] [--paralelo 6]
    uv run python -m agamemnon.autoria analisar    <origem> --pasta <pasta> --rodada <nome> [--piloto 20] [--paralelo 1]
    uv run python -m agamemnon.autoria docx        <origem> --pasta <pasta> --rodada <nome>

Três etapas, todas pelo `claude -p` com a assinatura do Claude (sem chave de API), e nenhuma vai ao SEI:

1. **transcrever** (Sonnet, em paralelo): cada PDF sem texto ou com texto incompleto (menos de
   `MIN_CARACTERES_PAGINA` por página) e cada imagem vira PNG por página (`imagens/<processo>/<SEI>/`),
   e o modelo transcreve as páginas pela ferramenta Read (`agente/autoria-transcricao.md`), com
   `[ilegível]` e `[incerto: ...]` onde tiver dúvida. Grava `transcricoes/<processo>/<SEI>.txt`.
2. **analisar** (Opus, um de cada vez por padrão): monta o pacote do processo (índice com cancelados e
   sem acesso, andamentos sem CPF, texto de cada documento, transcrições, coordenadas dos KML) e pede a
   análise no schema `agente/autoria-analise.schema.json`, com o prompt `agente/autoria-analise.md`.
   O modelo pode abrir as imagens das páginas transcritas para confirmar dado duvidoso.
3. **docx**: um documento só, com uma seção por processo (resumo, termos, minuta do edital, bens,
   conferências, decisão, pontos de atenção, saneamento).

Tudo fica em `<caixa>/autoria/<rodada>/`. As etapas são retomáveis: o que já tem transcrição ou
resposta não vai de novo. No limite de uso da assinatura, pausa e tenta de novo.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from . import config
from .caixa import _pasta
from .config import LOGS
from .diario import Diario
from .pacotes import entra
from .prescricao_revisao import CPF, PAUSA_LIMITE, LIMITE_PAUSAS, Pausa, _env_assinatura, ler_tabela_de
from .tabela import _mais_recente
from .visualizador import relocar

csv.field_size_limit(10 ** 9)

RAIZ = Path(__file__).resolve().parent.parent
PROMPT_TRANSCRICAO = RAIZ / "agente" / "autoria-transcricao.md"
PROMPT_ANALISE = RAIZ / "agente" / "autoria-analise.md"
SCHEMA = RAIZ / "agente" / "autoria-analise.schema.json"
MODELO_TRANSCRICAO = "sonnet"
MODELO_ANALISE = "opus"
MIN_CARACTERES_PAGINA = 500     # abaixo disso, o texto do PDF é tido como incompleto
MAX_PAGINAS = 40                # páginas transcritas por documento; o resto fica anotado
PAGINAS_POR_CHAMADA = 8
LADO_MAXIMO = 2200              # pixels do lado maior da página renderizada
TETO_DOC = 25_000
TETO_PACOTE = 320_000
TEMPO_LIMITE = 30 * 60
IMAGEM = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp"}
_I = re.IGNORECASE


# ---------------------------------------------------------------- comum

def _digitos(p: str) -> str:
    return re.sub(r"\D", "", p)


def _lista(da_caixa: Path) -> list[str]:
    arq = sorted(da_caixa.glob("processos-*.csv"))[-1]
    with arq.open(encoding="utf-8-sig", newline="") as f:
        return [l["processo"] for l in csv.DictReader(f, delimiter=";")]


def _alvo(da_caixa: Path, piloto: int, so: list[str] | None) -> list[str]:
    alvo = _lista(da_caixa)
    if so:
        so_d = {_digitos(s) for s in so}
        alvo = [p for p in alvo if _digitos(p) in so_d]
    return alvo[:piloto] if piloto else alvo


def _erro(destino: Path, p: str, msg: str) -> None:
    with (destino / "erros.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"processo": p, "erro": msg, "em": datetime.now().isoformat(timespec="seconds")},
                           ensure_ascii=False) + "\n")


def chamar(mensagem: str, sistema: str, modelo: str, pasta: Path, schema: str | None = None) -> tuple[dict | str | None, dict, str]:
    """(resposta, uso, erro). Só a ferramenta Read, e só na `pasta`. erro = 'limite' no limite de uso."""
    cmd = [config.claude_exe(), "-p", "--model", modelo, "--output-format", "json", "--no-session-persistence",
           "--tools", "Read", "--allowedTools", "Read", "--strict-mcp-config", "--setting-sources", "",
           "--system-prompt", sistema, "--add-dir", str(pasta)]
    if schema:
        cmd += ["--json-schema", schema]
    try:
        r = subprocess.run(cmd, input=mensagem, capture_output=True, text=True, encoding="utf-8", cwd=pasta,
                           timeout=TEMPO_LIMITE, env=_env_assinatura())
    except subprocess.TimeoutExpired:
        return None, {}, "tempo esgotado"
    bruto = (r.stdout or "").strip()
    try:
        saida = json.loads(bruto)
    except json.JSONDecodeError:
        texto = (bruto + " " + (r.stderr or ""))[-600:]
        return None, {}, "limite" if re.search(r"usage limit|rate limit|limit reached|429", texto, _I) else f"saída inválida: {texto}"
    u = saida.get("usage") or {}
    uso = {"custo_equivalente_usd": saida.get("total_cost_usd"), "duracao_s": round((saida.get("duration_ms") or 0) / 1000, 1),
           "turnos": saida.get("num_turns"),
           "entrada": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0),
           "saida": u.get("output_tokens", 0)}
    if saida.get("is_error"):
        msg = str(saida.get("result") or saida.get("api_error_status") or "")
        if saida.get("api_error_status") == 429 or re.search(r"usage limit|rate limit|limit reached|hit your limit", msg, _I):
            return None, uso, "limite"
        return None, uso, f"erro do modelo: {msg[:300]}"
    if not schema:
        return (saida.get("result") or "").strip(), uso, ""
    resp = saida.get("structured_output")
    if resp is None:
        try:
            resp = json.loads(saida.get("result") or "")
        except json.JSONDecodeError:
            return None, uso, "sem saída estruturada"
    return resp, uso, ""


def _repetir(fazer, pausa: Pausa, cont: dict, diario: Diario, pausas: int):
    """Chama `fazer()` até 3 vezes; no limite de uso, todos pausam juntos. Devolve (resposta, uso, erro)."""
    erro = ""
    for tentativa in range(3):
        pausa.esperar()
        if cont["parou"]:
            return None, {}, "parou"
        resp, uso, erro = fazer()
        if erro == "limite":
            pausa.limite()
            diario.diga(f"limite de uso da assinatura: pausa de {PAUSA_LIMITE // 60} min ({pausa.seguidas}ª)", nivel="aviso")
            if pausa.seguidas >= pausas:
                cont["parou"] = True
                return None, {}, "parou"
            continue
        if erro:
            continue
        pausa.ok()
        return resp, uso, ""
    return None, {}, erro


# ---------------------------------------------------------------- etapa 1: transcrição

def precisa_transcrever(d: dict) -> bool:
    if not entra(d) or not d.get("arquivo"):
        return False
    ext = (d.get("extensao") or "").lower()
    if ext in IMAGEM:
        return True
    if (d.get("tipo_arquivo") or "").upper() != "PDF":
        return False
    pags = int(d.get("paginas") or 0)
    if "PRECISA" in (d.get("ocr") or ""):
        return True
    return pags > 0 and int(d.get("caracteres") or 0) / pags < MIN_CARACTERES_PAGINA


def renderizar(arquivo: Path, pasta: Path) -> tuple[list[Path], int]:
    """Páginas em PNG (até MAX_PAGINAS). Devolve (imagens, total de páginas do documento)."""
    pasta.mkdir(parents=True, exist_ok=True)
    prontas = sorted(pasta.glob("p*.png"))
    if arquivo.suffix.lower() in IMAGEM:
        from PIL import Image
        destino = pasta / "p001.png"
        if not destino.exists():
            img = Image.open(arquivo)
            img.thumbnail((LADO_MAXIMO, LADO_MAXIMO))
            img.convert("RGB").save(destino)
        return [destino], 1
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(arquivo))
    total = len(pdf)
    if len(prontas) >= min(total, MAX_PAGINAS):
        return prontas[:MAX_PAGINAS], total
    saida = []
    for i in range(min(total, MAX_PAGINAS)):
        destino = pasta / f"p{i + 1:03d}.png"
        if not destino.exists():
            pg = pdf[i]
            w, h = pg.get_size()
            escala = min(3.0, LADO_MAXIMO / max(w, h))
            pg.render(scale=escala).to_pil().save(destino)
        saida.append(destino)
    return saida, total


def transcrever(origem: str, rodada: str, piloto: int, paralelo: int, so: list[str] | None, pasta: str | None,
                pausas: int = LIMITE_PAUSAS) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    destino = da_caixa / "autoria" / rodada
    destino.mkdir(parents=True, exist_ok=True)
    documentos = config.OMNIUS_DADOS / "documentos"
    diario = Diario("agamemnon", LOGS, tarefa=f"Autoria desconhecida · transcrição das imagens · {origem}",
                    unidade="documentos", etapas=["Escolher documentos", "Transcrição pelo modelo", "Resumo"],
                    destino=str(destino), config={"Modelo": f"{MODELO_TRANSCRICAO} (claude -p, assinatura)",
                                                  "Paralelo": str(paralelo)})
    try:
        alvo = _alvo(da_caixa, piloto, so)
        procs = ler_tabela_de(_mais_recente(da_caixa, "tabela-processos-*.csv", "a tabela de processos"), set(alvo))
        tarefas = []
        for p in alvo:
            for d in sorted(procs[p]["documentos"], key=lambda d: int(d.get("ordem") or 0)):
                if precisa_transcrever(d):
                    tarefas.append((p, d))
        feitos_antes = [t for t in tarefas if (destino / "transcricoes" / _digitos(t[0]) / f"{t[1]['sei']}.txt").exists()]
        pendentes = [t for t in tarefas if t not in feitos_antes]
        diario.inicio(f"{len(alvo)} processos, {len(tarefas)} documentos sem texto ou com texto incompleto; "
                      f"{len(pendentes)} a transcrever", etapa=0)
        sistema = PROMPT_TRANSCRICAO.read_text(encoding="utf-8")
        pausa, trava = Pausa(), threading.Lock()
        cont = {"feitos": len(feitos_antes), "erros": 0, "custo": 0.0, "parou": False}

        def um(p: str, d: dict):
            if cont["parou"]:
                return
            arq = Path(relocar(d["arquivo"], documentos))
            pasta_img = destino / "imagens" / _digitos(p) / d["sei"]
            try:
                imagens, total = renderizar(arq, pasta_img)
            except Exception as e:  # noqa: BLE001
                with trava:
                    cont["erros"] += 1
                _erro(destino, p, f"SEI {d['sei']}: não abriu o arquivo ({type(e).__name__}: {e})")
                return
            partes, uso_total = [], {"custo_equivalente_usd": 0.0, "duracao_s": 0.0}
            for ini in range(0, len(imagens), PAGINAS_POR_CHAMADA):
                lote = imagens[ini:ini + PAGINAS_POR_CHAMADA]
                msg = (f"Documento: {d.get('titulo')} (SEI {d['sei']}), {total} página(s) no total.\n"
                       f"Transcreva as páginas {ini + 1} a {ini + len(lote)}, nestes arquivos da pasta de trabalho:\n"
                       + "\n".join(f"- {i.name} (página {ini + k + 1})" for k, i in enumerate(lote)))
                resp, uso, erro = _repetir(lambda: chamar(msg, sistema, MODELO_TRANSCRICAO, pasta_img), pausa, cont, diario, pausas)
                if erro:
                    if erro != "parou":
                        with trava:
                            cont["erros"] += 1
                        _erro(destino, p, f"SEI {d['sei']}: {erro}")
                        diario.diga(f"{p} · SEI {d['sei']}: {erro[:120]}", nivel="erro")
                    return
                partes.append(resp)
                uso_total["custo_equivalente_usd"] += float(uso.get("custo_equivalente_usd") or 0)
                uso_total["duracao_s"] += float(uso.get("duracao_s") or 0)
            if total > MAX_PAGINAS:
                partes.append(f"=== observações ===\nSó as {MAX_PAGINAS} primeiras de {total} páginas foram transcritas.")
            saida = destino / "transcricoes" / _digitos(p)
            saida.mkdir(parents=True, exist_ok=True)
            (saida / f"{d['sei']}.json").write_text(json.dumps(
                {"processo": p, "sei": d["sei"], "titulo": d.get("titulo"), "paginas": total, "transcritas": len(imagens),
                 "modelo": MODELO_TRANSCRICAO, "uso": uso_total, "gravado_em": datetime.now().isoformat(timespec="seconds")},
                ensure_ascii=False, indent=1), encoding="utf-8")
            (saida / f"{d['sei']}.txt").write_text("\n\n".join(partes), encoding="utf-8")
            with trava:
                cont["feitos"] += 1
                cont["custo"] += uso_total["custo_equivalente_usd"]
                diario.andamento(f"{p} · {d.get('titulo')}", etapa=1, feitos=cont["feitos"], total=len(tarefas),
                                 erros=cont["erros"], contadores={"equivalente em US$ (não cobrado)": round(cont["custo"], 2)})

        diario.diga(f"{len(pendentes)} documentos para o {MODELO_TRANSCRICAO}, {paralelo} em paralelo", etapa=1)
        with ThreadPoolExecutor(max_workers=paralelo) as ex:
            for f in as_completed([ex.submit(um, p, d) for p, d in pendentes]):
                f.result()
        resumo = (f"{cont['feitos']} de {len(tarefas)} documentos transcritos, {cont['erros']} erros; "
                  f"equivalente a US$ {cont['custo']:.2f} pela tabela da API (pago pela assinatura)")
        if cont["parou"]:
            diario.fim(resumo + f" · parou no limite de uso; retome com --rodada {rodada}", feitos=cont["feitos"],
                       total=len(tarefas), erros=cont["erros"], ok=False)
            return 3
        diario.fim(resumo + f" · {destino}", etapa=2, feitos=cont["feitos"], total=len(tarefas), erros=cont["erros"])
        return 0 if not cont["erros"] else 2
    except Exception as e:  # noqa: BLE001
        diario.fim(f"falhou: {e}", ok=False)
        raise


# ---------------------------------------------------------------- etapa 2: análise

def _kml(arquivo: Path) -> str:
    """Nome, descrição e coordenadas dos KML (soltos ou dentro de ZIP/KMZ)."""
    textos = []
    try:
        if arquivo.suffix.lower() == ".kml":
            textos.append((arquivo.name, arquivo.read_text(encoding="utf-8", errors="replace")))
        elif zipfile.is_zipfile(arquivo):
            with zipfile.ZipFile(arquivo) as z:
                for n in z.namelist():
                    if n.lower().endswith(".kml"):
                        textos.append((n, z.read(n).decode("utf-8", errors="replace")))
    except (OSError, zipfile.BadZipFile):
        return ""
    saida = []
    for nome, t in textos:
        campos = []
        for tag in ("name", "description", "coordinates"):
            for m in re.findall(rf"<{tag}>(.*?)</{tag}>", t, re.S | _I):
                v = " ".join(re.sub(r"<[^>]+>|<!\[CDATA\[|\]\]>", " ", m).split())
                if v:
                    campos.append(f"{tag}: {v[:1500]}")
        saida.append(f"[{nome}]\n" + "\n".join(campos[:30]))
    return "\n".join(saida)[:6000]


def montar_pacote(proc: dict, destino: Path, documentos: Path) -> tuple[str, dict]:
    p = proc["processo"]
    docs = sorted(proc["documentos"], key=lambda d: int(d.get("ordem") or 0))
    partes = [f"PROCESSO {p} · tipo: {proc.get('tipo_processo') or '-'} · ano {proc.get('ano') or '-'} · "
              f"{len(docs)} itens na árvore · {len(proc['andamentos'])} andamentos · árvore coletada em "
              f"{proc.get('arvore_coletada_em') or '-'}", "",
              "== ÍNDICE DOS DOCUMENTOS · [ordem] SEI · título · data de entrada · formato · páginas · situação"]
    for d in docs:
        situ = d.get("situacao") or ""
        if d.get("inacessivel_por"):
            situ += f" ({d['inacessivel_por']})"
        partes.append(f"[{d.get('ordem')}] SEI {d.get('sei') or '-'} · {d.get('titulo') or '-'} · {d.get('data') or 'sem data'} · "
                      f"{d.get('formato') or '-'} · {d.get('paginas') or '-'} p. · {situ or '-'}")
    partes += ["", "== ANDAMENTOS (data e hora · unidade · descrição; CPF trocado por [CPF])"]
    for a in proc["andamentos"]:
        desc = CPF.sub("[CPF]", " ".join((a.get("descricao") or "").split()))[:300]
        partes.append(f"{a.get('data_hora') or '-'} · {a.get('unidade') or '-'} · {desc}")
    partes += ["", "== TEXTO DOS DOCUMENTOS (na ordem do processo)"]
    info = {"documentos": 0, "transcritos": 0, "sem_texto": [], "kml": 0}
    pasta_tr = destino / "transcricoes" / _digitos(p)
    for d in docs:
        if not entra(d):
            continue
        cab = f"\n--- [{d.get('ordem')}] SEI {d.get('sei')} · {d.get('titulo')} · {d.get('data') or 'sem data'}"
        tr = pasta_tr / f"{d.get('sei')}.txt"
        arq = Path(relocar(d.get("arquivo") or "", documentos)) if d.get("arquivo") else None
        if tr.exists():
            imgs = destino / "imagens" / _digitos(p) / str(d.get("sei"))
            nimg = len(list(imgs.glob("p*.png")))
            partes.append(f"{cab} · fonte: transcrição por modelo · imagens das páginas: {imgs}\\p001.png"
                          + (f" a p{nimg:03d}.png" if nimg > 1 else "") + f"\n{tr.read_text(encoding='utf-8')[:TETO_DOC]}")
            info["transcritos"] += 1
        elif arq and arq.suffix.lower() in (".zip", ".kmz", ".kml"):
            k = _kml(arq) if arq.exists() else ""
            if k:
                partes.append(f"{cab} · fonte: coordenadas e textos do KML\n{k}")
                info["kml"] += 1
            else:
                partes.append(f"{cab} · anexo compactado sem KML legível")
        else:
            t = ""
            if d.get("texto"):
                tp = Path(relocar(d["texto"], documentos))
                t = tp.read_text(encoding="utf-8", errors="replace").strip() if tp.exists() else ""
            if t:
                fonte = "texto do SEI" if (d.get("formato") or "").startswith("documento_sei") or (d.get("extensao") or "") == ".html" \
                    else "texto do PDF"
                corte = f" · cortado em {TETO_DOC:,} de {len(t):,} caracteres" if len(t) > TETO_DOC else ""
                partes.append(f"{cab} · fonte: {fonte}{corte}\n{t[:TETO_DOC]}")
            else:
                partes.append(f"{cab} · sem texto disponível ({d.get('tipo_arquivo') or d.get('formato') or '-'})")
                info["sem_texto"].append(d.get("sei"))
        info["documentos"] += 1
    texto = "\n".join(partes)
    if len(texto) > TETO_PACOTE:
        texto = texto[:TETO_PACOTE] + "\n[pacote cortado no limite de tamanho]"
    info["caracteres"] = len(texto)
    return texto, info


def analisar(origem: str, rodada: str, piloto: int, paralelo: int, so: list[str] | None, pasta: str | None,
             pausas: int = LIMITE_PAUSAS) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    destino = da_caixa / "autoria" / rodada
    for sub in ("pacotes", "respostas"):
        (destino / sub).mkdir(parents=True, exist_ok=True)
    documentos = config.OMNIUS_DADOS / "documentos"
    diario = Diario("agamemnon", LOGS, tarefa=f"Autoria desconhecida · análise dos processos · {origem}",
                    unidade="processos", etapas=["Montar pacotes", "Análise pelo modelo", "Resumo"],
                    destino=str(destino), config={"Modelo": f"{MODELO_ANALISE} (claude -p, assinatura)",
                                                  "Paralelo": str(paralelo)})
    try:
        alvo = _alvo(da_caixa, piloto, so)
        feitos_antes = {f.stem for f in (destino / "respostas").glob("*.json")}
        pendentes = [p for p in alvo if _digitos(p) not in feitos_antes]
        diario.inicio(f"{len(alvo)} processos; {len(pendentes)} sem análise", etapa=0)
        procs = ler_tabela_de(_mais_recente(da_caixa, "tabela-processos-*.csv", "a tabela de processos"), set(pendentes))
        sistema = PROMPT_ANALISE.read_text(encoding="utf-8")
        schema_txt = json.dumps(json.loads(SCHEMA.read_text(encoding="utf-8")), ensure_ascii=False)
        from jsonschema import Draft202012Validator
        validador = Draft202012Validator(json.loads(schema_txt))
        pausa, trava = Pausa(), threading.Lock()
        cont = {"feitos": len(alvo) - len(pendentes), "erros": 0, "custo": 0.0, "parou": False}

        def um(p: str):
            if cont["parou"]:
                return
            texto, info = montar_pacote(procs[p], destino, documentos)
            (destino / "pacotes" / f"{_digitos(p)}.txt").write_text(texto, encoding="utf-8")
            pasta_img = destino / "imagens" / _digitos(p)
            pasta_img.mkdir(parents=True, exist_ok=True)
            resp, uso, erro = _repetir(lambda: chamar(texto, sistema, MODELO_ANALISE, pasta_img, schema_txt),
                                       pausa, cont, diario, pausas)
            if erro:
                if erro != "parou":
                    with trava:
                        cont["erros"] += 1
                    _erro(destino, p, erro)
                    diario.diga(f"{p}: {erro[:120]}", nivel="erro")
                return
            problemas = [f"{'/'.join(map(str, e.path))}: {e.message}" for e in validador.iter_errors(resp)]
            registro = {"processo": p, "pacote": info, "uso": uso, "schema_ok": not problemas,
                        "problemas_schema": problemas[:10], "resposta": resp, "rodada": rodada,
                        "modelo": MODELO_ANALISE, "gravado_em": datetime.now().isoformat(timespec="seconds")}
            (destino / "respostas" / f"{_digitos(p)}.json").write_text(
                json.dumps(registro, ensure_ascii=False, indent=1), encoding="utf-8")
            with trava:
                cont["feitos"] += 1
                cont["custo"] += float(uso.get("custo_equivalente_usd") or 0)
                n_pontos = len(resp.get("pontos_atencao") or [])
                diario.andamento(f"{p}: {len(resp.get('termos') or [])} termos, {n_pontos} pontos de atenção, "
                                 f"confiança {resp.get('confianca')}", etapa=1, feitos=cont["feitos"], total=len(alvo),
                                 erros=cont["erros"], contadores={"equivalente em US$ (não cobrado)": round(cont["custo"], 2)})

        diario.diga(f"{len(pendentes)} processos para o {MODELO_ANALISE}, {paralelo} por vez", etapa=1)
        with ThreadPoolExecutor(max_workers=paralelo) as ex:
            for f in as_completed([ex.submit(um, p) for p in pendentes]):
                f.result()
        resumo = (f"{cont['feitos']} de {len(alvo)} processos analisados, {cont['erros']} erros; "
                  f"equivalente a US$ {cont['custo']:.2f} pela tabela da API (pago pela assinatura)")
        if cont["parou"]:
            diario.fim(resumo + f" · parou no limite de uso; retome com --rodada {rodada}", feitos=cont["feitos"],
                       total=len(alvo), erros=cont["erros"], ok=False)
            return 3
        diario.fim(resumo + f" · {destino}", etapa=2, feitos=cont["feitos"], total=len(alvo), erros=cont["erros"])
        return 0 if not cont["erros"] else 2
    except Exception as e:  # noqa: BLE001
        diario.fim(f"falhou: {e}", ok=False)
        raise


# ---------------------------------------------------------------- etapa 3: documento

def gerar_docx(origem: str, rodada: str, pasta: str | None) -> Path:
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Pt, RGBColor

    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    destino = da_caixa / "autoria" / rodada
    ordem = {_digitos(p): i for i, p in enumerate(_lista(da_caixa))}
    regs = [json.loads(f.read_text(encoding="utf-8")) for f in (destino / "respostas").glob("*.json")]
    regs.sort(key=lambda r: ordem.get(_digitos(r["processo"]), 10 ** 6))

    doc = Document()
    estilo = doc.styles["Normal"]
    estilo.font.name, estilo.font.size = "Calibri", Pt(11)
    doc.add_heading(f"Processos de autoria desconhecida · {origem}", level=0)
    aviso = doc.add_paragraph(
        f"Documento gerado por modelo de linguagem em {datetime.now():%d/%m/%Y}, para conferência. Os termos digitalizados "
        "foram transcritos por um modelo (Sonnet) e analisados por outro (Opus). Dados entre colchetes não puderam ser "
        "confirmados. Conferir no SEI antes de usar.")
    aviso.runs[0].italic = True

    doc.add_heading("Resumo", level=1)
    t = doc.add_table(rows=1, cols=5)
    t.style = "Light Grid Accent 1"
    for c, nome in zip(t.rows[0].cells, ("Processo", "Termos", "Pontos de atenção", "Saneamento", "Confiança")):
        c.text = nome
    for r in regs:
        x = r["resposta"]
        pts = x.get("pontos_atencao") or []
        graves = sum(1 for q in pts if q.get("gravidade") == "pode comprometer a instrução")
        linha = t.add_row().cells
        linha[0].text = r["processo"]
        linha[1].text = ", ".join(sorted({q["tipo"] for q in x.get("termos") or []})) or "-"
        linha[2].text = f"{len(pts)}" + (f" ({graves} podem comprometer)" if graves else "")
        linha[3].text = "sim" if (x.get("saneamento") or {}).get("necessario") else "não"
        linha[4].text = x.get("confianca") or "-"

    def campo(rotulo: str, valor: str):
        par = doc.add_paragraph()
        par.add_run(f"{rotulo}: ").bold = True
        par.add_run(valor or "não informado")

    for r in regs:
        x = r["resposta"]
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        doc.add_heading(f"Processo {r['processo']}", level=1)
        if not r.get("schema_ok"):
            doc.add_paragraph("Atenção: a resposta do modelo não passou inteira na validação do schema.").runs[0].bold = True
        doc.add_paragraph(x.get("resumo") or "")

        doc.add_heading("Termos", level=2)
        termos = x.get("termos") or []
        if termos:
            tt = doc.add_table(rows=1, cols=6)
            tt.style = "Light Grid Accent 1"
            for c, nome in zip(tt.rows[0].cells, ("Tipo", "Número", "SEI", "Data", "Situação", "Leitura")):
                c.text = nome
            for q in termos:
                cel = tt.add_row().cells
                for c, v in zip(cel, (q["tipo"], q["numero"], q["sei"], q["data"], q["situacao"], q["confirmacao"])):
                    c.text = v or "-"
            for q in termos:
                if q.get("observacao"):
                    doc.add_paragraph(f"{q['tipo'].capitalize()} {q['numero'] or ''} (SEI {q['sei'] or '-'}): {q['observacao']}",
                                      style="List Bullet")
        else:
            doc.add_paragraph("Nenhum termo identificado.")

        doc.add_heading("Dados da infração", level=2)
        campo("Infração", f"{x['infracao']['descricao']} ({x['infracao']['fonte']})")
        a = x["area_embargada"]
        campo("Área embargada", f"{a['hectares'] or '[não informada]'} ha · {a['confirmacao']} · {a['fonte']}"
              + (f" · {a['observacao']}" if a.get("observacao") else ""))
        campo("Unidade de conservação", f"{x['unidade_conservacao']['nome']} ({x['unidade_conservacao']['fonte']})")
        for c in x.get("coordenadas") or []:
            doc.add_paragraph(f"{c['valor']} · {c['confirmacao']} · {c['fonte']}", style="List Bullet")

        doc.add_heading("Minuta da notificação por edital (trecho variável)", level=2)
        for par in re.split(r"\n\s*\n", x.get("minuta_edital") or ""):
            if par.strip():
                doc.add_paragraph(par.strip())

        doc.add_heading("Bens", level=2)
        bens = x.get("bens") or []
        if bens:
            tb = doc.add_table(rows=1, cols=6)
            tb.style = "Light Grid Accent 1"
            for c, nome in zip(tb.rows[0].cells, ("Bem", "Qtd.", "Identificação", "Apreensão", "Destruição / guarda", "Destino")):
                c.text = nome
            for b in bens:
                cel = tb.add_row().cells
                destr = " · ".join(v for v in (b["termo_destruicao"], b["termo_guarda"]) if v)
                for c, v in zip(cel, (b["descricao"] + (f" ({b['valor']})" if b.get("valor") else ""), b["quantidade"],
                                      b["identificacao"], b["termo_apreensao"], destr, b["destino"])):
                    c.text = v or "-"
            for b in bens:
                if b.get("observacao"):
                    doc.add_paragraph(f"{b['descricao']}: {b['observacao']}", style="List Bullet")
        else:
            doc.add_paragraph("Nenhum bem identificado.")

        doc.add_heading("Conferências", level=2)
        campo("Bens apreendidos × destruídos × guarda", x.get("conferencia_bens"))
        campo("Termos × relatório de fiscalização × mapa", x.get("conferencia_termos_relatorio_mapa"))

        dec = x.get("decisao") or {}
        if dec.get("existe"):
            doc.add_heading("Decisão", level=2)
            campo("Decisão", f"SEI {dec.get('sei') or '-'}, {dec.get('data') or 'sem data'}")
            campo("Dispositivo", dec.get("dispositivo"))
            campo("Bens objeto de perdimento", "; ".join(dec.get("bens_perdimento") or []) or "nenhum identificado")
            campo("Bens remanescentes", dec.get("bens_remanescentes"))

        doc.add_heading("Pontos de atenção", level=2)
        pts = x.get("pontos_atencao") or []
        peso = {"pode comprometer a instrução": 0, "requer esclarecimento": 1, "erro material": 2, "informativo": 3}
        for q in sorted(pts, key=lambda q: peso.get(q["gravidade"], 9)):
            par = doc.add_paragraph(style="List Bullet")
            run = par.add_run(f"[{q['gravidade']} · {q['tipo']}] ")
            run.bold = True
            if q["gravidade"] == "pode comprometer a instrução":
                run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
            par.add_run(f"{q['descricao']} ({q['documentos']})")
        if not pts:
            doc.add_paragraph("Nenhum.")

        s = x.get("saneamento") or {}
        doc.add_heading("Saneamento", level=2)
        campo("Despacho de saneamento necessário", "sim" if s.get("necessario") else "não")
        if s.get("motivo"):
            campo("Motivo", s["motivo"])
        campo("Despacho de destinação de bens necessário", "sim" if s.get("destinacao_bens_necessaria") else "não")
        campo("Confiança da análise", x.get("confianca"))

    arq = destino / f"autoria-desconhecida-{_pasta(origem)}-{rodada}.docx"
    doc.save(arq)
    return arq


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("etapa", choices=["transcrever", "analisar", "docx"])
    ap.add_argument("origem")
    ap.add_argument("--rodada", required=True)
    ap.add_argument("--piloto", type=int, default=0, help="só os N primeiros processos da lista")
    ap.add_argument("--paralelo", type=int, default=0, help="padrão: 6 na transcrição, 1 na análise")
    ap.add_argument("--so", nargs="*", help="só estes processos")
    ap.add_argument("--pasta")
    ap.add_argument("--pausas", type=int, default=LIMITE_PAUSAS)
    a = ap.parse_args(argv)
    if a.etapa == "transcrever":
        return transcrever(a.origem, a.rodada, a.piloto, a.paralelo or 6, a.so, a.pasta, a.pausas)
    if a.etapa == "analisar":
        return analisar(a.origem, a.rodada, a.piloto, a.paralelo or 1, a.so, a.pasta, a.pausas)
    print(gerar_docx(a.origem, a.rodada, a.pasta))
    return 0


if __name__ == "__main__":
    sys.exit(main())
