"""Autuações de flora de uma caixa (Decreto 6.514/2008, arts. 43 a 60), em Excel.

    uv run python -m agamemnon.flora "EI CT Itaituba"

Não vai ao SEI nem usa modelo. Junta, por auto de infração, o enquadramento do GAIJUL com o que
já existe da caixa (tabela de processos, respostas sem modelo e, se houver, respostas do modelo)
e grava `flora-autuacoes-<data-hora>.xlsx` ao lado da tabela, com as abas:

- **Resumo:** os totais dos dois recortes e dos indícios de incêndio, por artigo, por ano de
  lavratura e por unidade de conservação.
- **Recorte geral:** autos com algum artigo da subseção de flora (43 a 60).
- **Recorte específico:** autos com algum dos artigos de `ESPECIFICO`.
- **Incêndios:** autos e processos com indício de fogo, com o trecho que o sustenta.
- **A conferir:** processos de auto sem linha no GAIJUL (o artigo é lido no texto) e autos do
  GAIJUL sem artigo.
- **Notas:** como cada coisa foi contada e o que ficou de fora.

Um auto entra num recorte quando qualquer um dos seus artigos (1, 2 e os vigentes depois do
julgamento) está nele. O indício de incêndio tem quatro níveis, do mais forte ao mais fraco:
artigo de fogo (`ARTIGOS_FOGO`); menção na descrição do auto no GAIJUL; menção no texto do
auto, do relatório de fiscalização ou dos termos, em frase que só aquele processo tem; e a mesma
menção em frase que se repete noutros processos. Não contam "arma de fogo", o fogo usado para
destruir bens apreendidos, nem a frase que se repete em `PADRAO` processos ou mais (contexto
copiado de relatório em relatório).

Processo sem linha no GAIJUL: os artigos citados junto do Decreto 6.514 são procurados no auto e
no relatório de fiscalização e, se nada aparecer, nos demais documentos com texto. É leitura por
regra, sujeita a erro, e por isso esses processos ficam fora dos totais dos recortes.

O arquivo tem nome de autuado e trechos de documentos: fica só na pasta de salvamento.
"""
from __future__ import annotations

import csv
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from . import config
from .caixa import _milhar, _pasta
from .config import LOGS
from .diario import Diario
from .respostas import AUTO, RELATORIO_FISC, TERMO_APREENSAO, TERMO_EMBARGO, TIPO_AUTO, _digitos, _sim, ler_tabela
from .tabela import _mais_recente
from .visualizador import relocar

ETAPAS = ["Ler o GAIJUL e as respostas", "Classificar autos e procurar no texto", "Conferir e gravar"]
FLORA = (43, 60)   # Subseção II da Seção III do Decreto 6.514/2008
ESPECIFICO = ("43", "49", "50", "51", "52", "58", "58-A", "58-B", "60")
ARTIGOS_FOGO = ("58", "58-A", "58-B")
INFRACOES = (24, 93)   # artigos do Decreto que descrevem infração; fora disso é rito ou sanção
NIVEIS = ["1 · artigo de fogo", "2 · descrição do auto (GAIJUL)", "3 · texto do processo, frase própria",
          "4 · texto do processo, frase repetida"]
MODELO = [("10", "Prescrição (modelo)"), ("11", "Julg. 1ª inst. (modelo)"), ("12", "Julg. 2ª inst. (modelo)"),
          ("14", "Conversão de multa (modelo)"), ("15", "PRAD (modelo)"), ("16", "Ciência do auto (modelo)"),
          ("17", "Relatório circunstanciado (modelo)"), ("18", "Intimação p/ alegações finais (modelo)"),
          ("21", "Manifestação da PFE (modelo)")]

_I = re.IGNORECASE
ART = re.compile(r"(\d{1,3})\s*-?\s*([AB])?\s*$", _I)
ART_TEXTO = re.compile(r"\bart(?:igo)?s?\.?\s*(?:n?[º°]\s*)?(\d{2,3})\s*[º°]?(?:\s*-\s*([AB])\b)?", _I)
DECRETO = re.compile(r"6\.?\s?514")
FOGO = re.compile(r"inc[êe]ndi\w*|queimad\w*|\bfogo\b", _I)
NAO_FOGO = re.compile(r"armas?\s+de\s+fogo|fogos?\s+de\s+artif\w*|c[ií]rculo\s+de\s+fogo", _I)
# Fogo usado pela fiscalização para destruir bens apreendidos não é incêndio: a menção cai
# quando a vizinhança fala de bens ou destruição e não fala de vegetação.
BENS = re.compile(r"destru|inutiliz|barrac|acampamento|\btrator|escavadeira|\bmotor|maquin[áa]rio|equipamento"
                  r"|\bbalsa|\bdraga", _I)
VEGETACAO = re.compile(r"florest|vegeta|pastage|capim|desmat|hectare|\bha\b|\bmata\b|campinarana", _I)
PADRAO = 12   # a mesma frase com fogo em tantos processos é texto padrão de relatório, e não indício
PECAS = (AUTO, RELATORIO_FISC, TERMO_EMBARGO, TERMO_APREENSAO)   # onde o indício de fogo é procurado


# ---------- artigos
def artigo(valor: str) -> str:
    """'ART-58' vira '58'; 'ART-58-A' e '58A' viram '58-A'. Vazio quando não há número."""
    m = ART.search((valor or "").strip())
    return "" if not m else m[1].lstrip("0") + (f"-{m[2].upper()}" if m[2] else "")


def _numero(art: str) -> int:
    return int(art.split("-")[0])


def na_flora(art: str) -> bool:
    return bool(art) and FLORA[0] <= _numero(art) <= FLORA[1]


def artigos_do_auto(auto: dict) -> list[str]:
    """Artigos do auto no GAIJUL, sem repetir: os da lavratura e os vigentes após julgamento."""
    vistos = []
    for campo in ("artigo_1", "artigo_2", "enq_vigente_1", "enq_vigente_2"):
        a = artigo(auto.get(campo, ""))
        if a and a not in vistos:
            vistos.append(a)
    return vistos


def artigos_no_texto(texto: str) -> Counter:
    """Artigos de infração citados perto de uma menção ao Decreto 6.514, com a contagem."""
    achados: Counter = Counter()
    for m in ART_TEXTO.finditer(texto):
        if INFRACOES[0] <= int(m[1]) <= INFRACOES[1] and DECRETO.search(texto[max(0, m.start() - 120):m.end() + 250]):
            achados[m[1] + (f"-{m[2].upper()}" if m[2] else "")] += 1
    return achados


def mencoes_de_fogo(texto: str) -> list[tuple[str, str]]:
    """Cada menção a fogo, incêndio ou queimada: a chave (a vizinhança, sem dígitos nem caixa,
    que é igual quando a frase se repete noutro documento) e o trecho para leitura."""
    texto = texto or ""
    limpo = NAO_FOGO.sub(lambda m: " " * len(m[0]), texto)
    saida = []
    for m in FOGO.finditer(limpo):
        vizinhanca = limpo[max(0, m.start() - 90):m.end() + 50]
        if BENS.search(vizinhanca) and not VEGETACAO.search(vizinhanca):
            continue
        chave = re.sub(r"\d", "#", " ".join(limpo[max(0, m.start() - 40):m.end() + 40].split()).lower())
        saida.append((chave, " ".join(texto[max(0, m.start() - 110):m.end() + 170].split())))
    return saida


def fogo_no_texto(texto: str) -> tuple[int, str]:
    """Quantas menções a fogo, incêndio ou queimada e o trecho em volta da primeira."""
    achados = mencoes_de_fogo(texto)
    return (len(achados), achados[0][1]) if achados else (0, "")


# ---------- leitura por processo
def _titulo(doc: dict) -> str:
    return doc.get("titulo") or ""


def mencoes_do_processo(docs: list[dict], ler) -> list[tuple[dict, list[tuple[str, str]]]]:
    """As menções a fogo de cada peça da fiscalização (auto, relatório de fiscalização, termos)."""
    saida = []
    for d in docs:
        if any(p.search(_titulo(d)) for p in PECAS):
            achadas = mencoes_de_fogo(ler(d))
            if achadas:
                saida.append((d, achadas))
    return saida


def repeticoes(por_processo: list[list]) -> Counter:
    """Em quantos processos cada frase com fogo aparece. A que se repete em muitos é contexto
    copiado de relatório em relatório (a dinâmica do desmatamento na região, por exemplo)."""
    em: Counter = Counter()
    for mencoes in por_processo:
        em.update({chave for _, achadas in mencoes for chave, _ in achadas})
    return em


def fogo_no_processo(mencoes: list, em: Counter | None = None, limite: int = PADRAO) -> dict | None:
    """Indício de fogo do processo: o documento com mais menções fora do texto padrão (frase
    em `limite` processos ou mais). O trecho é o da frase menos repetida; `repeticao` diz em
    quantos processos ela aparece (1 = só neste)."""
    em = em or Counter()
    melhor = None
    for d, achadas in mencoes:
        validas = sorted((em.get(chave, 1), i, trecho) for i, (chave, trecho) in enumerate(achadas)
                         if em.get(chave, 1) < limite)
        if validas and (melhor is None or (validas[0][0], -len(validas)) < (melhor["repeticao"], -melhor["mencoes"])):
            melhor = {"mencoes": len(validas), "trecho": validas[0][2], "repeticao": validas[0][0],
                      "sei": d.get("sei", ""), "documento": d.get("tipo_documento", "")}
    return melhor


def _nivel_texto(fogo_texto: dict) -> str:
    return NIVEIS[2] if fogo_texto.get("repeticao", 1) == 1 else NIVEIS[3]


SEM_FOGO = {"nivel": "", "trecho": "", "sei": "", "documento": "", "mencoes": "", "repeticao": ""}


def enquadramento_no_texto(docs: list[dict], ler) -> dict | None:
    """Artigos lidos no texto do processo: primeiro auto e relatório de fiscalização; sem
    nada neles, os demais documentos, e aí só os artigos citados mais de uma vez."""
    def somar(escolhidos):
        total, fonte = Counter(), None
        for d in escolhidos:
            c = artigos_no_texto(ler(d))
            if c and fonte is None:
                fonte = d
            total += c
        return total, fonte

    principais = [d for d in docs if AUTO.search(_titulo(d)) or RELATORIO_FISC.search(_titulo(d))]
    total, fonte = somar(principais)
    origem = "auto ou relatório de fiscalização"
    if not total:
        total, fonte = somar([d for d in docs if d not in principais])
        total = Counter({a: n for a, n in total.items() if n > 1})
        origem = "outros documentos"
    if not total:
        return None
    return {"artigos": sorted(total, key=lambda a: (-total[a], _numero(a))), "origem": origem,
            "sei": fonte.get("sei", ""), "documento": fonte.get("tipo_documento", "")}


def classificar(auto: dict, fogo_texto: dict | None = None) -> dict:
    """Recortes e nível do indício de incêndio de um auto do GAIJUL."""
    arts = artigos_do_auto(auto)
    n_desc, trecho_desc = fogo_no_texto(" ".join([auto.get("desc_ai", ""), auto.get("desc_sancao", "")]))
    if any(a in ARTIGOS_FOGO for a in arts):
        fogo = {**SEM_FOGO, "nivel": NIVEIS[0], "trecho": auto.get("desc_ai", "")}
    elif n_desc:
        fogo = {**SEM_FOGO, "nivel": NIVEIS[1], "trecho": trecho_desc, "mencoes": n_desc}
    elif fogo_texto:
        fogo = {**SEM_FOGO, "nivel": _nivel_texto(fogo_texto), **fogo_texto}
    else:
        fogo = dict(SEM_FOGO)
    return {"artigos": arts, "geral": any(na_flora(a) for a in arts), "especifico": any(a in ESPECIFICO for a in arts),
            "fogo": fogo}


# ---------- linhas do relatório
def _data(v: str):
    try:
        return date.fromisoformat((v or "")[:10])
    except ValueError:
        return v or ""


def _valor(v: str):
    v = (v or "").strip()
    if "," in v:
        v = v.replace(".", "").replace(",", ".")
    try:
        return float(v)
    except ValueError:
        return v


# (título, chave, largura, grupo). A ordem é a das colunas nas abas de autos.
COLUNAS = [
    ("Processo", "processo", 22, "id"), ("Nº do auto", "auto", 13, "id"),
    ("Lavratura", "lavratura", 12, "auto"), ("Ano", "ano", 7, "auto"), ("Artigos", "artigos", 12, "auto"),
    ("Recorte específico", "especifico", 11, "auto"), ("Descrição do artigo 1", "artigo_desc", 45, "auto"),
    ("Fonte do enquadramento", "fonte", 22, "auto"),
    ("Unidade de conservação", "uc", 32, "auto"), ("Município", "municipio", 20, "auto"), ("UF", "uf", 5, "auto"),
    ("Autuado", "autuado", 30, "auto"), ("Sanções", "sancoes", 26, "auto"), ("Multa (R$)", "multa", 15, "auto"),
    ("Embargo", "embargo", 9, "auto"), ("Termos de embargo", "termos_emb", 16, "auto"),
    ("Apreensão", "apreensao", 10, "auto"), ("Termos de apreensão", "termos_apr", 16, "auto"),
    ("Descrição do auto", "desc_ai", 50, "auto"),
    ("Indício de incêndio", "fogo_nivel", 34, "fogo"), ("Menções", "fogo_mencoes", 9, "fogo"),
    ("Processos com a mesma frase", "fogo_repeticao", 12, "fogo"),
    ("Trecho", "fogo_trecho", 60, "fogo"), ("Documento do trecho", "fogo_documento", 24, "fogo"),
    ("SEI do trecho", "fogo_sei", 12, "fogo"),
    ("Julg. 1ª inst.", "julg_1a", 22, "julg"), ("Data 1ª inst.", "data_1a", 12, "julg"),
    ("Julg. 2ª inst.", "julg_2a", 22, "julg"), ("Data 2ª inst.", "data_2a", 12, "julg"),
    ("Prescrito (GAIJUL)", "prescrito", 10, "julg"),
    ("Tipo do processo no SEI", "tipo_processo", 32, "sei"), ("Documentos", "qtd_documentos", 11, "sei"),
    ("Tipo do último documento", "ult_tipo", 28, "sei"), ("Unidade do último documento", "ult_unidade", 20, "sei"),
    ("Data do último documento", "ult_data", 13, "sei"), ("Último andamento", "ult_andamento", 13, "sei"),
    ("Dias sem andamento", "dias_parado", 11, "sei"), ("Unidade do último andamento", "ult_and_unidade", 20, "sei"),
    ("É auto? (modelo)", "m01", 12, "modelo"), *[(t, f"m{n}", 24, "modelo") for n, t in MODELO],
]
CORES = {"id": "1F3A2E", "auto": "2E5E4E", "fogo": "A2491C", "julg": "3E4A61", "sei": "5A5A5A", "modelo": "5B4A7A"}


def _do_processo(proc: dict, sem_modelo: dict, modelo: dict) -> dict:
    l = {"processo": proc["processo"], "processo_numeros": proc["processo_numeros"],
         "tipo_processo": proc.get("tipo_processo", ""), "qtd_documentos": _valor(proc.get("qtd_documentos", "")),
         "ult_tipo": sem_modelo.get("p05_tipo_ultimo_documento", ""),
         "ult_unidade": sem_modelo.get("p06_unidade_ultimo_documento", ""),
         "ult_data": _data(sem_modelo.get("p07_data_ultimo_documento", "")),
         "ult_andamento": _data(proc.get("data_ultimo_andamento", "")),
         "dias_parado": _valor(proc.get("dias_sem_andamento", "")),
         "ult_and_unidade": proc.get("unidade_ultimo_andamento", ""),
         "m01": modelo.get("p01_valor", "")}
    l.update({f"m{n}": modelo.get(f"p{n}_valor", "") for n, _ in MODELO})
    return l


def linha_auto(auto: dict, proc: dict, sem_modelo: dict, modelo: dict, fogo_texto: dict | None) -> dict:
    c = classificar(auto, fogo_texto)
    l = _do_processo(proc, sem_modelo, modelo)
    l.update({
        "auto": f"{auto['numero_ai']}-{auto['serie']}" if auto.get("serie") else auto.get("numero_ai", ""),
        "lavratura": _data(auto.get("data_lavratura", "")), "ano": _valor(auto.get("ano", "")),
        "artigos": ", ".join(c["artigos"]), "especifico": "sim" if c["especifico"] else "não",
        "artigo_desc": auto.get("artigo_1_desc", ""), "fonte": "GAIJUL",
        "uc": auto.get("nome_uc", ""), "municipio": auto.get("municipio_exibicao", ""), "uf": auto.get("uf_exibicao", ""),
        "autuado": auto.get("autuado", ""), "sancoes": auto.get("tipo", ""), "multa": _valor(auto.get("valor_multa_vigente") or auto.get("valor_multa", "")),
        "embargo": _sim(auto.get("embargo", "")), "termos_emb": auto.get("termos_emb", ""),
        "apreensao": _sim(auto.get("apreensao", "")), "termos_apr": auto.get("termos_apr", ""),
        "desc_ai": auto.get("desc_ai", ""),
        "julg_1a": auto.get("julgamento_1a", ""), "data_1a": _data(auto.get("data_julg_1a", "")),
        "julg_2a": auto.get("julgamento_2a", ""), "data_2a": _data(auto.get("data_julg_2a", "")),
        "prescrito": _sim(auto.get("prescrito", "")),
        "_geral": c["geral"], "_especifico": c["especifico"], "_lista": c["artigos"], "_gaijul": True})
    _por_fogo(l, c["fogo"])
    return l


def linha_sem_gaijul(proc: dict, sem_modelo: dict, modelo: dict, enq: dict | None, fogo_texto: dict | None) -> dict:
    """Processo sem linha no GAIJUL: o artigo, quando há, vem do texto e precisa de conferência."""
    l = _do_processo(proc, sem_modelo, modelo)
    arts = enq["artigos"] if enq else []
    l.update({"auto": sem_modelo.get("p02_numero_ai", ""), "ano": _valor(proc.get("ano", "")),
              "artigos": ", ".join(arts), "especifico": "sim" if any(a in ESPECIFICO for a in arts) else "não",
              "fonte": f"texto: {enq['origem']} (SEI {enq['sei']})" if enq else "sem enquadramento localizado",
              "_geral": any(na_flora(a) for a in arts), "_especifico": any(a in ESPECIFICO for a in arts),
              "_lista": arts, "_gaijul": False})
    fogo = {**SEM_FOGO, "nivel": _nivel_texto(fogo_texto), **fogo_texto} if fogo_texto else dict(SEM_FOGO)
    if any(a in ARTIGOS_FOGO for a in arts):
        fogo = {**fogo, "nivel": NIVEIS[0]}
    _por_fogo(l, fogo)
    return l


def _por_fogo(l: dict, fogo: dict) -> None:
    l.update({"fogo_nivel": fogo["nivel"], "fogo_mencoes": fogo["mencoes"], "fogo_repeticao": fogo["repeticao"],
              "fogo_trecho": fogo["trecho"], "fogo_documento": fogo["documento"], "fogo_sei": fogo["sei"]})


def parece_auto(proc: dict, modelo: dict) -> bool:
    """Processo sem GAIJUL que vale conferir: o modelo diz que é auto ou há auto na árvore."""
    if (modelo.get("p01_valor") or "").strip().lower().startswith("sim"):
        return True
    tem_auto = any(AUTO.search(_titulo(d)) for d in proc["documentos"])
    return tem_auto and bool(TIPO_AUTO.search(proc.get("tipo_processo", "")))


# ---------- resumo
def _conta(linhas: list[dict]) -> tuple[int, int]:
    return len(linhas), len({l["processo_numeros"] for l in linhas})


def resumo(autos: list[dict], conferir: list[dict], total_processos: int) -> dict:
    """Totais das abas. `autos` são as linhas do GAIJUL; `conferir`, as de processos sem ele."""
    geral = [l for l in autos if l["_geral"]]
    esp = [l for l in autos if l["_especifico"]]
    fogo = [l for l in autos if l["fogo_nivel"]]
    por_artigo: dict[str, list[dict]] = defaultdict(list)
    for l in geral:
        for a in l["_lista"]:
            if na_flora(a):
                por_artigo[a].append(l)

    def por(chave, vazio):
        grupos: dict = defaultdict(list)
        for l in autos:
            if l["_geral"] or l["fogo_nivel"]:
                grupos[l[chave] if l[chave] != "" else vazio].append(l)
        return [[k, sum(1 for l in ls if l["_geral"]), sum(1 for l in ls if l["_especifico"]),
                 sum(1 for l in ls if l["fogo_nivel"] in NIVEIS[:3]), sum(1 for l in ls if l["fogo_nivel"])]
                for k, ls in sorted(grupos.items(), key=lambda kv: str(kv[0]))]

    niveis, acumulado = [], []
    for i, n in enumerate(NIVEIS):
        acumulado += [l for l in fogo if l["fogo_nivel"] == n]
        niveis.append([n, *_conta([l for l in fogo if l["fogo_nivel"] == n]), *_conta(acumulado),
                       sum(1 for l in acumulado if l["_geral"])])
    return {
        "totais": [["Processos na caixa", "", total_processos],
                   ["Processos com auto no GAIJUL", len(autos), len({l["processo_numeros"] for l in autos})],
                   ["Recorte geral: flora, arts. 43 a 60", *_conta(geral)],
                   ["Recorte específico: arts. " + ", ".join(ESPECIFICO), *_conta(esp)],
                   ["Fora do GAIJUL, com artigo de flora lido no texto (a conferir)", "",
                    sum(1 for l in conferir if l["_geral"])],
                   ["Fora do GAIJUL, com indício de incêndio em frase própria (a conferir)", "",
                    sum(1 for l in conferir if l["fogo_nivel"] in NIVEIS[:3])]],
        "niveis": niveis,
        "por_artigo": [[a, "sim" if a in ESPECIFICO else "não", *_conta(ls)]
                       for a, ls in sorted(por_artigo.items(), key=lambda kv: (_numero(kv[0]), kv[0]))],
        "por_ano": por("ano", "(sem ano)"),
        "por_uc": sorted(por("uc", "(sem UC)"), key=lambda r: -r[1]),
    }


NOTAS = [
    "Fonte do enquadramento: GAIJUL (banco de autos de infração), cruzado com a lista da caixa pelo número do processo.",
    "Um auto entra num recorte quando qualquer um dos seus artigos (1, 2 ou os vigentes depois do julgamento) está nele. "
    "Por isso, na tabela por artigo, o auto com dois artigos de flora conta nos dois.",
    "Recorte geral: arts. 43 a 60 do Decreto 6.514/2008 (Subseção II, infrações contra a flora).",
    "Recorte específico: arts. " + ", ".join(ESPECIFICO) + ". Os arts. 58-A e 58-B não existem no GAIJUL; "
    "só aparecem aqui se forem lidos no texto de um processo.",
    "Indício de incêndio, do mais forte ao mais fraco: (1) artigo de fogo, " + ", ".join(ARTIGOS_FOGO) + "; "
    "(2) fogo, incêndio ou queimada na descrição do auto no GAIJUL; (3) as mesmas palavras no texto do auto, do "
    "relatório de fiscalização ou dos termos de embargo e apreensão, em frase que só aquele processo tem; (4) idem, em "
    "frase que se repete noutros processos. 'Arma de fogo' e 'fogos de artifício' não contam, nem o fogo usado pela "
    "fiscalização para destruir bens apreendidos (barracos, máquinas, motores).",
    f"A frase com fogo que se repete igual em {PADRAO} processos ou mais é descartada: é texto padrão dos relatórios "
    "(a descrição da dinâmica do desmatamento na região, por exemplo), e não um fato daquele auto. O nível 4 é a zona "
    "cinzenta: pode ser texto padrão menos usado ou o mesmo relatório servindo a vários autos de uma operação.",
    "Os níveis 3 e 4 são do processo: todos os autos do mesmo processo os recebem. São indício, não confirmação: a "
    "coluna 'Trecho' mostra a passagem, e 'Processos com a mesma frase' diz em quantos processos ela aparece.",
    "A maioria dos autos de infração são PDFs só com imagem, sem texto extraído (sem OCR). Nos níveis 3 e 4, quem "
    "responde é o relatório de fiscalização. Processo cujo relatório também é imagem não tem como aparecer.",
    "Aba 'A conferir': processos que parecem de auto de infração mas não têm linha no GAIJUL. O artigo é lido por regra "
    "no texto (artigos citados junto do Decreto 6.514) e pode estar errado; por isso eles ficam fora dos totais.",
    "Colunas '(modelo)': respostas do formulário de 21 perguntas, lidas por modelo de linguagem nos processos de 2022 "
    "em diante. Vazio quer dizer que o processo ainda não foi lido.",
    "Julgamento, embargo, apreensão e prescrição vêm do GAIJUL. Último documento e andamentos vêm do SEI.",
    "Só a caixa desta planilha foi coletada. Outras caixas (por exemplo ERI/GR2) não entram.",
]


# ---------- Excel
def gravar(arquivo: Path, origem: str, autos: list[dict], conferir: list[dict], r: dict, fontes: list[str]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    negrito, branco = Font(bold=True), Font(bold=True, color="FFFFFF")

    def cabecalho(ws, linha, titulos, cor="2E5E4E"):
        for i, t in enumerate(titulos, 1):
            c = ws.cell(row=linha, column=i, value=t)
            c.font, c.fill = branco, PatternFill("solid", fgColor=cor)
            c.alignment = Alignment(wrap_text=True, vertical="center")

    ws = wb.active
    ws.title = "Resumo"
    ws["A1"], ws["A1"].font = f"Autuações de flora · caixa {origem}", Font(bold=True, size=14)
    ws["A2"] = f"Decreto 6.514/2008, arts. 43 a 60 · gerado em {datetime.now():%d/%m/%Y %H:%M} · fontes: {'; '.join(fontes)}"
    n = 4

    def bloco(titulo, titulos, linhas, cor="2E5E4E"):
        nonlocal n
        ws.cell(row=n, column=1, value=titulo).font = Font(bold=True, size=12)
        cabecalho(ws, n + 1, titulos, cor)
        for i, l in enumerate(linhas, n + 2):
            for j, v in enumerate(l, 1):
                ws.cell(row=i, column=j, value=v)
        n += len(linhas) + 4

    bloco("Totais", ["", "Autos", "Processos"], r["totais"])
    bloco("Indício de incêndio (autos do GAIJUL)",
          ["Nível", "Autos", "Processos", "Autos, até este nível", "Processos, até este nível", "Destes, no recorte geral"],
          r["niveis"], CORES["fogo"])
    bloco("Recorte geral por artigo", ["Artigo", "No recorte específico", "Autos", "Processos"], r["por_artigo"])
    titulos = ["", "Recorte geral", "Recorte específico", "Incêndio, níveis 1 a 3", "Incêndio, qualquer nível"]
    bloco("Autos por ano de lavratura", ["Ano", *titulos[1:]], r["por_ano"])
    bloco("Autos por unidade de conservação", ["Unidade de conservação", *titulos[1:]], r["por_uc"])
    ws.column_dimensions["A"].width = 62
    for letra in "BCDEF":
        ws.column_dimensions[letra].width = 20

    def aba(nome, linhas):
        ws = wb.create_sheet(nome)
        for i, (titulo, _, largura, grupo) in enumerate(COLUNAS, 1):
            c = ws.cell(row=1, column=i, value=titulo)
            c.font, c.fill = branco, PatternFill("solid", fgColor=CORES[grupo])
            c.alignment = Alignment(wrap_text=True, vertical="center")
            ws.column_dimensions[get_column_letter(i)].width = largura
        for i, l in enumerate(linhas, 2):
            for j, (_, chave, _, _) in enumerate(COLUNAS, 1):
                v = l.get(chave, "")
                c = ws.cell(row=i, column=j, value=v)
                if isinstance(v, date):
                    c.number_format = "DD/MM/YYYY"
                elif chave == "multa" and isinstance(v, float):
                    c.number_format = "#,##0.00"
        ws.row_dimensions[1].height = 32
        ws.freeze_panes = "C2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUNAS))}{max(len(linhas) + 1, 2)}"

    ordem = lambda l: (str(l.get("lavratura", "")), l["processo"])
    aba("Recorte geral", sorted((l for l in autos if l["_geral"]), key=ordem))
    aba("Recorte específico", sorted((l for l in autos if l["_especifico"]), key=ordem))
    aba("Incêndios", sorted((l for l in autos + conferir if l["fogo_nivel"]), key=lambda l: (l["fogo_nivel"], *ordem(l))))
    aba("A conferir", sorted(conferir, key=lambda l: (not l["_geral"], l["processo"])))
    ws = wb.create_sheet("Notas")
    ws.column_dimensions["A"].width = 140
    ws["A1"], ws["A1"].font = "Como ler esta planilha", negrito
    for i, texto in enumerate(NOTAS, 2):
        ws.cell(row=i, column=1, value=texto).alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(arquivo)


# ---------- rodada
def _ler_csv(arquivo: Path, delimitador: str = ";") -> dict[str, dict]:
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        return {l["processo_numeros"]: l for l in csv.DictReader(f, delimiter=delimitador)}


def ler_gaijul(arquivo: Path) -> dict[str, list[dict]]:
    """Autos do GAIJUL por processo (só dígitos), com todas as colunas."""
    por: dict[str, list[dict]] = defaultdict(list)
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        for l in csv.DictReader(f):
            chave = _digitos(l.get("processo", ""))
            if chave:
                por[chave].append({c: (v or "").strip() for c, v in l.items() if c})
    return por


def _modelo_mais_recente(da_caixa: Path) -> Path | None:
    """Rodada da caixa inteira antes dos pilotos e, entre iguais, o arquivo mais novo."""
    for prefixo in ("caixa-*", "piloto-*"):
        arquivos = sorted(da_caixa.glob(f"modelo/{prefixo}/modelo-respostas-*.csv"))
        if arquivos:
            return arquivos[-1]
    return None


def rodar(origem: str, pasta: str | None = None, gaijul: str | None = None) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    documentos = config.OMNIUS_DADOS / "documentos"
    diario = Diario("agamemnon", LOGS, tarefa=f"Autuações de flora da caixa {origem} (sem modelo e sem ir ao SEI)",
                    unidade="processos", etapas=ETAPAS, destino=str(da_caixa))

    def ler(doc: dict) -> str:
        caminho = relocar(doc.get("texto") or "", documentos) if doc.get("texto") else ""
        try:
            return Path(caminho).read_text(encoding="utf-8", errors="replace") if caminho else ""
        except OSError:
            return ""

    try:
        arq_g = Path(gaijul) if gaijul else _mais_recente(config.DADOS / "gaijul", "*.csv", "o CSV do GAIJUL")
        arq_t = _mais_recente(da_caixa, "tabela-processos-*.csv", "a tabela de processos (rode antes agamemnon.tabela)")
        arq_r = _mais_recente(da_caixa, "respostas-*.csv", "as respostas sem modelo (rode antes agamemnon.respostas)")
        arq_m = _modelo_mais_recente(da_caixa)
        diario.inicio(f"lendo o GAIJUL {arq_g.name}", etapa=0)
        gaijul_por = ler_gaijul(arq_g)
        sem_modelo = _ler_csv(arq_r)
        modelo = _ler_csv(arq_m) if arq_m else {}
        diario.diga(f"respostas sem modelo: {_milhar(len(sem_modelo))} processos; do modelo: {_milhar(len(modelo))}", etapa=0)

        with arq_t.open(encoding="utf-8-sig", newline="") as f:
            total = sum(1 for _ in csv.DictReader(f, delimiter=";"))
        processos, mencoes = [], []
        for i, proc in enumerate(ler_tabela(arq_t), 1):
            proc.pop("andamentos", None)
            processos.append(proc)
            mencoes.append(mencoes_do_processo(proc["documentos"], ler))
            diario.andamento(f"procurando fogo no texto de {proc['processo']}", etapa=1, feitos=i, total=total,
                             sem_linha=bool(i % 200 and i != total))
        em = repeticoes(mencoes)
        diario.diga(f"menções a fogo em {_milhar(sum(1 for m in mencoes if m))} processos; "
                    f"{_milhar(sum(1 for n in em.values() if n >= PADRAO))} frases repetidas em {PADRAO} processos "
                    "ou mais saem como texto padrão", etapa=1)

        autos, conferir, com_gaijul, sem_gaijul = [], [], 0, 0
        for i, (proc, suas) in enumerate(zip(processos, mencoes), 1):
            numero = proc["processo_numeros"]
            sm, mo = sem_modelo.get(numero, {}), modelo.get(numero, {})
            fogo = fogo_no_processo(suas, em)
            seus = gaijul_por.get(numero, [])
            if seus:
                com_gaijul += 1
                autos += [linha_auto(a, proc, sm, mo, fogo) for a in seus]
                conferir += [l for l in autos[-len(seus):] if not l["_lista"]]
            else:
                sem_gaijul += 1
                if parece_auto(proc, mo):
                    conferir.append(linha_sem_gaijul(proc, sm, mo, enquadramento_no_texto(proc["documentos"], ler), fogo))
            diario.andamento(f"classificando {proc['processo']}", etapa=1, feitos=i, total=total,
                             sem_linha=bool(i % 200 and i != total))

        r = resumo(autos, [l for l in conferir if not l["_gaijul"]], total)
        esperado = sum(len(gaijul_por.get(n, [])) for n in sem_modelo)
        if com_gaijul + sem_gaijul != total or len(autos) != esperado:
            diario.fim(f"PAROU: {_milhar(com_gaijul + sem_gaijul)} processos lidos para {_milhar(total)} da tabela e "
                       f"{_milhar(len(autos))} autos para {_milhar(esperado)} do GAIJUL; nada foi gravado", ok=False, etapa=2)
            return 1
        arq = da_caixa / f"flora-autuacoes-{datetime.now():%Y-%m-%d-%H%M}.xlsx"
        gravar(arq, origem, autos, conferir, r, [arq_g.name, arq_t.name, arq_r.name, *([arq_m.name] if arq_m else [])])
    except BaseException as e:
        diario.fim(f"interrompido: {type(e).__name__}", ok=False)
        raise
    for rotulo, n_autos, n_proc in r["totais"]:
        diario.diga(f"{rotulo}: {_milhar(n_autos) + ' autos em ' if n_autos != '' else ''}{_milhar(n_proc)} processos",
                    etapa=2, nivel="ok")
    for nivel, a, p, a_ac, p_ac, no_geral in r["niveis"]:
        diario.diga(f"incêndio {nivel}: {_milhar(a)} autos em {_milhar(p)} processos (até aqui: {_milhar(a_ac)} em "
                    f"{_milhar(p_ac)}; {_milhar(no_geral)} no recorte geral)", etapa=2)
    diario.fim(f"CONCLUÍDO: {_milhar(len(autos))} autos lidos; planilha em {arq}", etapa=2, feitos=total, total=total)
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
