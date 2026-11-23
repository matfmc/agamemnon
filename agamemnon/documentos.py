"""Download de todos os documentos dos processos de uma caixa e o catálogo do que veio.

    uv run python -m agamemnon.documentos "EI CT Itaituba" --top 50              os 50 com mais documentos
    uv run python -m agamemnon.documentos "EI CT Itaituba" --top 2 --paralelo 2  piloto
    uv run python -m agamemnon.documentos "EI CT Itaituba" --top 50 --sem-baixar  só refaz o catálogo

Lê o CSV de documentos da caixa (agamemnon.arvores), escolhe os processos com mais documentos
e pede ao Omnius TODOS os documentos de cada um (`--selecao tudo`), navegando pela caixa
padrão (Auto de Infração). Documento sem acesso por essa caixa não é tentado em outras: fica
"NÃO OBTEVE ACESSO". Sem `--paralelo`, a janela pergunta quantas sessões usar (Enter = 8).

Os arquivos ficam onde o Omnius os grava, `<pasta>/omnius/documentos/<processo>/`, com o
texto extraído ao lado (`.txt`). O catálogo, uma linha por documento, vai para
`<pasta>/agamemnon/caixas/<origem>/catalogo-documentos-<data-hora>.csv`: situação, tipo do
arquivo, tamanho, páginas, se tem texto e se precisa de OCR.

A rodada é retomável: o que já foi baixado com sucesso não volta ao SEI.
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from rich.console import Console

from . import config, omnius
from .caixa import _milhar, _pasta
from .config import ESTADO, LOGS
from .diario import Diario
from .painel import abertura

ETAPAS = ["Escolher os processos", "Baixar os documentos pelo Omnius", "Catalogar o que veio"]
PADRAO_SESSOES = 8
COLUNAS = ["processo", "processo_numeros", "ordem", "id_documento", "sei", "titulo", "formato_sei", "situacao",
           "tipo_arquivo", "extensao", "mime", "tamanho_kb", "paginas", "caracteres", "tem_texto", "ocr",
           "arquivo", "texto", "erro"]

SITUACAO = {"ok": "baixado", "sem_texto": "baixado", "restrito": "NÃO OBTEVE ACESSO", "casca": "SEI não entregou o documento",
            "erro": "erro", "grande": "acima do limite", None: "não baixado"}
TIPO = {".pdf": "PDF", ".html": "documento do SEI", ".htm": "documento do SEI", ".jpg": "imagem", ".jpeg": "imagem",
        ".png": "imagem", ".gif": "imagem", ".bmp": "imagem", ".tif": "imagem", ".tiff": "imagem",
        ".doc": "Word", ".docx": "Word", ".odt": "texto (ODT)", ".xls": "planilha", ".xlsx": "planilha",
        ".ods": "planilha", ".csv": "planilha", ".zip": "compactado", ".rar": "compactado", ".7z": "compactado",
        ".eml": "e-mail", ".msg": "e-mail", ".txt": "texto", ".mp4": "vídeo", ".mp3": "áudio", ".kml": "geometria",
        ".kmz": "geometria"}


def escolher(origem: str, top: int) -> tuple[Path, list[tuple[str, str, int]]]:
    """Os `top` processos com mais documentos, pelo CSV mais recente da caixa:
    [(número com máscara, só dígitos, documentos)]."""
    arquivos = sorted((config.CAIXAS / _pasta(origem)).glob("documentos-*.csv"))
    if not arquivos:
        raise SystemExit(f"não há árvores da caixa {origem}: rode antes `python -m agamemnon.arvores \"{origem}\"`")
    contagem: Counter = Counter()
    mascara = {}
    with arquivos[-1].open(encoding="utf-8-sig", newline="") as f:
        for l in csv.DictReader(f, delimiter=";"):
            contagem[l["processo_numeros"]] += 1
            mascara[l["processo_numeros"]] = l["processo"]
    return arquivos[-1], [(mascara[n], n, q) for n, q in contagem.most_common(top)]


def _ocr(a: dict, extensao: str) -> tuple[str, str]:
    """(tem_texto, ocr) de um documento baixado."""
    if a.get("tipo") == "html":
        return ("sim" if a.get("caracteres") else "não"), "não precisa: documento do SEI, texto de origem"
    if a.get("tipo") == "pdf":
        if a.get("status") == "ok":
            return "sim", "não precisa: o PDF já tem texto"
        return "não", "PRECISA: PDF só com imagem"
    if TIPO.get(extensao) == "imagem":
        return "não", "PRECISA: imagem"
    return "não", "não se aplica"


def catalogar(processos: list[tuple[str, str, int]], diario: Diario, origem: str) -> tuple[Path, dict]:
    raiz = config.OMNIUS_DADOS / "documentos"
    arq = config.CAIXAS / _pasta(origem) / f"catalogo-documentos-{datetime.now():%Y-%m-%d-%H%M}.csv"
    arq.parent.mkdir(parents=True, exist_ok=True)
    resumo: dict = {"situacao": Counter(), "tipo": Counter(), "ocr": Counter(), "bytes": 0, "paginas": 0,
                    "por_tipo_bytes": defaultdict(int), "sem_indice": [], "maiores": []}
    with arq.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, delimiter=";", quoting=csv.QUOTE_ALL)
        w.writeheader()
        for i, (proc, numero, _) in enumerate(processos, 1):
            pasta = raiz / numero
            indice = pasta / "indice.json"
            if not indice.exists():
                resumo["sem_indice"].append(proc)
                continue
            for a in json.loads(indice.read_text(encoding="utf-8"))["documentos"]:
                caminho = pasta / a["arquivo"] if a.get("arquivo") else None
                existe = caminho is not None and caminho.exists()
                extensao = caminho.suffix.lower() if caminho else ""
                tamanho = caminho.stat().st_size if existe else 0
                tipo = TIPO.get(extensao, extensao.lstrip(".") or "") if existe else ""
                tem_texto, ocr = _ocr(a, extensao) if existe else ("", "")
                situacao = SITUACAO.get(a.get("status"), a.get("status") or "")
                if not a.get("selecionado"):
                    situacao = "não baixado (processo anexado)" if a.get("icone") == "processo_anexado" else "não baixado"
                w.writerow({
                    "processo": proc, "processo_numeros": numero, "ordem": a["ordem"], "id_documento": a["id_documento"],
                    "sei": a.get("sei"), "titulo": a["titulo"], "formato_sei": a.get("icone"), "situacao": situacao,
                    "tipo_arquivo": tipo, "extensao": extensao, "mime": a.get("mime"),
                    "tamanho_kb": round(tamanho / 1024, 1) if existe else "", "paginas": a.get("paginas"),
                    "caracteres": a.get("caracteres"), "tem_texto": tem_texto, "ocr": ocr,
                    "arquivo": str(caminho) if existe else "", "texto": str(pasta / a["texto"]) if a.get("texto") else "",
                    "erro": a.get("erro")})
                resumo["situacao"][situacao] += 1
                if existe:
                    resumo["tipo"][tipo] += 1
                    resumo["ocr"][ocr] += 1
                    resumo["bytes"] += tamanho
                    resumo["paginas"] += a.get("paginas") or 0
                    resumo["por_tipo_bytes"][tipo] += tamanho
                    resumo["maiores"].append((tamanho, proc, a["titulo"]))
            diario.andamento(f"catalogando {proc}", etapa=2, feitos=i, total=len(processos), sem_linha=i != len(processos))
    resumo["maiores"] = sorted(resumo["maiores"], reverse=True)[:5]
    return arq, resumo


def _contar(c: Counter) -> str:
    return " · ".join(f"{k}: {_milhar(v)}" for k, v in c.most_common())


def perguntar_sessoes() -> int:
    if not sys.stdin.isatty():
        return PADRAO_SESSOES
    while True:
        resposta = input(f"SESSÕES DO SEI EM PARALELO (Enter = {PADRAO_SESSOES}): ").strip()
        if not resposta:
            return PADRAO_SESSOES
        if resposta.isdigit() and 1 <= int(resposta) <= 32:
            return int(resposta)
        print("  digite um número de 1 a 32")


def rodar(origem: str, caixa: str, top: int, paralelo: int | None, pasta: str | None, sem_baixar: bool) -> int:
    abertura(Console())
    print(f"CAIXA EM USO (navegação): {caixa}" + ("" if caixa == omnius.CAIXA else f"   (fora da padrão, que é {omnius.CAIXA})"))
    print(f"LISTA DE ORIGEM:          caixa {origem}")
    print("O QUE BAIXA:              TODOS os documentos; sem acesso fica 'NÃO OBTEVE ACESSO'\n")
    config.escolher_dados(pasta)
    arq_arvores, processos = escolher(origem, top)
    if not sem_baixar and paralelo is None:
        paralelo = perguntar_sessoes()
    ESTADO.mkdir(parents=True, exist_ok=True)
    pedidos = ESTADO / f"documentos-{_pasta(origem)}.txt"
    pedidos.write_text("\n".join(n for _, n, _ in processos) + "\n", encoding="utf-8")
    docs_na_arvore = sum(q for *_, q in processos)

    diario = Diario("agamemnon", LOGS, tarefa=f"Documentos dos {len(processos)} maiores processos da caixa {origem}",
                    caixa=caixa, caixa_padrao=omnius.CAIXA, unidade="processos", etapas=ETAPAS,
                    destino=str(config.OMNIUS_DADOS / "documentos"), sem_sinal_apos=600)
    print(f"\nSALVANDO EM: {config.OMNIUS_DADOS / 'documentos'}")
    print("AO VIVO:     http://127.0.0.1:8765  (painel Corrin, se estiver ligado)\n")
    try:
        diario.inicio(f"{len(processos)} processos com mais documentos ({processos[0][2]} a {processos[-1][2]} cada, "
                      f"{_milhar(docs_na_arvore)} na árvore), escolhidos em {arq_arvores.name}", etapa=0)
        codigo = 0
        if not sem_baixar:
            diario.diga(f"pedindo ao Omnius todos os documentos, {paralelo} sessões do SEI", etapa=1)
            codigo = subprocess.run(omnius.comando(caixa, "documentos", "--lista", str(pedidos), "--selecao", "tudo",
                                                   "--sem-unidades-extra", "--resumido", "--paralelo", str(paralelo)),
                                    cwd=omnius.OMNIUS_DIR, env=omnius.ambiente(diario)).returncode
            if codigo:
                diario.diga(f"o Omnius parou antes do fim (código {codigo}); catalogando o que já veio", nivel="aviso")
        arq, r = catalogar(processos, diario, origem)
    except BaseException as e:
        diario.fim(f"interrompido: {type(e).__name__}", ok=False)
        raise
    baixados = r["situacao"].get("baixado", 0)
    diario.diga(f"SITUAÇÃO: {_contar(r['situacao'])}", etapa=2)
    diario.diga(f"TIPOS: {_contar(r['tipo'])}", etapa=2)
    diario.diga(f"TEXTO E OCR: {_contar(r['ocr'])}", etapa=2)
    diario.diga(f"TAMANHO: {_milhar(round(r['bytes'] / 2**20))} MB, {_milhar(r['paginas'])} páginas de PDF", etapa=2)
    if r["sem_indice"]:
        diario.diga(f"{len(r['sem_indice'])} processos sem nada baixado: {', '.join(r['sem_indice'][:5])}", nivel="aviso")
    diario.fim(f"{'CONCLUÍDO' if not codigo else 'PAROU'}: {_milhar(baixados)} documentos baixados de "
               f"{len(processos) - len(r['sem_indice'])} processos · catálogo em {arq}", ok=not codigo, etapa=2,
               feitos=len(processos) - len(r["sem_indice"]), total=len(processos),
               contadores={k: v for k, v in r["situacao"].items()})
    return 1 if codigo else 0


def main(args: list[str]) -> int:
    if not args or "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    sem_baixar = "--sem-baixar" in args
    args = [a for a in args if a != "--sem-baixar"]
    opcoes = {"--top": "50", "--paralelo": None, "--caixa": omnius.CAIXA, "--pasta": None}
    for nome in opcoes:
        if nome in args:
            i = args.index(nome)
            opcoes[nome], args = args[i + 1], args[:i] + args[i + 2:]
    paralelo = int(opcoes["--paralelo"]) if opcoes["--paralelo"] else None
    return rodar(args[0], opcoes["--caixa"], int(opcoes["--top"]), paralelo, opcoes["--pasta"], sem_baixar)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
