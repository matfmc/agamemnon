"""Pacote de texto de um processo para o modelo ler, sem ir ao SEI e sem modelo.

Um pacote tem três partes: o índice dos documentos, os andamentos e o texto. Vão inteiros (até
`TETO_DOC` caracteres) os documentos que decidem as perguntas do formulário, pelo título (auto,
termos, relatórios, decisões, pareceres, notificações, AR, certidões, editais, alegações, ofícios,
recursos, resumos, informações e notas técnicas) e o último documento. Dos demais vão só trechos
em volta de palavras-chave. O pacote diz, documento a documento, se o texto está inteiro, cortado
ou em trechos.

Documento cancelado ou sem acesso não entra (decisão de 24/11/2026: na caixa EI CT Itaituba, o
inacessível conta como removido ou cancelado). Documento movido e processo anexado também não.

`ordem` muda só a ordem dos textos, e as duas leituras recebem o mesmo conteúdo em ordens
diferentes, para não lerem do mesmo jeito:

- `recente`: do documento mais recente para o mais antigo;
- `prioridade`: primeiro os que reúnem o processo (decisões, julgamentos, resumos, relatórios,
  informações, notas técnicas, pareceres), do mais recente para o mais antigo, depois os demais;
- `direta`: na ordem do processo.

`foco` monta o pacote menor da revisão: índice e andamentos completos, mas texto só dos
documentos citados pelas leituras, dos que o título liga às perguntas em revisão e trechos dos que
têm as palavras-chave delas. Os demais aparecem só no índice.
"""
from __future__ import annotations

import re
from pathlib import Path

from .visualizador import relocar

TETO_DOC = 40_000          # caracteres por documento inteiro
JANELA = 600               # caracteres de cada lado de uma palavra-chave
MAX_TRECHOS = 6            # trechos por documento não essencial
DESCRICAO_ANDAMENTO = 160  # caracteres da descrição de cada andamento

_I = re.IGNORECASE
ESSENCIAL = re.compile(
    r"^\s*(auto de infra|termo de (embargo|apreens|dep[óo]sito|destrui|demoli|suspens|compromisso)|"
    r"relat[óo]rio|decis[ãa]o|julgamento|parecer|cota|resumo|extrato|"
    r"despacho decis|notifica|aviso de recebimento|certid[ãa]o|edital|alega[çc][õo]es|of[íi]cio|"
    r"requerimento|recurso|defesa|nota t[ée]cnica|informa[çc][ãa]o)", _I)
# os que reúnem o processo: vão primeiro na ordem `prioridade`
AGREGADOR = re.compile(r"^\s*(decis[ãa]o|julgamento|despacho decis|resumo|extrato|relat[óo]rio|informa[çc][ãa]o|"
                       r"nota t[ée]cnica|parecer|cota|certid[ãa]o)", _I)
CHAVE = re.compile(r"prescri|convers[ãa]o|\bPRAD\b|recupera[çc][ãa]o de [áa]rea|alega[çc][õo]es finais|"
                   r"ci[êe]ncia|julg|homolog|embarg|apreens|\bPFE\b|procuradoria", _I)
FORA = ("NÃO OBTEVE ACESSO", "cancelad")

# por pergunta: títulos que importam e palavras-chave no texto, para o pacote da revisão
_DECISAO = r"decis[ãa]o|julgamento|recurso|homolog|despacho decis|resumo|extrato|certid[ãa]o"
FOCO = {
    "01": (r"auto de infra|relat[óo]rio de fiscaliza", None), "02": (r"auto de infra", None),
    "03": (r"auto de infra|termo de embargo|" + _DECISAO, r"embarg"),
    "04": (r"auto de infra|termo de (apreens|dep[óo]sito)|" + _DECISAO, r"apreens"),
    "05": (None, None), "06": (None, None), "07": (None, None),
    "10": (_DECISAO + r"|parecer|nota t[ée]cnica|informa", r"prescri"),
    "11": (_DECISAO + r"|parecer|nota t[ée]cnica", r"julg|homolog"),
    "12": (_DECISAO + r"|parecer|nota t[ée]cnica", r"julg|homolog|recurso"),
    "13": (_DECISAO, r"julg|homolog"),
    "14": (_DECISAO + r"|termo de compromisso|requerimento|parecer", r"convers[ãa]o"),
    "15": (_DECISAO + r"|termo de compromisso|prad|projeto", r"\bPRAD\b|recupera[çc][ãa]o de [áa]rea"),
    "16": (r"auto de infra|notifica|aviso de recebimento|certid[ãa]o|edital|of[íi]cio|ci[êe]ncia", r"ci[êe]ncia"),
    "17": (r"relat[óo]rio", r"circunstanciad"),
    "18": (r"alega|edital|notifica|of[íi]cio|aviso de recebimento|certid[ãa]o", r"alega[çc][õo]es finais"),
    "19": (None, None), "20": (r"auto de infra", None),
    "21": (r"parecer|cota|nota|despacho|of[íi]cio|" + _DECISAO, r"\bPFE\b|procuradoria"),
}


def entra(d: dict) -> bool:
    """Documento que entra no pacote: tipo DOCUMENTO, baixado ou com erro, nem cancelado nem sem acesso."""
    situacao = d.get("situacao") or ""
    return d.get("tipo") == "DOCUMENTO" and not any(f.lower() in situacao.lower() for f in FORA) \
        and "cancelad" not in (d.get("inacessivel_por") or "").lower()


def ultimo(docs: list[dict]) -> dict | None:
    """O último documento: o de maior ordem entre os que entram."""
    return max(docs, key=lambda d: int(d.get("ordem") or 0), default=None)


def trechos(texto: str, chave: re.Pattern = CHAVE) -> list[str]:
    """Trechos em volta das palavras-chave, sem sobreposição, até MAX_TRECHOS."""
    saida, fim = [], -1
    for m in chave.finditer(texto):
        if m.start() < fim:
            continue
        a, b = max(0, m.start() - JANELA), min(len(texto), m.end() + JANELA)
        saida.append(("…" if a else "") + texto[a:b] + ("…" if b < len(texto) else ""))
        fim = b
        if len(saida) >= MAX_TRECHOS:
            break
    return saida


def _ler(caminho: str, documentos: Path | None) -> str:
    if not caminho:
        return ""
    p = Path(relocar(caminho, documentos))
    try:
        return p.read_text(encoding="utf-8", errors="replace").strip() if p.exists() else ""
    except OSError:
        return ""


def _linha_doc(d: dict) -> str:
    return (f"[{d.get('ordem')}] SEI {d.get('sei') or '-'} · {d.get('data') or 'sem data'} · "
            f"{d.get('unidade') or '-'} · {d.get('titulo') or '-'}")


def foco_de(perguntas: list[str], seis: set[str]) -> dict:
    """O foco da revisão: SEI citados pelas leituras e títulos/palavras das perguntas (`pNN` ou `NN`)."""
    nums = [p.removeprefix("p") for p in perguntas]
    titulos = [t for n in nums if (t := FOCO.get(n, (None, None))[0])]
    chaves = [c for n in nums if (c := FOCO.get(n, (None, None))[1])]
    return {"seis": {re.sub(r"\D", "", s) for s in seis} - {""},
            "titulo": re.compile(r"^\s*(" + "|".join(titulos) + ")", _I) if titulos else None,
            "chave": re.compile("|".join(chaves), _I) if chaves else None}


def _ordenar(docs: list[dict], ordem: str) -> list[dict]:
    pela_ordem = sorted(docs, key=lambda d: int(d.get("ordem") or 0))
    if ordem == "direta":
        return pela_ordem
    recente = list(reversed(pela_ordem))
    if ordem == "prioridade":
        return [d for d in recente if AGREGADOR.search(d.get("titulo") or "")] + \
               [d for d in recente if not AGREGADOR.search(d.get("titulo") or "")]
    return recente


def montar(proc: dict, documentos: Path | None = None, ordem: str = "recente", foco: dict | None = None) -> tuple[str, dict]:
    """O texto do pacote e um resumo do que entrou (para o registro da rodada)."""
    docs = [d for d in proc["documentos"] if entra(d)]
    fora = len(proc["documentos"]) - len(docs)
    ult = ultimo(docs)
    partes = [f"PROCESSO {proc['processo']} · tipo: {proc.get('tipo_processo') or '-'} · "
              f"{len(docs)} documentos no pacote ({fora} fora: cancelados, sem acesso, movidos ou anexados) · "
              f"{len(proc['andamentos'])} andamentos",
              "", "== ÍNDICE DOS DOCUMENTOS ([ordem] SEI · data de entrada · unidade geradora · título), na ordem do processo"]
    partes += [_linha_doc(d) for d in sorted(docs, key=lambda d: int(d.get("ordem") or 0))]
    partes += ["", "== ANDAMENTOS (data e hora · unidade · descrição), do mais antigo para o mais novo"]
    for a in proc["andamentos"]:
        desc = " ".join((a.get("descricao") or "").split())
        if len(desc) > DESCRICAO_ANDAMENTO:
            desc = desc[:DESCRICAO_ANDAMENTO] + "…"
        partes.append(f"{a.get('data_hora') or '-'} · {a.get('unidade') or '-'} · {desc}")
    rotulo = {"recente": "do mais recente para o mais antigo",
              "prioridade": "primeiro decisões, resumos e relatórios (do mais recente para o mais antigo), depois os demais",
              "direta": "na ordem do processo"}.get(ordem, ordem)
    partes += ["", f"== TEXTO DOS DOCUMENTOS ({rotulo})" + (" · PACOTE DA REVISÃO: só os documentos ligados aos itens" if foco else "")]
    resumo = {"documentos": len(docs), "fora": fora, "inteiros": 0, "cortados": 0, "em_trechos": 0, "sem_texto": 0}
    blocos = []
    for d in _ordenar(docs, ordem):
        titulo = d.get("titulo") or ""
        cab = "--- " + _linha_doc(d)
        if foco is not None:
            citado = re.sub(r"\D", "", d.get("sei") or "") in foco["seis"]
            pelo_titulo = bool(foco["titulo"] and foco["titulo"].search(titulo))
            inteiro = citado or pelo_titulo or d is ult
            chave = foco["chave"]
            if not inteiro and not chave:
                continue
        else:
            inteiro = bool(ESSENCIAL.search(titulo)) or d is ult
            chave = CHAVE
        texto = _ler(d.get("texto") or "", documentos)
        if not texto:
            if inteiro:
                resumo["sem_texto"] += 1
                blocos.append(f"{cab} · SEM TEXTO (imagem sem OCR, erro ou vazio)")
            continue
        if inteiro:
            if len(texto) > TETO_DOC:
                resumo["cortados"] += 1
                blocos.append(f"{cab} · CORTADO: primeiros {TETO_DOC:,} de {len(texto):,} caracteres\n{texto[:TETO_DOC]}")
            else:
                resumo["inteiros"] += 1
                blocos.append(f"{cab} · INTEIRO\n{texto}")
        else:
            achados = trechos(texto, chave)
            if achados:
                resumo["em_trechos"] += 1
                blocos.append(f"{cab} · SÓ TRECHOS com palavras-chave ({len(texto):,} caracteres no total)\n"
                              + "\n[…]\n".join(achados))
            elif foco is None:
                blocos.append(f"{cab} · TEXTO OMITIDO: sem palavra-chave ({len(texto):,} caracteres)")
    texto = "\n".join(partes + blocos)
    resumo["caracteres"] = len(texto)
    return texto, resumo
