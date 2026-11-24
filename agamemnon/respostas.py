"""Respostas do formulário sobre cada processo, sem modelo de linguagem e sem ir ao SEI.

    uv run python -m agamemnon.respostas "EI CT Itaituba"
    uv run python -m agamemnon.respostas "EI CT Itaituba" --gaijul C:\\outro\\autos.csv

Cruza a `tabela-processos-*.csv` mais recente da caixa com o CSV do GAIJUL (o banco de autos de
infração) mais recente de `<pasta>/gaijul/` e grava, ao lado da tabela,
`respostas-<data-hora>.csv`: uma linha por processo, na ordem da tabela.

Cada pergunta do formulário tem colunas com o prefixo `pNN_` e uma `pNN_fonte` que diz de onde
veio a resposta: `gaijul`, `titulo` (número ou instância lidos no título do documento),
`tipo_documento` (presença de um tipo na árvore), `arvore` (outro campo da árvore),
`andamentos`, `tipo_processo`, combinações com `+`, `pendente: modelo` (só um modelo de
linguagem lendo o documento responde) ou vazio (não há de onde tirar).

Quando GAIJUL e SEI respondem a mesma coisa, o valor principal é o do GAIJUL; o do SEI vai na
coluna `pNN_sei_...` (contraprova) e `pNN_diverge` diz "sim" quando não batem. Sem linha no
GAIJUL, o valor principal vem do SEI.

O cruzamento é pela coluna `processo` do GAIJUL reduzida a dígitos. Processo com mais de um
auto: as colunas que vêm de cada auto trazem um valor por auto, na ordem de `p02_numero_ai`,
separados por " | " (e "-" no lugar do valor vazio).

O que conta como "último documento" (perguntas 5 a 9): o de maior `ordem` na árvore entre os de
tipo DOCUMENTO (sem documento movido nem processo anexado), em qualquer situação. A data dele
(pergunta 7) é a da última assinatura registrada nos andamentos ("Assinado Documento <SEI>");
o campo `assinaturas` da árvore só traz nome, cargo e unidade, sem data. Sem assinatura, vai a
data em que o documento entrou no processo, e a fonte diz isso.

Antes de gravar, confere que sai uma linha por linha da tabela; se não bater, para sem gravar.
O arquivo tem o que a tabela tem de dado pessoal (nome de servidor nos intervalos da pergunta
19) e fica só na pasta de salvamento.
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
from .tabela import _mais_recente

ETAPAS = ["Ler o GAIJUL", "Responder processo a processo", "Conferir e gravar"]
PENDENTE = "pendente: modelo"
TRES_ANOS = 3 * 365   # dias: intervalo "acima de 3 anos" é o que passa disso
TOLERANCIA_DATA = 30  # dias entre a data do GAIJUL e a da assinatura no SEI para dizer que batem
SEP = " | "
csv.field_size_limit(10 ** 9)

CAMPOS_GAIJUL = ["numero_ai", "serie", "data_lavratura", "embargo", "termos_emb", "apreensao", "termos_apr",
                 "julgamento_1a", "data_julg_1a", "unidade_julg_1a", "julgamento_2a", "data_julg_2a", "unidade_julg_2a",
                 "prescrito", "data_decisao_prescricao", "avisos", "conversao_multa_1a", "prad_1a"]

# (número, pergunta, coluna principal, colunas). A ordem das colunas é a do CSV.
PERGUNTAS = [
    ("01", "É processo de auto de infração?", "p01_e_auto",
     ["p01_tipo_processo", "p01_e_auto", "p01_evidencias", "p01_docs_presentes", "p01_docs_faltando",
      "p01_tipo_pelo_resumo", "p01_fonte"]),
    ("02", "Nº do auto de infração", "p02_numero_ai", ["p02_numero_ai", "p02_fonte", "p02_sei_numero_ai", "p02_diverge"]),
    ("03", "Tem embargo? Nº do termo", "p03_embargo",
     ["p03_embargo", "p03_termos_embargo", "p03_fonte", "p03_sei_termos_embargo", "p03_diverge"]),
    ("04", "Tem apreensão? Nº do termo", "p04_apreensao",
     ["p04_apreensao", "p04_termos_apreensao", "p04_fonte", "p04_sei_termos_apreensao", "p04_diverge"]),
    ("05", "Tipo do último documento", "p05_tipo_ultimo_documento",
     ["p05_tipo_ultimo_documento", "p05_titulo_ultimo_documento", "p05_sei_ultimo_documento", "p05_fonte"]),
    ("06", "Unidade geradora do último documento", "p06_unidade_ultimo_documento",
     ["p06_unidade_ultimo_documento", "p06_fonte"]),
    ("07", "Data do último documento", "p07_data_ultimo_documento", ["p07_data_ultimo_documento", "p07_fonte"]),
    ("08", "Assunto do último documento", "p08_assunto_ultimo_documento", ["p08_assunto_ultimo_documento", "p08_fonte"]),
    ("09", "Resumo do último documento", "p09_resumo_ultimo_documento", ["p09_resumo_ultimo_documento", "p09_fonte"]),
    ("10", "Houve prescrição?", "p10_prescricao",
     ["p10_prescricao", "p10_fonte", "p10_apoio_gaijul_prescrito", "p10_apoio_gaijul_data_decisao_prescricao",
      "p10_apoio_gaijul_aviso_possivel_prescricao"]),
    ("11", "Decisão de julgamento de 1ª instância", "p11_decisao_1a",
     ["p11_decisao_1a", "p11_fonte", "p11_sei_decisoes_1a", "p11_diverge"]),
    ("12", "Decisão de julgamento de 2ª instância", "p12_decisao_2a",
     ["p12_decisao_2a", "p12_fonte", "p12_sei_decisoes_2a", "p12_diverge"]),
    ("13", "Data da decisão", "p13_data_decisao_1a",
     ["p13_data_decisao_1a", "p13_data_decisao_2a", "p13_fonte", "p13_sei_data_decisao_1a", "p13_sei_data_decisao_2a",
      "p13_diverge"]),
    ("14", "Houve conversão de multa?", "p14_conversao_multa",
     ["p14_conversao_multa", "p14_fonte", "p14_apoio_gaijul_conversao_multa_1a"]),
    ("15", "Há PRAD?", "p15_prad", ["p15_prad", "p15_fonte", "p15_apoio_gaijul_prad_1a"]),
    ("16", "Indícios de ciência da lavratura do auto", "p16_indicios",
     ["p16_indicios", "p16_qtd_indicios", "p16_fonte", "p16_confirmacao"]),
    ("17", "Há relatório circunstanciado?", "p17_relatorio_circunstanciado",
     ["p17_relatorio_circunstanciado", "p17_qtd", "p17_fonte"]),
    ("18", "Indícios de intimação para alegações finais", "p18_indicios",
     ["p18_indicios", "p18_qtd_indicios", "p18_fonte", "p18_confirmacao"]),
    ("19", "Intervalos de mais de 3 anos entre andamentos", "p19_qtd_intervalos_3anos",
     ["p19_qtd_intervalos_3anos", "p19_maior_intervalo_dias", "p19_intervalos_3anos", "p19_fonte"]),
    ("20", "Data de lavratura do auto", "p20_data_lavratura", ["p20_data_lavratura", "p20_fonte"]),
    ("21", "Manifestação da Procuradoria Federal Especializada", "p21_manifestacao_pfe",
     ["p21_manifestacao_pfe", "p21_evidencias", "p21_documentos_pfe", "p21_andamentos_pfe", "p21_outros_pgf_agu",
      "p21_fonte"]),
]
CATEGORICAS = {"01", "03", "04", "11", "12", "17", "21"}   # a cobertura mostra também os valores mais comuns
COLUNAS = ["processo", "processo_numeros", "gaijul_autos"] + [c for *_, cols in PERGUNTAS for c in cols]

# ---------- padrões sobre o título do documento (vistos nos títulos reais da caixa EI CT Itaituba)
_I = re.IGNORECASE
AUTO = re.compile(r"^\s*auto de infra[çc][ãa]o", _I)
NUM_AUTO = re.compile(r"auto de infra[çc][ãa]o\s*(?:-?\s*ai\b\s*)?(?:n\.?\s*[º°o]?\.?\s*)?(\d{3,})\s*[-/]?\s*([ab])?(?![a-z])", _I)
RELATORIO_FISC = re.compile(r"^\s*relat[óo]rio de fiscaliza", _I)
ANEXO = re.compile(r"^\s*anexo", _I)
TERMO_EMBARGO = re.compile(r"^\s*termo de embargo", _I)
TERMO_APREENSAO = re.compile(r"^\s*termo de apreens[ãa]o", _I)
CIRCUNSTANCIADO = re.compile(r"^\s*relat[óo]rio circunstanciado", _I)
JULGAMENTO = re.compile(r"^\s*(?:decis[ãa]o de julgamento|julgamento)\b", _I)
RECURSO = re.compile(r"^\s*(?:decis[ãa]o de recurso|decis[ãa]o da presid[êe]ncia)", _I)
INSTANCIA = re.compile(r"(\d)\s*[ºª°oa]?\s*\.?\s*-?\s*inst[âa]ncia", _I)
ALEGACOES = re.compile(r"alega[çc][õo]es\s+finais|aleg\.?\s*finais|\bAF\b", _I)
NAO_CIENCIA = re.compile(r"julgament|homologa|cadin|concilia", _I)
PFE = re.compile(r"\bS?E?PFE\b|PFE-", _I)
PGF_AGU = re.compile(r"\bPGF\b|\bAGU\b", _I)
UNIDADE_PFE = re.compile(r"\bPFE\b|SEPFE", _I)
TIPO_AUTO = re.compile(r"auto de infra|apura[çc][ãa]o de infra", _I)
ASSINADO = re.compile(r"^\s*assinado documento\s+(\d+)", _I)
SEM_SEI = re.compile(r"\s*\(\d+\)\s*$")

CIENCIA = [  # (rótulo, padrão): só conta se o título não for de alegações finais nem de julgamento
    ("Notificação", re.compile(r"^\s*notifica[çc][ãa]o", _I)),
    ("Aviso de Recebimento (AR)", re.compile(r"^\s*(?:aviso de recebimento|anexo\W*ar\b)", _I)),
    ("Certidão de Intimação Cumprida", re.compile(r"^\s*certid[ãa]o de intima[çc][ãa]o cumprida", _I)),
    ("Certidão de Impossibilidade de Notificação", re.compile(r"^\s*certid[ãa]o.{0,15}impossibilidade de notifica", _I)),
    ("Edital de intimação ou notificação", re.compile(r"^\s*edital\b(?:\s+de)?\s*(?:intima|notifica)|^\s*edital\s*\d", _I)),
    ("Ciência do AI", re.compile(r"ci[êe]ncia do ai", _I)),
]
ALEGACOES_FINAIS = [  # (rótulo, padrão), com ALEGACOES também no título (menos a peça do autuado)
    ("Edital de alegações finais", re.compile(r"^\s*(?:edital|publica[çc][ãa]o|anexo\W*edital)", _I)),
    ("Ofício ou notificação de alegações finais", re.compile(r"^\s*(?:of[íi]cio|notifica)", _I)),
    ("AR de alegações finais", re.compile(r"^\s*(?:aviso de recebimento|anexo\W*ar\b)", _I)),
    ("Peça de alegações finais apresentada", re.compile(r"^\s*alega[çc][õo]es finais", _I)),
]


def _digitos(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _sim(v: str) -> str:
    return {"true": "sim", "false": "não"}.get((v or "").strip().lower(), (v or "").strip())


def _contagem(rotulos) -> str:
    return SEP.join(f"{r}: {n}" for r, n in Counter(rotulos).most_common())


def _por_auto(autos: list[dict], valor) -> str:
    """Um valor por auto, na ordem de `p02_numero_ai`; vazio se nenhum auto tem valor."""
    vals = [valor(a) or "" for a in autos]
    if not any(vals):
        return ""
    return vals[0] if len(vals) == 1 else SEP.join(v or "-" for v in vals)


def _fonte(*partes: str) -> str:
    return "+".join(p for p in partes if p)


def _numero_gaijul(a: dict) -> str:
    return f"{a['numero_ai']}-{a['serie']}" if a["serie"] else a["numero_ai"]


def _chave_auto(numero: str, serie: str = "") -> tuple[str, str]:
    return (_digitos(numero).lstrip("0"), (serie or "").upper())


def numeros_auto(titulo: str) -> list[tuple[str, str]]:
    """Número e série lidos no título de um documento 'Auto de Infração'."""
    return [(m[1], (m[2] or "").upper()) for m in NUM_AUTO.finditer(titulo)]


def instancia(titulo: str) -> str:
    m = INSTANCIA.search(titulo)
    return m[1] if m else ""


def _bate_autos(gaijul: list[tuple[str, str]], sei: list[tuple[str, str]]) -> bool:
    """Cada auto de um lado tem par do outro (mesmo número; série igual ou ausente num deles)."""
    def par(a, lista):
        return any(a[0] == b[0] and (not a[1] or not b[1] or a[1] == b[1]) for b in lista)
    return all(par(a, sei) for a in gaijul) and all(par(b, gaijul) for b in sei)


def _datas_batem(gaijul: list[str], sei: list[str]) -> bool:
    for g in gaijul:
        try:
            dg = datetime.fromisoformat(g[:10])
        except ValueError:
            continue
        if min(abs((datetime.fromisoformat(s[:10]) - dg).days) for s in sei) > TOLERANCIA_DATA:
            return False
    return True


def _intervalos(andamentos: list[dict]) -> tuple[list[dict], int | str]:
    hist = sorted((a for a in andamentos if a.get("data_hora")), key=lambda a: a["ordem"])
    longos, maior = [], ""
    for antes, depois in zip(hist, hist[1:]):
        try:
            dias = (datetime.fromisoformat(depois["data_hora"]) - datetime.fromisoformat(antes["data_hora"])).days
        except ValueError:
            continue
        maior = dias if maior == "" else max(maior, dias)
        if dias > TRES_ANOS:
            longos.append({"inicio": antes["data_hora"], "fim": depois["data_hora"], "dias": dias,
                           "unidade": depois["unidade"], "usuario": depois["usuario_nome"]})
    return longos, maior


def responder(proc: dict, autos: list[dict]) -> dict:
    """As respostas de um processo. `proc` é a linha da tabela com `documentos` e `andamentos`
    já lidos do JSON; `autos` são as linhas do GAIJUL desse processo (pode ser vazia)."""
    docs = [d for d in proc["documentos"] if d.get("tipo") in ("DOCUMENTO", "")]
    ands = proc["andamentos"]
    tem_arvore = bool(proc["documentos"])
    autos = sorted(autos, key=lambda a: _chave_auto(a["numero_ai"], a["serie"]))
    g = "gaijul" if autos else ""
    r = {"processo": proc["processo"], "processo_numeros": proc["processo_numeros"], "gaijul_autos": len(autos)}

    assinado: dict[str, str] = {}   # SEI -> data da última assinatura
    for a in ands:
        m = ASSINADO.match(a.get("descricao") or "")
        if m and a.get("data_hora") and a["data_hora"] > assinado.get(m[1], ""):
            assinado[m[1]] = a["data_hora"]

    def data_doc(d) -> str:
        return (assinado.get(d["sei"]) or d.get("data") or "")[:10]

    def de(padrao):
        return [d for d in docs if padrao.search(d["titulo"])]

    # 1. É auto de infração?
    docs_auto = de(AUTO)
    tipo = proc.get("tipo_processo", "")
    evid = []
    if autos:
        evid.append(f"gaijul ({len(autos)} auto{'s' if len(autos) > 1 else ''})")
    if docs_auto:
        evid.append(f"documento Auto de Infração na árvore ({len(docs_auto)})")
    if TIPO_AUTO.search(tipo):
        evid.append("tipo do processo")
    obrig = [("auto de infração", docs_auto), ("relatório de fiscalização", de(RELATORIO_FISC)), ("anexos", de(ANEXO))]
    r.update({
        "p01_tipo_processo": tipo, "p01_e_auto": "sim" if evid else "não", "p01_evidencias": SEP.join(evid),
        "p01_docs_presentes": SEP.join(f"{n}: {len(ds)}" for n, ds in obrig if ds) if tem_arvore else "",
        "p01_docs_faltando": SEP.join(n for n, ds in obrig if not ds) if tem_arvore else "",
        "p01_tipo_pelo_resumo": "" if evid else PENDENTE,
        "p01_fonte": _fonte(g, "tipo_documento" if docs_auto else "", "tipo_processo" if tipo else "")})

    # 2. Nº do auto
    # O GAIJUL também tem auto com código alfanumérico (auto eletrônico): esse se procura inteiro
    # nos títulos, e o número que o título dá só conta se for pedaço do código.
    titulos_auto = " ".join(d["titulo"] for d in docs_auto).upper()
    codigos = [a["numero_ai"].upper() for a in autos if re.search(r"[A-Za-z]", a["numero_ai"])]
    no_titulo = [c for c in codigos if c in titulos_auto]
    sei_nums = [n for n in dict.fromkeys(n for d in docs_auto for n in numeros_auto(d["titulo"]))
                if not any(n[0] in c for c in no_titulo)]
    sei_txt = SEP.join([f"{n}-{s}" if s else n for n, s in sei_nums] + no_titulo)
    gai_nums = [_chave_auto(a["numero_ai"], a["serie"]) for a in autos if not re.search(r"[A-Za-z]", a["numero_ai"])]
    bate = (_bate_autos(gai_nums, [_chave_auto(n, s) for n, s in sei_nums])
            and len(no_titulo) == len(codigos))
    r.update({"p02_numero_ai": _por_auto(autos, _numero_gaijul) if autos else sei_txt,
              "p02_fonte": g or ("titulo" if sei_txt else ""), "p02_sei_numero_ai": sei_txt,
              "p02_diverge": ("não" if bate else "sim") if autos and sei_txt else ""})

    # 3 e 4. Embargo e apreensão
    for n, campo, termos, padrao, nome in (("03", "embargo", "termos_emb", TERMO_EMBARGO, "embargo"),
                                           ("04", "apreensao", "termos_apr", TERMO_APREENSAO, "apreensao")):
        no_sei = len(de(padrao))
        tem_g = any(_sim(a[campo]) == "sim" for a in autos)
        r.update({f"p{n}_{campo}": ("sim" if tem_g else "não") if autos else (("sim" if no_sei else "não") if tem_arvore else ""),
                  f"p{n}_termos_{nome}": _por_auto(autos, lambda a: a[termos]),
                  f"p{n}_fonte": g or ("tipo_documento" if tem_arvore else ""),
                  f"p{n}_sei_termos_{nome}": no_sei if tem_arvore else "",
                  f"p{n}_diverge": ("sim" if tem_g != bool(no_sei) else "não") if autos and tem_arvore else ""})

    # 5, 6 e 7. Último documento: maior ordem entre os de tipo DOCUMENTO
    ultimos = [d for d in proc["documentos"] if d.get("tipo") == "DOCUMENTO"]
    u = max(ultimos, key=lambda d: d["ordem"]) if ultimos else None
    if u:
        assinado_em = assinado.get(u["sei"], "")
        r.update({"p05_tipo_ultimo_documento": u["tipo_documento"], "p05_titulo_ultimo_documento": u["titulo"],
                  "p05_sei_ultimo_documento": u["sei"], "p05_fonte": "tipo_documento",
                  "p06_unidade_ultimo_documento": u["unidade"], "p06_fonte": "arvore" if u["unidade"] else "",
                  "p07_data_ultimo_documento": (assinado_em or u["data"])[:10],
                  "p07_fonte": "andamentos (assinatura)" if assinado_em else ("andamentos (entrada no processo)" if u["data"] else "")})
    for c in ("p08_assunto_ultimo_documento", "p09_resumo_ultimo_documento"):
        r[c], r[c[:4] + "fonte"] = "", PENDENTE

    # 10, 14 e 15. Só um modelo responde; o GAIJUL dá apoio
    r.update({"p10_prescricao": "", "p10_fonte": PENDENTE,
              "p10_apoio_gaijul_prescrito": _por_auto(autos, lambda a: _sim(a["prescrito"])),
              "p10_apoio_gaijul_data_decisao_prescricao": _por_auto(autos, lambda a: a["data_decisao_prescricao"]),
              "p10_apoio_gaijul_aviso_possivel_prescricao": _por_auto(
                  autos, lambda a: "sim" if re.search(r"poss[íi]vel prescri", a["avisos"], _I) else "não"),
              "p14_conversao_multa": "", "p14_fonte": PENDENTE,
              "p14_apoio_gaijul_conversao_multa_1a": _por_auto(autos, lambda a: _sim(a["conversao_multa_1a"])),
              "p15_prad": "", "p15_fonte": PENDENTE,
              "p15_apoio_gaijul_prad_1a": _por_auto(autos, lambda a: _sim(a["prad_1a"]))})

    # 11, 12 e 13. Julgamentos
    dec1 = [d for d in docs if JULGAMENTO.search(d["titulo"]) and instancia(d["titulo"]) == "1"]
    dec2 = [d for d in docs if (JULGAMENTO.search(d["titulo"]) and instancia(d["titulo"]) == "2") or RECURSO.search(d["titulo"])]
    for n, inst, sei_docs in (("11", "1a", dec1), ("12", "2a", dec2)):
        decidido = any(a[f"julgamento_{inst}"] and a[f"julgamento_{inst}"] != "EM JULGAMENTO" for a in autos)
        if autos:
            principal = _por_auto(autos, lambda a: a[f"julgamento_{inst}"] or "sem julgamento registrado")
        else:
            principal = (f"há decisão na árvore ({len(sei_docs)})" if sei_docs else "não há decisão na árvore") if tem_arvore else ""
        r.update({f"p{n}_decisao_{inst}": principal, f"p{n}_fonte": g or ("titulo" if tem_arvore else ""),
                  f"p{n}_sei_decisoes_{inst}": len(sei_docs) if tem_arvore else "",
                  f"p{n}_diverge": ("sim" if decidido != bool(sei_docs) else "não") if autos and tem_arvore else ""})
    sei1 = sorted({data_doc(d) for d in dec1} - {""})
    sei2 = sorted({data_doc(d) for d in dec2} - {""})
    g1 = [a["data_julg_1a"] for a in autos if a["data_julg_1a"]]
    g2 = [a["data_julg_2a"] for a in autos if a["data_julg_2a"]]
    comparar = [(gs, ss) for gs, ss in ((g1, sei1), (g2, sei2)) if gs and ss]
    r.update({"p13_data_decisao_1a": _por_auto(autos, lambda a: a["data_julg_1a"]) if autos else SEP.join(sei1),
              "p13_data_decisao_2a": _por_auto(autos, lambda a: a["data_julg_2a"]) if autos else SEP.join(sei2),
              "p13_fonte": ("gaijul" if g1 or g2 else "") or ("andamentos" if sei1 or sei2 else ""),
              "p13_sei_data_decisao_1a": SEP.join(sei1), "p13_sei_data_decisao_2a": SEP.join(sei2),
              "p13_diverge": ("sim" if not all(_datas_batem(gs, ss) for gs, ss in comparar) else "não") if comparar else ""})

    # 16 e 18. Indícios (a confirmação é do modelo)
    ciencia =[rot for d in docs if not ALEGACOES.search(d["titulo"]) and not NAO_CIENCIA.search(d["titulo"])
               for rot in [next((rot for rot, p in CIENCIA if p.search(d["titulo"])), "")] if rot]
    finais = [rot for d in docs if ALEGACOES.search(d["titulo"])
              for rot in [next((rot for rot, p in ALEGACOES_FINAIS if p.search(d["titulo"])), "")] if rot]
    for n, achados in (("16", ciencia), ("18", finais)):
        r.update({f"p{n}_indicios": _contagem(achados) if tem_arvore else "", f"p{n}_qtd_indicios": len(achados) if tem_arvore else "",
                  f"p{n}_fonte": "tipo_documento" if tem_arvore else "", f"p{n}_confirmacao": PENDENTE})
        if tem_arvore and not achados:
            r[f"p{n}_indicios"] = "nenhum"

    # 17. Relatório circunstanciado
    circ = len(de(CIRCUNSTANCIADO))
    r.update({"p17_relatorio_circunstanciado": ("sim" if circ else "não") if tem_arvore else "",
              "p17_qtd": circ if tem_arvore else "", "p17_fonte": "tipo_documento" if tem_arvore else ""})

    # 19. Intervalos entre andamentos
    longos, maior = _intervalos(ands)
    r.update({"p19_qtd_intervalos_3anos": len(longos) if maior != "" else "", "p19_maior_intervalo_dias": maior,
              "p19_intervalos_3anos": json.dumps(longos, ensure_ascii=False, separators=(",", ":")) if maior != "" else "",
              "p19_fonte": "andamentos" if maior != "" else ""})

    # 20. Data de lavratura
    r.update({"p20_data_lavratura": _por_auto(autos, lambda a: a["data_lavratura"]), "p20_fonte": g})

    # 21. Procuradoria Federal Especializada
    por_titulo = [d for d in docs if PFE.search(d["titulo"])]
    por_unidade = [d for d in docs if UNIDADE_PFE.search(d.get("unidade") or "")]
    ands_pfe = sum(1 for a in ands if UNIDADE_PFE.search(a.get("unidade") or ""))
    outros = sum(1 for d in docs if PGF_AGU.search(d["titulo"]) and not PFE.search(d["titulo"]))
    pfe_docs = {d["sei"]: d for d in por_titulo + por_unidade}.values()
    evid = [e for e, ok in (("título com PFE", por_titulo), ("documento gerado na PFE", por_unidade),
                            ("andamento em unidade da PFE", ands_pfe)) if ok]
    r.update({"p21_manifestacao_pfe": ("sim" if pfe_docs else "indício (só andamentos)" if ands_pfe else "não encontrada")
              if tem_arvore or ands else "",
              "p21_evidencias": SEP.join(evid), "p21_documentos_pfe": _contagem(d["tipo_documento"] for d in pfe_docs),
              "p21_andamentos_pfe": ands_pfe if ands else "", "p21_outros_pgf_agu": outros if tem_arvore else "",
              "p21_fonte": _fonte("titulo" if por_titulo else "", "arvore" if por_unidade else "", "andamentos" if ands_pfe else "")
              or ("titulo+arvore+andamentos" if tem_arvore or ands else "")})
    return {c: r.get(c, "") for c in COLUNAS}


# ---------- leitura, conferência e gravação

def ler_gaijul(arquivo: Path) -> tuple[dict[str, list[dict]], int]:
    """Autos do GAIJUL por processo (só dígitos) e o total de linhas lidas."""
    por: dict[str, list[dict]] = defaultdict(list)
    n = 0
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        leitor = csv.DictReader(f)
        faltam = [c for c in ["processo", *CAMPOS_GAIJUL] if c not in (leitor.fieldnames or [])]
        if faltam:
            raise SystemExit(f"o CSV do GAIJUL {arquivo} não tem as colunas {', '.join(faltam)}")
        for n, l in enumerate(leitor, 1):
            chave = _digitos(l["processo"])
            if chave:
                por[chave].append({c: (l[c] or "").strip() for c in CAMPOS_GAIJUL})
    return por, n


def ler_tabela(arquivo: Path):
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        for l in csv.DictReader(f, delimiter=";"):
            l["documentos"] = json.loads(l["documentos"] or "[]")
            l["andamentos"] = json.loads(l["andamentos"] or "[]")
            yield l


def gravar(linhas: list[dict], arquivo: Path) -> None:
    with arquivo.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, delimiter=";", quoting=csv.QUOTE_ALL)
        w.writeheader()
        w.writerows(linhas)


def cobertura(linhas: list[dict]) -> list[dict]:
    """Por pergunta: quantos processos têm resposta, por fonte, e quantas divergências."""
    saida = []
    for n, pergunta, principal, cols in PERGUNTAS:
        com = [l for l in linhas if str(l[principal]) != ""]
        fontes = Counter(l[f"p{n}_fonte"] or "(vazia)" for l in com)
        div = f"p{n}_diverge"
        valores = Counter(str(l[principal]) for l in com)
        saida.append({"pergunta": n, "texto": pergunta, "respondidos": len(com), "fontes": dict(fontes.most_common()),
                      "valores": dict(valores.most_common(4)) if n in CATEGORICAS else {},
                      "pendentes": sum(1 for l in linhas if l[f"p{n}_fonte"] == PENDENTE or l.get(f"p{n}_confirmacao") == PENDENTE),
                      "divergencias": sum(1 for l in linhas if l.get(div) == "sim") if div in cols else ""})
    return saida


def rodar(origem: str, pasta: str | None = None, gaijul: str | None = None) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    diario = Diario("agamemnon", LOGS, tarefa=f"Respostas do formulário da caixa {origem} (sem modelo e sem ir ao SEI)",
                    unidade="processos", etapas=ETAPAS, destino=str(da_caixa))
    try:
        arq_g = Path(gaijul) if gaijul else _mais_recente(config.DADOS / "gaijul", "*.csv", "o CSV do GAIJUL")
        arq_t = _mais_recente(da_caixa, "tabela-processos-*.csv", "a tabela de processos (rode antes agamemnon.tabela)")
        diario.inicio(f"lendo o GAIJUL {arq_g.name}", etapa=0)
        autos, n_g = ler_gaijul(arq_g)
        diario.diga(f"GAIJUL: {_milhar(n_g)} autos de {_milhar(len(autos))} processos", etapa=0)

        with arq_t.open(encoding="utf-8-sig", newline="") as f:
            total = sum(1 for _ in csv.DictReader(f, delimiter=";"))
        diario.diga(f"{arq_t.name}: {_milhar(total)} processos", etapa=1, feitos=0, total=total)
        linhas, casados, linhas_g = [], 0, 0
        for i, proc in enumerate(ler_tabela(arq_t), 1):
            seus = autos.get(proc["processo_numeros"], [])
            casados += bool(seus)
            linhas_g += len(seus)
            linhas.append(responder(proc, seus))
            diario.andamento(f"respondendo {proc['processo']}", etapa=1, feitos=i, total=total,
                             sem_linha=bool(i % 200 and i != total))
        diario.diga(f"cruzamento com o GAIJUL: {_milhar(casados)} de {_milhar(total)} processos ({_milhar(linhas_g)} autos)",
                    etapa=1, nivel="ok")

        if len(linhas) != total:
            diario.fim(f"PAROU: {_milhar(len(linhas))} respostas para {_milhar(total)} processos da tabela; nada foi gravado",
                       ok=False, etapa=2)
            return 1
        arq = da_caixa / f"respostas-{datetime.now():%Y-%m-%d-%H%M}.csv"
        gravar(linhas, arq)
    except BaseException as e:
        diario.fim(f"interrompido: {type(e).__name__}", ok=False)
        raise
    for c in cobertura(linhas):
        fontes = ", ".join(f"{f}: {_milhar(q)}" for f, q in c["fontes"].items())
        extra = (" · " + ", ".join(f"{v}: {_milhar(q)}" for v, q in c["valores"].items())) if c["valores"] else ""
        extra += f" · divergências: {_milhar(c['divergencias'])}" if c["divergencias"] != "" else ""
        extra += f" · pendentes para o modelo: {_milhar(c['pendentes'])}" if c["pendentes"] else ""
        diario.diga(f"p{c['pergunta']} {c['texto']}: {_milhar(c['respondidos'])} respondidos ({fontes or 'nenhuma fonte'}){extra}",
                    etapa=2)
    diario.fim(f"CONCLUÍDO: {_milhar(len(linhas))} processos em {arq}", etapa=2, feitos=len(linhas), total=total)
    return 0


def main(args: list[str]) -> int:
    if not args or "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    opcoes = {}
    for nome in ("--pasta", "--gaijul"):
        if nome in args:
            i = args.index(nome)
            opcoes[nome], args = args[i + 1], args[:i] + args[i + 2:]
    return rodar(args[0], opcoes.get("--pasta"), opcoes.get("--gaijul"))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
