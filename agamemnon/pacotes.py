"""Pacote de texto de um processo para o modelo ler, sem ir ao SEI e sem modelo.

Um pacote tem três partes: o índice dos documentos, os andamentos e o texto. Vão inteiros (até
`TETO_DOC` caracteres) os documentos que decidem as perguntas do formulário, pelo título (auto,
termos, relatórios, decisões, pareceres, notificações, AR, certidões, editais, alegações, ofícios,
recursos) e o último documento. Dos demais vão só trechos em volta de palavras-chave. O pacote
diz, documento a documento, se o texto está inteiro, cortado ou em trechos.

Documento cancelado ou sem acesso não entra (decisão de 24/11/2026: na caixa EI CT Itaituba, o
inacessível conta como removido ou cancelado). Documento movido e processo anexado também não.

`ordem` (`direta` ou `inversa`) muda só a ordem dos textos: as duas leituras recebem o mesmo
conteúdo em ordens diferentes, para não lerem do mesmo jeito.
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
    r"relat[óo]rio de fiscaliza|relat[óo]rio circunstanciado|decis[ãa]o|julgamento|parecer|cota|"
    r"despacho decis|notifica|aviso de recebimento|certid[ãa]o|edital|alega[çc][õo]es|of[íi]cio|"
    r"requerimento|recurso|defesa|nota t[ée]cnica|informa[çc][ãa]o)", _I)
CHAVE = re.compile(r"prescri|convers[ãa]o|\bPRAD\b|recupera[çc][ãa]o de [áa]rea|alega[çc][õo]es finais|"
                   r"ci[êe]ncia|julg|homolog|embarg|apreens|\bPFE\b|procuradoria", _I)
FORA = ("NÃO OBTEVE ACESSO", "cancelad")


def entra(d: dict) -> bool:
    """Documento que entra no pacote: tipo DOCUMENTO, baixado ou com erro, nem cancelado nem sem acesso."""
    situacao = d.get("situacao") or ""
    return d.get("tipo") == "DOCUMENTO" and not any(f.lower() in situacao.lower() for f in FORA) \
        and "cancelad" not in (d.get("inacessivel_por") or "").lower()


def ultimo(docs: list[dict]) -> dict | None:
    """O último documento: o de maior ordem entre os que entram."""
    return max(docs, key=lambda d: int(d.get("ordem") or 0), default=None)


def trechos(texto: str) -> list[str]:
    """Trechos em volta das palavras-chave, sem sobreposição, até MAX_TRECHOS."""
    saida, fim = [], -1
    for m in CHAVE.finditer(texto):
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


def montar(proc: dict, documentos: Path | None = None, ordem: str = "direta") -> tuple[str, dict]:
    """O texto do pacote e um resumo do que entrou (para o registro da rodada)."""
    docs = [d for d in proc["documentos"] if entra(d)]
    fora = len(proc["documentos"]) - len(docs)
    ult = ultimo(docs)
    partes = [f"PROCESSO {proc['processo']} · tipo: {proc.get('tipo_processo') or '-'} · "
              f"{len(docs)} documentos no pacote ({fora} fora: cancelados, sem acesso, movidos ou anexados) · "
              f"{len(proc['andamentos'])} andamentos",
              "", "== ÍNDICE DOS DOCUMENTOS ([ordem] SEI · data de entrada · unidade geradora · título)"]
    partes += [_linha_doc(d) for d in docs]
    partes += ["", "== ANDAMENTOS (data e hora · unidade · descrição), do mais antigo para o mais novo"]
    for a in proc["andamentos"]:
        desc = " ".join((a.get("descricao") or "").split())
        if len(desc) > DESCRICAO_ANDAMENTO:
            desc = desc[:DESCRICAO_ANDAMENTO] + "…"
        partes.append(f"{a.get('data_hora') or '-'} · {a.get('unidade') or '-'} · {desc}")
    partes += ["", "== TEXTO DOS DOCUMENTOS"]
    resumo = {"documentos": len(docs), "fora": fora, "inteiros": 0, "cortados": 0, "em_trechos": 0, "sem_texto": 0}
    blocos = []
    for d in docs:
        texto = _ler(d.get("texto") or "", documentos)
        cab = "--- " + _linha_doc(d)
        if not texto:
            resumo["sem_texto"] += 1
            blocos.append(f"{cab} · SEM TEXTO (imagem sem OCR, erro ou vazio)")
            continue
        if ESSENCIAL.search(d.get("titulo") or "") or d is ult:
            if len(texto) > TETO_DOC:
                resumo["cortados"] += 1
                blocos.append(f"{cab} · CORTADO: primeiros {TETO_DOC:,} de {len(texto):,} caracteres\n{texto[:TETO_DOC]}")
            else:
                resumo["inteiros"] += 1
                blocos.append(f"{cab} · INTEIRO\n{texto}")
        else:
            achados = trechos(texto)
            if achados:
                resumo["em_trechos"] += 1
                blocos.append(f"{cab} · SÓ TRECHOS com palavras-chave ({len(texto):,} caracteres no total)\n"
                              + "\n[…]\n".join(achados))
            else:
                blocos.append(f"{cab} · TEXTO OMITIDO: sem palavra-chave ({len(texto):,} caracteres)")
    if ordem == "inversa":
        blocos.reverse()
    texto = "\n".join(partes + blocos)
    resumo["caracteres"] = len(texto)
    return texto, resumo
