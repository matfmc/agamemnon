"""Tabela única de uma caixa: uma linha por processo, com tudo o que os metadados dizem.

    uv run python -m agamemnon.tabela "EI CT Itaituba"

Não vai ao SEI: junta os CSVs mais recentes já gravados da caixa (a lista, as árvores, o
histórico e o catálogo dos documentos baixados) em
`<pasta>/agamemnon/caixas/<caixa>/tabela-processos-<data-hora>.csv`.

O que num banco seria outra tabela ligada ao processo vai em JSON dentro da célula:
`documentos` (um objeto por documento), `andamentos` (um por andamento) e as contagens
(`formatos`, `tipos_arquivo`, `situacoes`, `tipos_documento`, `unidades_geradoras`).

A data de um documento é a do primeiro andamento que cita o número SEI dele ("Gerado
documento", "Registro de documento externo"): é quando ele entrou no processo, e não a data
escrita no documento. O acesso vem do catálogo; a coluna `acesso` das árvores é só a visão da
caixa usada naquela consulta.

A tabela repete o histórico, e por isso tem CPF e nome de servidores: fica só na pasta de
salvamento. As células JSON passam do limite de 32 mil caracteres do Excel.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from . import config
from .caixa import _milhar, _pasta
from .config import LOGS
from .diario import Diario
from .documentos import SITUACAO, _detalhe, _tipo_documento

ETAPAS = ["Ler os CSVs da caixa", "Montar uma linha por processo", "Conferir os totais e gravar"]
COLUNAS = ["processo", "processo_numeros", "ano", "prefixo_protocolo", "caixa", "tipo_processo",
           "qtd_documentos", "qtd_pastas", "data_primeiro_documento", "data_ultimo_documento", "documentos_sem_data",
           "baixados", "inacessiveis", "inacessiveis_pct", "tamanho_mb", "paginas_pdf", "caracteres",
           "docs_com_texto", "pdf_para_ocr", "imagens_para_ocr",
           "unidade_geradora_principal", "qtd_unidades_geradoras", "docs_assinados",
           "qtd_andamentos", "data_primeiro_andamento", "data_ultimo_andamento", "dias_de_vida", "dias_sem_andamento",
           "qtd_unidades", "qtd_usuarios", "unidade_ultimo_andamento",
           "arvore_coletada_em", "historico_coletado_em",
           "formatos", "tipos_arquivo", "situacoes", "tipos_documento", "unidades_geradoras",
           "documentos", "andamentos"]
EM_JSON = COLUNAS[COLUNAS.index("formatos"):]

_CITADO = re.compile(r"\d{5}\.\d{6}/\d{4}-\d{2}|\b\d{7,9}\b")   # processo com máscara ou número SEI
csv.field_size_limit(10 ** 9)


def _iso(data_hora: str) -> str:
    """'23/11/2026 18:13' -> '2026-11-23 18:13', que ordena como texto."""
    m = re.match(r"(\d\d)/(\d\d)/(\d{4})(.*)", data_hora or "")
    return f"{m[3]}-{m[2]}-{m[1]}{m[4]}" if m else (data_hora or "")


def _dias(de: str, ate: str) -> int | str:
    try:
        return (datetime.fromisoformat(ate[:10]) - datetime.fromisoformat(de[:10])).days
    except ValueError:
        return ""


def _num(v, tipo=int):
    try:
        return tipo(v)
    except (TypeError, ValueError):
        return 0


def _contagem(valores) -> dict:
    return dict(Counter(v for v in valores if v).most_common())


def datas_citadas(andamentos: list[dict]) -> dict[str, str]:
    """Número SEI (ou processo com máscara) -> data do primeiro andamento que o cita."""
    datas: dict[str, str] = {}
    for a in andamentos:
        quando = _iso(a["data_hora"])
        for n in _CITADO.findall(a["descricao"] or ""):
            if n not in datas or quando < datas[n]:
                datas[n] = quando
    return datas


def linha(numero: str, mascara: str, origem: str, arvore: list[dict], andamentos: list[dict], catalogo: list[dict]) -> dict:
    """A linha de um processo, a partir das linhas dele em cada CSV."""
    datas = datas_citadas(andamentos)
    do_catalogo = {c["id_documento"]: c for c in catalogo}
    docs = []
    for d in arvore:
        c = do_catalogo.pop(d["id"], {})
        docs.append({
            "ordem": _num(d["ordem"]), "sei": d["protocolo"], "id": d["id"], "tipo": d["tipo"], "titulo": d["titulo"],
            "tipo_documento": _tipo_documento(d["titulo"]), "formato": d["formato"], "pasta": d["pasta"],
            "data": datas.get(d["protocolo"], ""), "unidade": d["unidade_sigla"], "assinaturas": d["assinaturas"],
            "situacao": c.get("situacao", "fora do catálogo"), "inacessivel_por": (_detalhe(c) if c else None) or "",
            "tipo_arquivo": c.get("tipo_arquivo", ""), "extensao": c.get("extensao", ""),
            "tamanho_kb": _num(c.get("tamanho_kb"), float), "paginas": _num(c.get("paginas")),
            "caracteres": _num(c.get("caracteres")), "tem_texto": c.get("tem_texto", ""), "ocr": c.get("ocr", ""),
            "arquivo": c.get("arquivo", ""), "texto": c.get("texto", "")})
    for c in do_catalogo.values():   # o catálogo é mais novo: pode ter documento que a árvore gravada ainda não tem
        docs.append({
            "ordem": _num(c["ordem"]), "sei": c["sei"], "id": c["id_documento"], "tipo": "", "titulo": c["titulo"],
            "tipo_documento": _tipo_documento(c["titulo"]), "formato": c["formato_sei"], "pasta": "",
            "data": datas.get(c["sei"], ""), "unidade": "", "assinaturas": "",
            "situacao": c["situacao"], "inacessivel_por": _detalhe(c) or "", "tipo_arquivo": c["tipo_arquivo"],
            "extensao": c["extensao"], "tamanho_kb": _num(c["tamanho_kb"], float), "paginas": _num(c["paginas"]),
            "caracteres": _num(c["caracteres"]), "tem_texto": c["tem_texto"], "ocr": c["ocr"],
            "arquivo": c["arquivo"], "texto": c["texto"]})
    docs.sort(key=lambda d: d["ordem"])

    datas_docs = sorted(d["data"] for d in docs if d["data"])
    inacessiveis = sum(1 for d in docs if d["inacessivel_por"])
    geradoras = _contagem(d["unidade"] for d in docs)
    hist = [{"ordem": _num(a["ordem"]), "data_hora": _iso(a["data_hora"]), "unidade": a["unidade"],
             "usuario_cpf": a["usuario_cpf"], "usuario_nome": a["usuario_nome"], "descricao": a["descricao"]}
            for a in andamentos]
    hist.sort(key=lambda a: a["ordem"])
    quando = sorted(a["data_hora"] for a in hist)
    hist_coletado = next((a.get("coletado_em") or "" for a in andamentos), "")
    return {
        "processo": mascara, "processo_numeros": numero, "ano": mascara[-7:-3], "prefixo_protocolo": numero[:5],
        "caixa": origem, "tipo_processo": next((d["tipo_processo"] for d in arvore), ""),
        "qtd_documentos": len(docs), "qtd_pastas": len({d["pasta"] for d in docs if d["pasta"]}),
        "data_primeiro_documento": datas_docs[0] if datas_docs else "",
        "data_ultimo_documento": datas_docs[-1] if datas_docs else "",
        "documentos_sem_data": len(docs) - len(datas_docs),
        "baixados": sum(1 for d in docs if d["situacao"] == SITUACAO["ok"]), "inacessiveis": inacessiveis,
        "inacessiveis_pct": round(100 * inacessiveis / len(docs), 1) if docs else "",
        "tamanho_mb": round(sum(d["tamanho_kb"] for d in docs) / 1024, 1),
        "paginas_pdf": sum(d["paginas"] for d in docs), "caracteres": sum(d["caracteres"] for d in docs),
        "docs_com_texto": sum(1 for d in docs if d["tem_texto"] == "sim"),
        "pdf_para_ocr": sum(1 for d in docs if d["ocr"].startswith("PRECISA: PDF")),
        "imagens_para_ocr": sum(1 for d in docs if d["ocr"].startswith("PRECISA: imagem")),
        "unidade_geradora_principal": next(iter(geradoras), ""), "qtd_unidades_geradoras": len(geradoras),
        "docs_assinados": sum(1 for d in docs if d["assinaturas"]),
        "qtd_andamentos": len(hist), "data_primeiro_andamento": quando[0] if quando else "",
        "data_ultimo_andamento": quando[-1] if quando else "",
        "dias_de_vida": _dias(quando[0], quando[-1]) if quando else "",
        "dias_sem_andamento": _dias(quando[-1], hist_coletado) if quando and hist_coletado else "",
        "qtd_unidades": len({a["unidade"] for a in hist}), "qtd_usuarios": len({a["usuario_cpf"] for a in hist}),
        "unidade_ultimo_andamento": hist[-1]["unidade"] if hist else "",
        "arvore_coletada_em": next((d.get("coletado_em") or "" for d in arvore), ""),
        "historico_coletado_em": hist_coletado,
        "formatos": _contagem(d["formato"] for d in docs), "tipos_arquivo": _contagem(d["tipo_arquivo"] for d in docs),
        "situacoes": _contagem(d["inacessivel_por"] and f"inacessível: {d['inacessivel_por']}" or d["situacao"] for d in docs),
        "tipos_documento": _contagem(d["tipo_documento"] for d in docs), "unidades_geradoras": geradoras,
        "documentos": docs, "andamentos": hist}


def _mais_recente(pasta: Path, padrao: str, o_que: str) -> Path:
    arquivos = sorted(pasta.glob(padrao))
    if not arquivos:
        raise SystemExit(f"falta {o_que} em {pasta} ({padrao})")
    return arquivos[-1]


def _por_processo(arquivo: Path, diario: Diario, etapa_feitos: int) -> tuple[dict[str, list[dict]], int]:
    grupos: dict[str, list[dict]] = defaultdict(list)
    n = 0
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        for n, l in enumerate(csv.DictReader(f, delimiter=";"), 1):
            grupos[l["processo_numeros"]].append(l)
    diario.diga(f"{arquivo.name}: {_milhar(n)} linhas de {_milhar(len(grupos))} processos", etapa=0, feitos=etapa_feitos, total=4)
    return grupos, n


def gravar(linhas: list[dict], arquivo: Path) -> None:
    with arquivo.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, delimiter=";", quoting=csv.QUOTE_ALL)
        w.writeheader()
        for l in linhas:
            w.writerow({**l, **{c: json.dumps(l[c], ensure_ascii=False, separators=(",", ":")) for c in EM_JSON}})


def rodar(origem: str, pasta: str | None = None) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    diario = Diario("agamemnon", LOGS, tarefa=f"Tabela de processos da caixa {origem} (sem ir ao SEI)",
                    unidade="processos", etapas=ETAPAS, destino=str(da_caixa))
    try:
        diario.inicio(f"juntando os CSVs mais recentes de {da_caixa}", etapa=0)
        arq_lista = _mais_recente(da_caixa, "processos-*.csv", "a lista da caixa")
        with arq_lista.open(encoding="utf-8-sig", newline="") as f:
            lista = [(l["processo_numeros"], l["processo"]) for l in csv.DictReader(f, delimiter=";")]
        diario.diga(f"{arq_lista.name}: {_milhar(len(lista))} processos", etapa=0, feitos=1, total=4)
        arvores, n_arv = _por_processo(_mais_recente(da_caixa, "documentos-*.csv", "o CSV das árvores"), diario, 2)
        historicos, n_hist = _por_processo(_mais_recente(da_caixa, "historico-*.csv", "o CSV do histórico"), diario, 3)
        catalogos, n_cat = _por_processo(_mais_recente(da_caixa, "catalogo-documentos-*.csv", "o catálogo"), diario, 4)

        linhas = []
        for i, (numero, mascara) in enumerate(lista, 1):
            linhas.append(linha(numero, mascara, origem, arvores.get(numero, []), historicos.get(numero, []),
                                catalogos.get(numero, [])))
            diario.andamento(f"montando {mascara}", etapa=1, feitos=i, total=len(lista), sem_linha=bool(i % 200 and i != len(lista)))

        # Conferir: nada do que os CSVs têm pode sumir na tabela, e nenhum processo pode ficar de fora.
        na_lista = {n for n, _ in lista}
        docs = [d for l in linhas for d in l["documentos"]]
        so_catalogo = sum(1 for d in docs if not d["tipo"])
        fora_catalogo = sum(1 for d in docs if d["situacao"] == "fora do catálogo")
        problemas = [texto for errado, texto in [
            (set(arvores) - na_lista, "há processo nas árvores que não está na lista"),
            (set(historicos) - na_lista, "há processo no histórico que não está na lista"),
            (set(catalogos) - na_lista, "há processo no catálogo que não está na lista"),
            (len(docs) - so_catalogo != n_arv, f"documentos das árvores: {len(docs) - so_catalogo} na tabela, {n_arv} no CSV"),
            (len(docs) - fora_catalogo != n_cat, f"documentos do catálogo: {len(docs) - fora_catalogo} na tabela, {n_cat} no CSV"),
            (sum(l["qtd_andamentos"] for l in linhas) != n_hist, "andamentos na tabela diferem do CSV do histórico"),
        ] if errado]
        if problemas:
            for p in problemas:
                diario.diga(f"NÃO CONFERE: {p}", nivel="erro", etapa=2)
            diario.fim("PAROU: os totais não conferem; nenhuma tabela foi gravada", ok=False, etapa=2)
            return 1
        arq = da_caixa / f"tabela-processos-{datetime.now():%Y-%m-%d-%H%M}.csv"
        gravar(linhas, arq)
    except BaseException as e:
        diario.fim(f"interrompido: {type(e).__name__}", ok=False)
        raise
    faltas = {"sem árvore": sum(1 for l in linhas if not l["arvore_coletada_em"]),
              "sem histórico": sum(1 for l in linhas if not l["qtd_andamentos"]),
              "documentos sem data": sum(l["documentos_sem_data"] for l in linhas),
              "documentos só no catálogo": so_catalogo, "documentos fora do catálogo": fora_catalogo}
    diario.diga("totais conferem com os CSVs · " + " · ".join(f"{k}: {_milhar(v)}" for k, v in faltas.items()),
                nivel="aviso" if any(faltas.values()) else "ok", etapa=2, contadores={"documentos": len(docs), "andamentos": n_hist})
    diario.fim(f"CONCLUÍDO: {_milhar(len(linhas))} processos, {_milhar(len(docs))} documentos e {_milhar(n_hist)} andamentos "
               f"em {arq} ({arq.stat().st_size / 1e6:.0f} MB)", etapa=2, feitos=len(linhas), total=len(lista))
    return 0


def main(args: list[str]) -> int:
    if not args or "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    pasta = None
    if "--pasta" in args:
        i = args.index("--pasta")
        pasta, args = args[i + 1], args[:i] + args[i + 2:]
    return rodar(args[0], pasta)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
