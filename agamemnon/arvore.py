"""Árvore completa de processos do SEI, a partir do que o Omnius baixa.

    uv run python -m agamemnon.arvore 02126001683202679 [outro ...]   baixa no SEI e exporta
    uv run python -m agamemnon.arvore --sem-baixar 02126001683202679  só reexporta o já baixado
    uv run python -m agamemnon.arvore --caixa "EJUNI" 02126001683202679   baixa por outra caixa
    uv run python -m agamemnon.arvore --pasta D:/dados 02126001683202679   sem perguntar a pasta

No começo o programa pede a pasta de salvamento (Enter mantém a última).

A navegação no SEI é sempre pela caixa padrão do Agamemnon (`config.CAIXA`, "Auto de
Infração"), a não ser que `--caixa` peça outra; a caixa em uso aparece na tela.

O SEI manda a árvore como JavaScript (`new infraArvoreNo(...)` para cada nó e
`new infraArvoreAcao(...)` para os ícones ao lado: unidade geradora, assinatura etc.).
O Omnius guarda esse HTML bruto em `<pasta>/omnius/brutos/arvore/<processo>.json.gz`; aqui
ele é lido por inteiro, sem descartar nada, e gravado em `<pasta>/agamemnon/<processo>/`:

- `arvore.json`: processo, pastas, documentos com todos os argumentos e todas as ações;
- `documentos.csv`: uma linha por documento, com as colunas que interessam na leitura.
"""
from __future__ import annotations

import csv
import gzip
import json
import re
import subprocess
import sys
from html import unescape
from pathlib import Path

from . import config, omnius
from .config import LOGS
from .diario import Diario

CONTEUDO = {"DOCUMENTO", "DOCUMENTO_MOVIDO", "PROCESSO", "PROCESSO_ANEXADO"}

_NO = re.compile(r"\bNos\[(\d+)\]\s*=\s*new infraArvoreNo\(")
_ACAO = re.compile(r"\bNosAcoes\[(\d+)\]\s*=\s*new infraArvoreAcao\(")
_ARG = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|(null|true|false|-?\d+))\s*([,)])')
_ATRIBUTO = re.compile(r"\bNos\[(\d+)\]\.(\w+)\s*=\s*'((?:[^'\\]|\\.)*)'\s*;")
_PASTA = re.compile(r"Pastas\[(\d+)\]\['link'\]\s*=\s*'([^']*)';\s*Pastas\[\1\]\['protocolos'\]\s*=\s*'([^']*)'")
_ESCAPE_JS = re.compile(r"\\(.)")

# Posição dos argumentos de infraArvoreNo (SEI 4/5), conferida no HTML.
CAMPOS_NO = ["tipo", "id", "pai", "link", "alvo", "titulo", "descricao", "icone",
             "icone_aberto", "icone_fechado", "visivel", "acessivel", "classe",
             "classe_aberto", "estado", "protocolo"]
# E de infraArvoreAcao.
CAMPOS_ACAO = ["tipo", "id", "no", "link", "alvo", "texto", "icone", "visivel", "sigla"]


def _texto_js(s: str) -> str:
    s = _ESCAPE_JS.sub(lambda m: "\n" if m.group(1) == "n" else m.group(1), s)
    return unescape(s)


def _argumentos(html: str, pos: int) -> list:
    args = []
    while True:
        m = _ARG.match(html, pos)
        if not m:
            raise ValueError(f"argumento inesperado na árvore: {html[pos:pos + 80]!r}")
        if m.group(1) is not None:
            args.append(_texto_js(m.group(1)))
        else:
            v = m.group(2)
            args.append(None if v == "null" else v == "true" if v in ("true", "false") else int(v))
        pos = m.end()
        if m.group(3) == ")":
            return args


def _nomear(campos: list[str], args: list) -> dict:
    d = {campos[i] if i < len(campos) else f"arg{i}": v for i, v in enumerate(args)}
    return d


def _nos(html: str) -> list[dict]:
    nos = {}
    for m in _NO.finditer(html):
        no = _nomear(CAMPOS_NO, _argumentos(html, m.end()))
        nos[int(m.group(1))] = no
    for m in _ATRIBUTO.finditer(html):
        if int(m.group(1)) in nos:
            nos[int(m.group(1))].setdefault("atributos", {})[m.group(2)] = _texto_js(m.group(3))
    return list(nos.values())


def _acoes(html: str) -> list[dict]:
    return [_nomear(CAMPOS_ACAO, _argumentos(html, m.end())) for m in _ACAO.finditer(html)]


def _pastas(html: str) -> list[dict]:
    return [{"numero": int(m[1]), "protocolos": [p for p in m[3].split(",") if p]}
            for m in _PASTA.finditer(html)]


def _assinaturas(texto: str) -> list[dict]:
    """'Assinado por:\\nNome\\nCargo\\nUnidade[\\nNome\\nCargo\\nUnidade...]'"""
    linhas = [l.strip() for l in texto.split("\n") if l.strip()]
    if linhas and linhas[0].lower().startswith("assinado por"):
        linhas = linhas[1:]
    return [dict(zip(("nome", "cargo", "unidade"), linhas[i:i + 3])) for i in range(0, len(linhas), 3)]


def ler(numero: str) -> dict:
    """Lê o bruto do Omnius e devolve a árvore completa."""
    arq = config.OMNIUS_DADOS / "brutos" / "arvore" / f"{numero}.json.gz"
    if not arq.exists():
        raise SystemExit(f"{numero}: sem árvore baixada ({arq})")
    with gzip.open(arq, "rt", encoding="utf-8") as f:
        bruto = json.load(f)
    paginas = bruto["paginas"]

    nos, acoes, vistos = [], [], set()
    for html in paginas:
        for no in _nos(html):
            if no.get("id") not in vistos:
                vistos.add(no.get("id"))
                nos.append(no)
        acoes += _acoes(html)

    por_no: dict[str, list[dict]] = {}
    for a in acoes:
        por_no.setdefault(a.get("no"), []).append(a)

    raiz = next(n for n in nos if n["tipo"] == "PROCESSO" and n.get("pai") is None)
    pastas = {n["id"]: n for n in nos if n["tipo"] == "PASTA"}
    # A página principal já traz o conteúdo de uma pasta (em geral a última) e as
    # demais vêm depois; a ordem da árvore é a das pastas, e dentro delas a do SEI.
    def numero_pasta(no: dict) -> int:
        pai = no.get("pai") or ""
        return int(pai[5:]) if pai.startswith("PASTA") and pai[5:].isdigit() else 0

    conteudo = [n for n in nos if n["tipo"] in CONTEUDO and n.get("pai") is not None]
    documentos = []
    for no in sorted(conteudo, key=numero_pasta):  # sort estável: mantém a ordem dentro da pasta
        doc = dict(no)
        doc["ordem"] = len(documentos)
        doc["pasta"] = pastas.get(no["pai"], {}).get("titulo")
        doc["acessivel"] = no.get("link") != "about:blank" and no.get("acessivel") is not False
        doc["formato"] = (no.get("icone") or "").rsplit("/", 1)[-1].split(".", 1)[0] or None
        doc["acoes"] = por_no.get(no["id"], [])
        un = next((a for a in doc["acoes"] if a["tipo"] == "UNIDADE_GERADORA"), None)
        doc["unidade_geradora"] = {"nome": un.get("texto"), "sigla": un.get("sigla")} if un else None
        doc["assinaturas"] = [s for a in doc["acoes"] if a["tipo"] == "ASSINATURA"
                              for s in _assinaturas(a.get("texto") or "")]
        documentos.append(doc)

    return {
        "numero": numero,
        "protocolo": raiz.get("protocolo") or raiz.get("titulo"),
        "tipo_processo": raiz.get("descricao"),
        "id_procedimento": raiz.get("id"),
        "coletado_em": bruto.get("coletado_em"),
        "processo": {**raiz, "acoes": por_no.get(raiz["id"], [])},
        "pastas": [{"id": p["id"], "titulo": p.get("titulo")} for p in pastas.values()],
        "protocolos_declarados": sum(len(p["protocolos"]) for h in paginas[:1] for p in _pastas(h)),
        "documentos": documentos,
    }


SEM_ACESSO = "NÃO OBTEVE ACESSO"
COLUNAS = ["ordem", "protocolo", "id", "tipo", "pasta", "titulo", "formato", "acesso", "acessivel",
           "unidade_sigla", "unidade_nome", "assinaturas", "outras_acoes", "coletado_em"]


def linha_csv(d: dict, coletado_em: str | None = None) -> dict:
    """Um documento da árvore nas colunas do CSV. `coletado_em` é quando a árvore veio do SEI."""
    un = d["unidade_geradora"] or {}
    return {
        "ordem": d["ordem"], "protocolo": d.get("protocolo"), "id": d["id"], "tipo": d["tipo"],
        "pasta": d["pasta"], "titulo": d["titulo"], "formato": d["formato"],
        # O documento aparece na árvore, mas a caixa usada na consulta não pôde abri-lo.
        "acesso": "sim" if d["acessivel"] else SEM_ACESSO, "acessivel": d["acessivel"],
        "unidade_sigla": un.get("sigla"), "unidade_nome": un.get("nome"),
        "assinaturas": " | ".join(", ".join(v for v in s.values() if v) for s in d["assinaturas"]),
        "outras_acoes": ", ".join(sorted({a["tipo"] for a in d["acoes"]} - {"UNIDADE_GERADORA", "ASSINATURA"})),
        "coletado_em": coletado_em,
    }


def exportar(arv: dict) -> Path:
    pasta = config.EXTRACAO / arv["numero"]
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "arvore.json").write_text(json.dumps(arv, ensure_ascii=False, indent=2), encoding="utf-8")
    with (pasta / "documentos.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, delimiter=";")
        w.writeheader()
        w.writerows(linha_csv(d, arv.get("coletado_em")) for d in arv["documentos"])
    return pasta


def baixar(numeros: list[str], caixa: str, diario=None) -> None:
    """Pede ao Omnius a árvore no SEI (sempre de novo, para vir atualizada)."""
    print(f"CAIXA EM USO: {caixa}" + ("" if caixa == omnius.CAIXA else f"  (padrão: {omnius.CAIXA})"))
    cmd = omnius.comando(caixa, "arvore", *[a for n in numeros for a in ("--numero", n)])
    r = subprocess.run(cmd, cwd=omnius.OMNIUS_DIR, env=omnius.ambiente(diario))
    if r.returncode:
        raise SystemExit(f"omnius arvore falhou (código {r.returncode})")


def main(args: list[str]) -> None:
    sem_baixar = "--sem-baixar" in args
    caixa = omnius.CAIXA
    if "--caixa" in args:
        i = args.index("--caixa")
        caixa, args = args[i + 1], args[:i] + args[i + 2:]
    pasta = None
    if "--pasta" in args:
        i = args.index("--pasta")
        pasta, args = args[i + 1], args[:i] + args[i + 2:]
    numeros = ["".join(c for c in a if c.isdigit()) for a in args if not a.startswith("--")]
    if not numeros:
        raise SystemExit(__doc__)
    config.escolher_dados(pasta, seletor=True)
    # Cada linha vai para a janela e para o diário, que o painel web (Corrin) lê.
    diario = Diario("agamemnon", LOGS, tarefa=f"Árvore de {len(numeros)} processo(s)", caixa=caixa,
                    caixa_padrao=omnius.CAIXA, unidade="processos", destino=str(config.EXTRACAO),
                    etapas=["Baixar no SEI pelo Omnius", "Exportar a árvore"])
    diario.inicio(f"salvando em {config.DADOS}", etapa=0, feitos=0, total=len(numeros))
    try:
        if not sem_baixar:
            baixar(numeros, caixa, diario)
        for i, numero in enumerate(numeros, 1):
            arv = ler(numero)
            pasta = exportar(arv)
            docs = arv["documentos"]
            diario.diga(f"{arv['protocolo']} · {arv['tipo_processo']} · {len(docs)} documentos "
                        f"({arv['protocolos_declarados']} declarados) -> {pasta}", etapa=1, feitos=i, total=len(numeros))
    except BaseException as e:   # inclusive SystemExit: a rodada não fica "rodando" no painel
        diario.fim(f"parou: {e or type(e).__name__}", ok=False)
        raise
    diario.fim(f"{len(numeros)} árvore(s) exportada(s)", feitos=len(numeros), total=len(numeros))


if __name__ == "__main__":
    main(sys.argv[1:])
