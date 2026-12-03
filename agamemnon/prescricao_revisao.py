"""Revisão da análise de prescrição pelo modelo, processo a processo, com a assinatura do Claude.

    uv run python -m agamemnon.prescricao_revisao "EI CT Itaituba" --planilha <consolidado.xlsx> --piloto 20
    uv run python -m agamemnon.prescricao_revisao "EI CT Itaituba" --planilha <consolidado.xlsx> --rodada <nome>

A rodada de 02/12/2026 (`agamemnon.prescricao`) calculou a prescrição pelo título dos documentos e
leu só os decisivos. Esta revisão manda o processo inteiro ao Sonnet (`claude -p`, pela assinatura do
Claude e não pela API: o `ANTHROPIC_API_KEY` sai do ambiente do filho), com o prompt atualizado
(`agente/prescricao-revisao.md`: quadro de interrupção, quadro de prazos, OJN PFE/ICMBio nº 32/2021,
dívida ativa e decisões não condenatórias) e saída no schema `agente/prescricao-revisao.schema.json`.

**Lote 1** (decisão de 03/12/2026): só os processos com auto ou embargo da planilha consolidada que
estão em branco, sem conclusão, com confiança baixa do modelo, com divergência lógica entre colunas,
já prescritos (para o relatório), com anulação de atos, processo físico digitalizado ou vencimento em
menos de um ano. O motivo de cada um vai no pacote.

O pacote leva os valores atuais da planilha, a linha do tempo automática de 02/12
(`prescricao-documentos-*.csv`), os andamentos com palavra-chave e o texto dos documentos, até
`TETO_PACOTE` caracteres. A resposta é validada pelo schema; o programa refaz a conta dos intervalos a
partir dos marcos do modelo (`conferir`) e marca quando a conta não bate com a conclusão.

Tudo fica em `<caixa>/prescricao/revisao-<rodada>/`: `lista.json`, `pacotes/`, `respostas/` (um JSON
por processo) e `erros.jsonl`. Rodar de novo com `--rodada` retoma: o que tem resposta não vai de novo.
Limite de uso da assinatura: a rodada pausa e tenta de novo; depois de `LIMITE_PAUSAS` pausas
seguidas, para e pode ser retomada.
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from pathlib import Path

from . import config
from .caixa import _pasta
from .config import LOGS
from .diario import Diario
from .pacotes import ANDAMENTO_CHAVE, entra, trechos
from .prescricao import _data, limite, somar_anos
from .tabela import _mais_recente
from .visualizador import relocar

csv.field_size_limit(10 ** 9)

RAIZ = Path(__file__).resolve().parent.parent
PROMPT = RAIZ / "agente" / "prescricao-revisao.md"
SCHEMA = RAIZ / "agente" / "prescricao-revisao.schema.json"
MODELO = "sonnet"
PARALELO = 8
TETO_PACOTE = 220_000         # caracteres (~60 mil tokens)
TETO_DOC = 14_000             # documento central
TETO_DIGITALIZADO = 70_000    # PDF de processo físico digitalizado: as datas estão dentro dele
TETO_OUTRO = 3_000
MAX_ANDAMENTOS = 400
TEMPO_LIMITE = 20 * 60        # segundos por processo
PAUSA_LIMITE = 10 * 60        # segundos de pausa quando a assinatura chega ao limite de uso
LIMITE_PAUSAS = 6
DATA_COLETA = date(2026, 11, 23)
ETAPAS = ["Ler planilha, tabela e linha do tempo", "Revisão pelo modelo", "Resumo"]
_I = re.IGNORECASE

CENTRAL = re.compile(
    r"^\s*(auto de infra|termo de (embargo|apreens|dep[óo]sito|destrui|demoli|suspens|compromisso|encerramento)|"
    r"relat[óo]rio|decis[ãa]o|julgamento|parecer|cota|nota|despacho|informa[çc][ãa]o|certid[ãa]o|edital|"
    r"notifica|aviso de recebimento|\bAR\b|of[íi]cio|memorando|resumo|extrato|simula|requerimento|recurso|"
    r"defesa|alega|contradita|formul[áa]rio)", _I)
DIGITALIZADO = re.compile(r"digitaliza|sgdoc|processo f[íi]sico|\bvolume\b|\bvol\.?\s*\d|^processo\s*(n[º°]?\s*)?\d", _I)
CHAVE_PRESCRICAO = re.compile(r"prescri|paralisa|d[íi]vida ativa|cadin|inscri[çc][ãa]o|anula|nulidade|conval|"
                              r"julg|homolog|ci[êe]ncia|notifica|edital|alega[çc][õo]es|recebid|tr[âa]nsito", _I)
CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")   # quem autenticou, nos andamentos
CAMPOS_PLANILHA = [
    "Tipo do processo (SEI)", "P1 É processo de auto de infração?", "P2 Nº do auto de infração", "P3 Tem embargo?",
    "P4 Tem apreensão?", "P10 Houve prescrição? (análise)", "P11 Decisão de julgamento de 1ª instância",
    "P12 Decisão de julgamento de 2ª instância", "P13 Data da decisão de julgamento", "P16 Confirmação de ciência da lavratura",
    "P18 Confirmação de intimação para alegações finais", "P20 Data de lavratura do auto", "Prescrição intercorrente",
    "Data da intercorrente", "Intercorrente: último ato antes da paralisação", "Intercorrente: ato seguinte",
    "Prescrição propriamente dita", "Data da propriamente dita", "Prazo prescricional (anos)", "Artigos do Decreto 6.514",
    "Ainda cabe novo auto?", "Processo físico digitalizado", "Anulação de atos (lida)", "Prescrição já tratada no processo",
    "Próximo vencimento", "Prescrição que vence primeiro",
]
ABAS = [("Autos de infração", 2), ("Embargos sem auto", 3)]


# ---------------------------------------------------------------- planilha e lote 1

def ler_planilha(arquivo: Path) -> dict[str, dict]:
    """Linha da planilha consolidada por processo, das abas de autos e de embargos sem auto."""
    from openpyxl import load_workbook
    wb = load_workbook(arquivo, read_only=True, data_only=True)
    saida = {}
    for aba, linha_cab in ABAS:
        it = wb[aba].iter_rows(values_only=True)
        for _ in range(linha_cab - 1):
            next(it)
        cab = list(next(it))
        for r in it:
            d = dict(zip(cab, r))
            if d.get("Processo"):
                d["_aba"] = aba
                saida[str(d["Processo"]).strip()] = d
    wb.close()
    return saida


def _confiancas(da_caixa: Path) -> dict[str, dict]:
    conf = {}
    for f in sorted(glob.glob(str(da_caixa / "modelo" / "caixa-*" / "modelo-respostas-*.csv"))):
        with open(f, encoding="utf-8-sig", newline="") as fh:
            for l in csv.DictReader(fh, delimiter=";"):
                conf[l["processo"]] = {p: l.get(f"{p}_confianca", "") for p in ("p10", "p11", "p12", "p13", "p20")}
    return conf


def _sem(v) -> bool:
    return v in (None, "", "SEM JULGAMENTO")


def motivos_lote1(planilha: dict[str, dict], conf: dict[str, dict]) -> dict[str, list[str]]:
    """Por que cada processo entra no lote 1 (vazio: não entra)."""
    saida: dict[str, list[str]] = {}
    for p, d in planilha.items():
        m = []
        pi, pq = d.get("Prescrição intercorrente"), d.get("Prescrição propriamente dita")
        j1, j2 = d.get("P11 Decisão de julgamento de 1ª instância"), d.get("P12 Decisão de julgamento de 2ª instância")
        dt, lav = d.get("P13 Data da decisão de julgamento"), d.get("P20 Data de lavratura do auto")
        if d["_aba"].startswith("Embargos"):
            m.append("embargo sem auto: prescrição em branco")
        else:
            if pi not in ("prescrito", "não prescrito") or pq not in ("prescrito", "não prescrito"):
                m.append(f"prescrição sem conclusão ({pi} / {pq})")
            if "prescrito" in (pi, pq):
                m.append("já prescrito: conferir e gerar o relatório")
            if d.get("Anulação de atos (lida)"):
                m.append("anulação de atos")
            u = str(d.get("Urgência (próximo vencimento)") or "")
            if u[:1] in "0123" and u:
                m.append(f"vencimento próximo ({u})")
            if d.get("Processo físico digitalizado") == "sim":
                m.append("processo físico digitalizado")
            if ("prescri" in str(j1).lower() or "prescri" in str(j2).lower()) and "prescrito" not in (pi, pq):
                m.append("o julgamento fala em prescrição, mas as colunas dizem não prescrito")
            if pi == "prescrito" and pq != "prescrito" and not d.get("Ainda cabe novo auto?"):
                m.append("só a intercorrente prescrita e 'cabe novo auto' vazio")
            if d.get("Data da intercorrente") and lav and str(d["Data da intercorrente"]) < str(lav):
                m.append("data da intercorrente antes da lavratura")
        if dt and _sem(j1) and _sem(j2):
            m.append("data de julgamento preenchida, mas julgamento 'SEM JULGAMENTO'")
        if not dt and (not _sem(j1) or not _sem(j2)):
            m.append("julgamento preenchido sem data")
        if dt and lav and str(dt) < str(lav):
            m.append("data do julgamento antes da lavratura")
        if d.get("P16 Confirmação de ciência da lavratura") == "não" and not _sem(j1):
            m.append("julgado sem ciência da lavratura (P16 = não)")
        if d.get("P1 É processo de auto de infração?") == "não" and d.get("P2 Nº do auto de infração"):
            m.append("P1 = não, mas tem número de auto")
        baixas = [k for k in ("p10", "p11", "p12", "p13", "p20") if conf.get(p, {}).get(k) == "baixa"]
        if baixas:
            m.append("confiança baixa do modelo em " + ", ".join(baixas))
        if m:
            saida[p] = m
    return saida


ORDEM_ANOS = ["2022", "2023", "2024", "2021", "2020"]   # prioridade do lote 2 (decisão de 03/12/2026)


def motivos_lote2(planilha: dict[str, dict], lote1: set[str]) -> dict[str, list[str]]:
    """Os autos e embargos que não entraram no lote 1, na ordem de prioridade por ano do protocolo:
    2022, 2023, 2024, 2021, 2020, depois os anteriores do mais novo para o mais antigo e, por último,
    os posteriores a 2024."""
    def chave(p: str):
        ano = str(planilha[p].get("Ano do protocolo") or "")
        if ano in ORDEM_ANOS:
            return (0, ORDEM_ANOS.index(ano), p)
        return (1, -int(ano), p) if ano.isdigit() and ano < "2020" else (2, ano, p)
    resto = sorted((p for p in planilha if p not in lote1), key=chave)
    return {p: [f"lote 2: revisão geral (ano do protocolo {planilha[p].get('Ano do protocolo')})"] for p in resto}


# ---------------------------------------------------------------- dados do processo

def ler_tabela_de(arquivo: Path, alvo: set[str]) -> dict[str, dict]:
    saida = {}
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        for l in csv.DictReader(f, delimiter=";"):
            if l["processo"] in alvo:
                l["documentos"] = json.loads(l["documentos"] or "[]")
                l["andamentos"] = json.loads(l["andamentos"] or "[]")
                saida[l["processo"]] = l
    return saida


def ler_linha_do_tempo(arquivo: Path, alvo: set[str]) -> dict[str, list[dict]]:
    por = defaultdict(list)
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        for l in csv.DictReader(f, delimiter=";"):
            if l["processo"] in alvo:
                por[l["processo"]].append(l)
    return por


def _ler_texto(caminho: str, documentos: Path) -> str:
    if not caminho:
        return ""
    p = Path(relocar(caminho, documentos))
    try:
        return p.read_text(encoding="utf-8", errors="replace").strip() if p.exists() else ""
    except OSError:
        return ""


def _valor(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    return str(v)


def montar_pacote(proc: dict, linha: list[dict], antigos: dict, motivos: list[str], documentos: Path) -> tuple[str, dict]:
    docs = sorted([d for d in proc["documentos"] if entra(d)], key=lambda d: int(d.get("ordem") or 0))
    partes = [f"PROCESSO {proc['processo']} · tipo: {proc.get('tipo_processo') or '-'} · ano {proc.get('ano') or '-'} · "
              f"{len(docs)} documentos ({len(proc['documentos']) - len(docs)} fora: cancelados, sem acesso, movidos ou anexados) · "
              f"{len(proc['andamentos'])} andamentos · coleta do SEI em {DATA_COLETA.strftime('%d/%m/%Y')}",
              "", "== MOTIVO DA REVISÃO", *[f"- {m}" for m in motivos],
              "", f"== VALORES ATUAIS DA PLANILHA CONSOLIDADA (aba {antigos.get('_aba')}, 02/12/2026)"]
    partes += [f"- {c}: {_valor(antigos.get(c)) or '(vazio)'}" for c in CAMPOS_PLANILHA if c in antigos]
    partes += ["", "== LINHA DO TEMPO AUTOMÁTICA (pelo título; conferir) · [ordem] SEI · data (fonte) · título · "
               "item do quadro · efeito intercorrente/propriamente dita (S, N, ? = depende) · leitura anterior"]
    for l in sorted(linha, key=lambda x: int(x.get("ordem") or 0)):
        extra = f" · lido em 02/12: {l['justificativa']}" if l.get("justificativa") else ""
        canc = " · CANCELADO" if l.get("cancelado") else ""
        partes.append(f"[{l['ordem']}] SEI {l['sei'] or '-'} · {l['data'] or 'sem data'} ({l['fonte_data']}) · {l['titulo']} · "
                      f"item {l['item_quadro'] or '-'} · {l['interrompe_intercorrente'] or '-'}/{l['interrompe_quinquenal'] or '-'}{canc}{extra}")
    ands = proc["andamentos"]
    escolhidos = [a for i, a in enumerate(ands) if i in (0, len(ands) - 1) or ANDAMENTO_CHAVE.search(a.get("descricao") or "")
                  or re.search(r"remetido|recebido", a.get("descricao") or "", _I)]
    if len(escolhidos) > MAX_ANDAMENTOS:
        escolhidos = [a for a in escolhidos if ANDAMENTO_CHAVE.search(a.get("descricao") or "")][-MAX_ANDAMENTOS:]
    partes += ["", f"== ANDAMENTOS COM PALAVRA-CHAVE ({len(escolhidos)} de {len(ands)}; data e hora · unidade · descrição)"]
    for a in escolhidos:
        desc = CPF.sub("[CPF]", " ".join((a.get("descricao") or "").split()))[:200]
        partes.append(f"{a.get('data_hora') or '-'} · {a.get('unidade') or '-'} · {desc}")

    textos = {}
    for d in docs:
        t = _ler_texto(d.get("texto") or "", documentos)
        titulo = d.get("titulo") or ""
        if DIGITALIZADO.search(titulo) or (int(d.get("paginas") or 0) >= 30 and "pdf" in (d.get("formato") or "")):
            textos[id(d)] = ("digitalizado", t)
        elif CENTRAL.search(titulo):
            textos[id(d)] = ("central", t)
        else:
            textos[id(d)] = ("outro", t)

    def blocos(fator: float) -> list[str]:
        saida = []
        for d in docs:
            tipo, t = textos[id(d)]
            cab = f"--- [{d.get('ordem')}] SEI {d.get('sei') or '-'} · {d.get('data') or 'sem data'} · {d.get('unidade') or '-'} · {d.get('titulo') or '-'}"
            if not t:
                sem = "sem texto (imagem sem OCR ou arquivo não lido)" if (d.get("tem_texto") != "sim") else "texto vazio"
                saida.append(f"{cab}\n({sem})")
                continue
            teto = {"digitalizado": TETO_DIGITALIZADO, "central": TETO_DOC, "outro": TETO_OUTRO}[tipo] * fator
            if len(t) <= teto:
                saida.append(f"{cab} · inteiro\n{t}")
            elif tipo == "outro":
                tr = trechos(t, CHAVE_PRESCRICAO)
                saida.append(f"{cab} · trechos\n" + ("\n[...]\n".join(tr) if tr else t[:int(teto)] + " [...]"))
            else:
                meio = int(teto)
                ini, fim = t[:meio * 2 // 3], t[-meio // 3:]
                tr = trechos(t[len(ini):len(t) - len(fim)], CHAVE_PRESCRICAO)
                saida.append(f"{cab} · cortado ({len(t):,} caracteres)\n{ini}\n[...]\n" + "\n[...]\n".join(tr) + f"\n[...]\n{fim}")
        return saida

    base = "\n".join(partes)
    fator = 1.0
    while True:
        corpo = blocos(fator)
        texto = base + "\n\n== TEXTO DOS DOCUMENTOS (na ordem do processo)\n" + "\n\n".join(corpo)
        if len(texto) <= TETO_PACOTE or fator < 0.2:
            break
        fator *= 0.7
    return texto, {"caracteres": len(texto), "fator": round(fator, 2), "documentos": len(docs)}


# ---------------------------------------------------------------- modelo

class Pausa:
    """Quando a assinatura chega ao limite de uso, todos os trabalhadores esperam juntos."""
    def __init__(self):
        self.ate = 0.0
        self.seguidas = 0
        self.trava = threading.Lock()

    def esperar(self):
        while time.time() < self.ate:
            time.sleep(5)

    def limite(self):
        with self.trava:
            if time.time() >= self.ate:
                self.seguidas += 1
                self.ate = time.time() + PAUSA_LIMITE

    def ok(self):
        with self.trava:
            self.seguidas = 0


def _env_assinatura() -> dict:
    env = dict(os.environ)
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_WORKSPACE_ID", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"):
        env.pop(k, None)
    return env


def chamar(pacote: str, sistema: str, schema: str) -> tuple[dict | None, dict, str]:
    """(resposta, uso, erro). erro = 'limite' quando a assinatura chegou ao limite de uso."""
    cmd = [config.claude_exe(), "-p", "--model", MODELO, "--output-format", "json", "--no-session-persistence",
           "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--system-prompt", sistema,
           "--json-schema", schema]
    try:
        r = subprocess.run(cmd, input=pacote, capture_output=True, text=True, encoding="utf-8",
                           timeout=TEMPO_LIMITE, env=_env_assinatura())
    except subprocess.TimeoutExpired:
        return None, {}, "tempo esgotado"
    bruto = (r.stdout or "").strip()
    try:
        saida = json.loads(bruto)
    except json.JSONDecodeError:
        texto = (bruto + " " + (r.stderr or ""))[-600:]
        return None, {}, "limite" if re.search(r"usage limit|rate limit|limit reached|429", texto, _I) else f"saída inválida: {texto}"
    uso = {"custo_equivalente_usd": saida.get("total_cost_usd"), "duracao_s": round((saida.get("duration_ms") or 0) / 1000, 1),
           "entrada": (saida.get("usage") or {}).get("input_tokens", 0) + (saida.get("usage") or {}).get("cache_creation_input_tokens", 0)
           + (saida.get("usage") or {}).get("cache_read_input_tokens", 0),
           "saida": (saida.get("usage") or {}).get("output_tokens", 0)}
    if saida.get("is_error"):
        msg = str(saida.get("result") or saida.get("api_error_status") or "")
        if saida.get("api_error_status") == 429 or re.search(r"usage limit|rate limit|limit reached|hit your limit", msg, _I):
            return None, uso, "limite"
        return None, uso, f"erro do modelo: {msg[:300]}"
    resp = saida.get("structured_output")
    if resp is None:
        try:
            resp = json.loads(saida.get("result") or "")
        except json.JSONDecodeError:
            return None, uso, "sem saída estruturada"
    return resp, uso, ""


# ---------------------------------------------------------------- conferência da conta

def _d(v: str) -> date | None:
    return _data(v) if v else None


def conferir(resp: dict) -> dict:
    """Refaz a conta pelos marcos do modelo (sem a suspensão covid) e diz se bate com a conclusão."""
    fim_inter = _d(resp["julgamentos"]["transito_em_julgado"].get("data", "")) or DATA_COLETA
    da = resp["divida_ativa"]
    recorte = da.get("recorte_aplicado")
    if recorte is None:   # respostas anteriores ao campo: pelo texto do efeito
        recorte = da.get("encaminhado") and not re.search(r"n[ãa]o (foi )?aplicad", da.get("efeito", ""), _I)
    if recorte and _d(da.get("data", "")):
        fim_inter = min(fim_inter, _d(resp["divida_ativa"]["data"]))
    marcos = [(m, _d(m["data"])) for m in resp["marcos"]]
    marcos = [(m, d) for m, d in marcos if d]

    def maior_lapso(chave: str, anos: int, inicio: date | None) -> tuple[str, str, str]:
        datas = sorted({d for m, d in marcos if m[chave] == "S" and d <= fim_inter})
        if inicio and (not datas or inicio < datas[0]):
            datas = [inicio] + datas
        if not datas:
            return "sem marcos", "", ""
        pontos = datas + [fim_inter]
        for a, b in zip(pontos, pontos[1:]):
            venc = limite(a, anos, suspensoes=False)
            if b >= venc:
                return "prescrito", venc.isoformat(), a.isoformat()
        return "não prescrito", limite(datas[-1], anos, suspensoes=False).isoformat(), datas[-1].isoformat()

    out = {}
    inter = resp["intercorrente"]["situacao"]
    if inter in ("prescrito", "não prescrito"):
        s, v, base = maior_lapso("conta_intercorrente", 3, _d(resp["auto"].get("data_lavratura", "")))
        out["conta_intercorrente"] = s
        out["conta_intercorrente_data"] = v
        out["conta_intercorrente_bate"] = "sim" if s == inter else "não"
    quinq = resp["propriamente_dita"]["situacao"]
    if quinq in ("prescrito", "não prescrito") and resp["tipo_caso"] == "auto de infração":
        anos = resp["prazo"]["anos_min"] or 5
        s, v, base = maior_lapso("conta_propriamente_dita", anos, _d(resp["auto"].get("data_fato", "")))
        out["conta_propriamente_dita"] = s
        out["conta_propriamente_dita_data"] = v
        out["conta_propriamente_dita_bate"] = "sim" if s == quinq else "não"
    return out


# ---------------------------------------------------------------- rodada

def _digitos(p: str) -> str:
    return re.sub(r"\D", "", p)


def rodar(origem: str, planilha: str, rodada: str | None, piloto: int, paralelo: int, so: list[str] | None,
          pasta: str | None, lote: int = 1, pausas: int = LIMITE_PAUSAS) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    nome = rodada or datetime.now().strftime("%Y-%m-%d-%H%M")
    destino = da_caixa / "prescricao" / f"revisao-{nome}"
    (destino / "pacotes").mkdir(parents=True, exist_ok=True)
    (destino / "respostas").mkdir(parents=True, exist_ok=True)
    diario = Diario("agamemnon", LOGS, tarefa=f"Revisão da prescrição pelo Sonnet (lote {lote}) · caixa {origem}",
                    unidade="processos", etapas=ETAPAS, destino=str(destino),
                    config={"Modelo": f"{MODELO} (claude -p, assinatura)", "Paralelo": str(paralelo)})
    try:
        diario.inicio("lendo a planilha consolidada", etapa=0)
        lista_arq = destino / "lista.json"
        if lista_arq.exists():
            motivos = json.loads(lista_arq.read_text(encoding="utf-8"))
            antigos = ler_planilha(Path(planilha))
        else:
            antigos = ler_planilha(Path(planilha))
            if lote == 2:
                feitos = set()
                for f in (da_caixa / "prescricao").glob("revisao-*/lista.json"):
                    if f.parent != destino:
                        feitos |= set(json.loads(f.read_text(encoding="utf-8")))
                motivos = motivos_lote2(antigos, feitos)
            else:
                motivos = motivos_lote1(antigos, _confiancas(da_caixa))
            lista_arq.write_text(json.dumps(motivos, ensure_ascii=False, indent=1), encoding="utf-8")
        alvo = list(motivos)
        if so:
            alvo = [p for p in alvo if p in so]
        if piloto:
            # piloto variado: um de cada motivo principal, depois o resto pela ordem
            vistos, escolha = set(), []
            for p in alvo:
                chave = motivos[p][0].split(":")[0].split(" (")[0]
                if chave not in vistos:
                    vistos.add(chave)
                    escolha.append(p)
            escolha += [p for p in alvo if p not in escolha]
            alvo = escolha[:piloto]
        feitos_antes = {f.stem for f in (destino / "respostas").glob("*.json")}
        pendentes = [p for p in alvo if _digitos(p) not in feitos_antes]
        diario.diga(f"lote {lote}: {len(motivos)} processos; nesta chamada {len(alvo)}, {len(pendentes)} sem resposta", etapa=0)
        if not pendentes:
            diario.fim("nada a fazer: todos têm resposta", feitos=len(alvo), total=len(alvo))
            return 0
        arq_t = _mais_recente(da_caixa, "tabela-processos-*.csv", "a tabela de processos")
        arq_l = _mais_recente(da_caixa, "prescricao-documentos-*.csv", "a linha do tempo de prescrição")
        diario.diga(f"lendo {arq_t.name} e {arq_l.name}", etapa=0)
        procs = ler_tabela_de(arq_t, set(pendentes))
        linhas = ler_linha_do_tempo(arq_l, set(pendentes))
        documentos = config.DADOS / "omnius" / "documentos"
        sistema = PROMPT.read_text(encoding="utf-8")
        schema_txt = json.dumps(json.loads(SCHEMA.read_text(encoding="utf-8")), ensure_ascii=False)
        from jsonschema import Draft202012Validator
        validador = Draft202012Validator(json.loads(schema_txt))

        pausa, trava = Pausa(), threading.Lock()
        cont = {"feitos": len(alvo) - len(pendentes), "erros": 0, "custo": 0.0, "parou": False}

        def um(p: str):
            if cont["parou"]:
                return
            proc = procs.get(p)
            if not proc:
                with trava:
                    cont["erros"] += 1
                _erro(destino, p, "processo fora da tabela de processos")
                return
            texto, info = montar_pacote(proc, linhas.get(p, []), antigos.get(p, {}), motivos[p], documentos)
            (destino / "pacotes" / f"{_digitos(p)}.txt").write_text(texto, encoding="utf-8")
            for tentativa in range(3):
                pausa.esperar()
                if cont["parou"]:
                    return
                resp, uso, erro = chamar(texto, sistema, schema_txt)
                if erro == "limite":
                    pausa.limite()
                    diario.diga(f"limite de uso da assinatura: pausa de {PAUSA_LIMITE // 60} min ({pausa.seguidas}ª)", nivel="aviso")
                    if pausa.seguidas >= pausas:
                        cont["parou"] = True
                        return
                    continue
                if erro:
                    if tentativa < 2:
                        continue
                    with trava:
                        cont["erros"] += 1
                    _erro(destino, p, erro)
                    diario.diga(f"{p}: {erro[:120]}", nivel="erro")
                    return
                pausa.ok()
                problemas = [f"{'/'.join(map(str, e.path))}: {e.message}" for e in validador.iter_errors(resp)]
                registro = {"processo": p, "motivos": motivos[p], "pacote": info, "uso": uso,
                            "schema_ok": not problemas, "problemas_schema": problemas[:10], "resposta": resp,
                            "conferencia": conferir(resp) if not problemas else {}, "rodada": nome,
                            "gravado_em": datetime.now().isoformat(timespec="seconds")}
                (destino / "respostas" / f"{_digitos(p)}.json").write_text(
                    json.dumps(registro, ensure_ascii=False, indent=1), encoding="utf-8")
                with trava:
                    cont["feitos"] += 1
                    cont["custo"] += float(uso.get("custo_equivalente_usd") or 0)
                    diario.andamento(f"{p}: {resp['intercorrente']['situacao']} / {resp['propriamente_dita']['situacao']}",
                                     etapa=1, feitos=cont["feitos"], total=len(alvo), erros=cont["erros"],
                                     contadores={"equivalente em US$ (não cobrado)": round(cont["custo"], 2)})
                return

        diario.diga(f"{len(pendentes)} processos para o Sonnet, {paralelo} em paralelo", etapa=1)
        with ThreadPoolExecutor(max_workers=paralelo) as ex:
            for f in as_completed([ex.submit(um, p) for p in pendentes]):
                f.result()
        resumo = (f"{cont['feitos']} de {len(alvo)} com resposta, {cont['erros']} erros; "
                  f"equivalente a US$ {cont['custo']:.2f} pela tabela da API (pago pela assinatura)")
        if cont["parou"]:
            diario.diga(f"parou no limite de uso da assinatura. Retome com --rodada {nome}", nivel="aviso", etapa=2)
            diario.fim(resumo + " · interrompida pelo limite", feitos=cont["feitos"], total=len(alvo), erros=cont["erros"])
            return 3
        diario.fim(resumo + f" · {destino}", feitos=cont["feitos"], total=len(alvo), erros=cont["erros"])
        return 0 if not cont["erros"] else 2
    except Exception as e:  # noqa: BLE001
        diario.fim(f"falhou: {e}", ok=False)
        raise


def _erro(destino: Path, p: str, msg: str) -> None:
    with (destino / "erros.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"processo": p, "erro": msg, "em": datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("origem")
    ap.add_argument("--planilha", required=True, help="planilha consolidada de 02/12/2026 (valores antigos)")
    ap.add_argument("--rodada", help="nome da rodada a retomar")
    ap.add_argument("--piloto", type=int, default=0, help="só os N primeiros (variados pelo motivo)")
    ap.add_argument("--paralelo", type=int, default=PARALELO)
    ap.add_argument("--so", nargs="*", help="só estes processos")
    ap.add_argument("--pasta")
    ap.add_argument("--lote", type=int, default=1, choices=[1, 2],
                    help="1: casos duvidosos; 2: os demais autos e embargos, por ano (2022, 2023, 2024, 2021, 2020...)")
    ap.add_argument("--pausas", type=int, default=LIMITE_PAUSAS, help="pausas seguidas por limite de uso antes de parar")
    a = ap.parse_args(argv)
    return rodar(a.origem, a.planilha, a.rodada, a.piloto, a.paralelo, a.so, a.pasta, a.lote, a.pausas)


if __name__ == "__main__":
    sys.exit(main())
