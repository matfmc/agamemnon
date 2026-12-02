"""Análise de prescrição dos autos de infração, sem ir ao SEI e sem modelo.

    uv run python -m agamemnon.prescricao "EI CT Itaituba"
    uv run python -m agamemnon.prescricao "EI CT Itaituba" --pasta D:\\outro\\lugar

Lê a `tabela-processos-*.csv` mais recente da caixa (árvore e andamentos), as respostas do modelo
(`modelo/caixa-*`) e o GAIJUL, e grava, ao lado da tabela:

- `prescricao-<data>.csv`: uma linha por processo, com o prazo, as duas prescrições e o que falta;
- `prescricao-documentos-<data>.csv`: a linha do tempo, um documento por linha, com o item do
  quadro de interrupção, a data usada e se interrompe cada prescrição.

**Regras** (quadros da CIAM/CGPRO e relatórios de análise de prescrição já feitos na caixa):

- Cada documento da árvore cai num item do *Quadro Sintético - Prescrição Processo AI ICMBio*, pelo
  título (`CLASSES`), com o efeito sobre a prescrição intercorrente e sobre a propriamente dita
  (quinquenal): `S` interrompe, `N` não interrompe, `?` depende do conteúdo (despacho, ofício e
  informação genéricos, parecer jurídico, AR) ou não está no quadro.
- A data é a da assinatura (andamento "Assinado documento"), senão a de entrada na árvore. A do
  auto é a de lavratura: a da resposta do modelo (pergunta 20), senão a do GAIJUL, senão a da árvore.
- **Intercorrente:** mais de 3 anos entre dois atos que a interrompem, da lavratura até a certidão
  de trânsito em julgado (ou até a data da coleta). Prescreve no ato + 3 anos.
- **Propriamente dita:** mais que o prazo do artigo entre dois atos que a interrompem, a partir da
  lavratura. O prazo vem do *Quadro de Prazos Prescricionais acima de 5 anos* (`PRAZOS`); o artigo
  sai do texto do auto e, na falta, do GAIJUL. Artigo condicional (APP, área, floresta) dá uma faixa.
- **Covid:** a MP 928/2020 suspendeu os prazos de 23/03/2020 a 20/07/2020; o intervalo que passa por
  esse período ganha os dias suspensos (`SUSPENSOES`).
- **Dois cenários:** no *mínimo* os documentos `?` interrompem e o prazo é o maior da faixa; no
  *máximo* eles não interrompem e o prazo é o menor. Se os dois dão prescrito, é prescrito; se
  nenhum dá, não é; se divergem, fica "depende de leitura", com os documentos que decidem. O GAIJUL
  não serve de referência para julgamento nem prescrição: só entra para o artigo e a lavratura, e
  só quando o SEI não diz.
"""
from __future__ import annotations

import csv
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config
from .caixa import _milhar, _pasta
from .config import LOGS
from .diario import Diario
from .flora import artigo, artigos_no_texto, ler_gaijul
from .pacotes import _ler
from .respostas import ASSINADO, instancia, ler_tabela
from .tabela import _mais_recente
from .visualizador import achar_modelos, ler_modelos

ETAPAS = ["Ler tabela, modelo e GAIJUL", "Linha do tempo e cálculo", "Gravar"]
TRES_ANOS = 3
SUSPENSOES = [(date(2020, 3, 23), date(2020, 7, 20), "MP 928/2020 (covid)")]
_I = re.IGNORECASE


@dataclass(frozen=True)
class Classe:
    item: str      # número do item no quadro de interrupção ("" se não está no quadro)
    rotulo: str
    inter: str     # S, N ou ?
    quinq: str     # S, N ou ?


def _c(item, rotulo, inter, quinq, padrao):
    return Classe(item, rotulo, inter, quinq), re.compile(padrao, _I)


# Na ordem: o primeiro que casar vale. Títulos reais da caixa EI CT Itaituba.
CLASSES = [
    _c("1", "Lavratura do Auto de Infração", "S", "S", r"^\s*auto de infra"),
    _c("", "Análise ou declaração de prescrição", "N", "N",
       r"an[áa]lise de prescri|reconhecimento de prescri|declara[çc][ãa]o de prescri"),
    _c("", "Certidão de trânsito em julgado", "N", "N", r"tr[âa]nsito em julgado"),
    _c("2", "Relatório de Fiscalização", "S", "S", r"^\s*relat[óo]rio de fiscaliza"),
    _c("31", "Parecer Técnico/Relatório Circunstanciado", "S", "S",
       r"^\s*(relat[óo]rio circunstanciado|parecer t[ée]cnico)"),
    _c("3", "Abertura do processo (memorando)", "S", "N", r"^\s*memorando.{0,20}abertura|abertura de processo"),
    _c("5", "Juntada de defesa administrativa", "N", "N", r"^\s*(defesa|impugna)"),
    _c("7", "Comunicação ao MPF", "N", "N", r"\bMPF\b|minist[ée]rio p[úu]blico"),
    _c("6", "Ofício de Consulta Reincidência", "S", "N", r"reincid[êe]ncia.{0,40}(consulta|of[íi]cio)|"
                                                          r"(consulta|of[íi]cio).{0,40}reincid"),
    _c("8", "Parecer Instrutório", "S", "S", r"^\s*parecer instrut"),
    _c("20", "Solicitação de Contradita", "S", "S", r"^\s*solicita[çc][ãa]o de contradita"),
    _c("10", "Contradita", "S", "N", r"^\s*contradita"),
    _c("25", "Certidão Negativa de Agravamento", "S", "N", r"^\s*certid[ãa]o negativa"),
    _c("24", "Certidão Positiva de Agravamento", "S", "S", r"^\s*certid[ãa]o (positiva |de )?(agravamento|reincid)"),
    _c("4", "Ciência do autuado (certidão de ciência)", "S", "S", r"^\s*certid[ãa]o de ci[êe]ncia"),
    _c("11", "Certidão", "S", "N", r"^\s*certid[ãa]o"),
    _c("23", "Despacho Saneador", "S", "S", r"^\s*despacho saneador"),
    _c("26", "Ofício/Decisão - Pedido de Provas", "S", "S", r"produ[çc][ãa]o de provas|pedido de provas|\bDD-?PP\b"),
    _c("15", "Despacho Numeração Páginas", "S", "N", r"numera[çc][ãa]o"),
    _c("18", "Termo de Encerramento do processo físico", "N", "N", r"^\s*termo de encerramento"),
    _c("30", "Juntada de Alegações Finais", "N", "N", r"^\s*alega[çc][õo]es finais"),
    _c("27", "Edital de Alegações Finais", "S", "S", r"^\s*(edital|publica[çc][ãa]o).{0,60}alega[çc]"),
    _c("28", "Expedição de Ofício de Alegações Finais", "S", "N", r"^\s*of[íi]cio.{0,60}alega[çc]"),
    _c("29", "Recebimento do Ofício de Alegações Finais (AR)", "N", "?",
       r"^\s*(aviso de recebimento|anexo\W*ar\b).{0,60}alega[çc]"),
    _c("34", "Decisão de admissibilidade do Recurso", "S", "N", r"admissibilidade"),
    _c("33", "Parecer Interlocutório Recursal", "S", "N", r"^\s*parecer.{0,30}(recurs|interlocut)"),
    _c("36", "Julgamento/Decisão 2ª Instância", "S", "N", r"^\s*decis[ãa]o (de recurso|da presid)"),
    _c("32", "Julgamento 1ª Instância", "S", "S", r"^\s*(decis[ãa]o de julgamento|julgamento)\b"),
    _c("", "Proposta ou minuta de decisão", "S", "?", r"^\s*(proposta|minuta) de decis"),
    _c("", "Recurso (peça do autuado)", "N", "N", r"^\s*recurso"),
    _c("4", "Edital de notificação/intimação", "S", "?", r"^\s*edital|^\s*publica[çc][ãa]o"),
    _c("14", "Inserção de AR (recebimento)", "S", "?", r"^\s*(aviso de recebimento|anexo\W*ar\b)"),
    _c("13", "Notificação (inclusive devolução e rastreio)", "N", "N",
       r"^\s*(notifica|intima|correspond[êe]ncia|envelope|informa[çc][ãa]o\W*rastreamento|rastreamento)"),
    _c("21", "Consulta ou Parecer Jurídico (PFE)", "S", "?",
       r"^\s*(parecer|cota|nota|despacho n\.|consulta jur|formul[áa]rio de consultas)"),
    _c("", "Despacho (conteúdo decide)", "?", "?", r"^\s*despacho"),
    _c("", "Ofício (conteúdo decide)", "?", "?", r"^\s*of[íi]cio"),
    _c("", "Informação (conteúdo decide)", "?", "?", r"^\s*informa[çc][ãa]o(?!\W*(consulta|rastreamento))"),
    _c("16", "Sem efeito: anexo, e-mail, termo, mapa, protocolo, consulta", "N", "N",
       r"^\s*(e-?mail|recibo|protocolo|procura[çc]|mapa|evid[êe]ncia|kml|shp|anexo|consulta|informa[çc][ãa]o|guia|"
       r"termo|ordem de fiscaliza|documenta[çc]|solicita[çc][ãa]o de vistas|requerimento|resposta|registro|"
       r"comprovante|relat[óo]rio fotogr|fotos?|planilha|boletim|declara[çc][ãa]o|modelo|checklist|check list|"
       r"auto de (constata|apreens|deposit))"),
]
OUTRO = Classe("", "Fora do quadro (título não reconhecido)", "?", "?")
# processo físico que foi digitalizado: os atos anteriores estão dentro do PDF
DIGITALIZADO = re.compile(r"digitaliza|sgdoc|processo f[íi]sico|\bvolume\b|\bvol\.?\s*\d|^processo\s*(n[º°]?\s*)?\d", _I)
LAVRATURA = CLASSES[0][0]
TRANSITO = CLASSES[2][0]

# Quadro de Prazos Prescricionais acima de 5 anos: artigo -> (menor, maior) em anos. Faixa quando
# o prazo depende de condição que o artigo sozinho não diz (APP, floresta, área, dano).
PRAZOS = {"26": (8, 8), "34": (8, 8), "35": (8, 8), "36": (12, 12), "39": (5, 8), "43": (5, 8), "44": (5, 8),
          "49": (5, 8), "53": (5, 20), "59": (8, 8), "61": (5, 8), "62": (5, 12), "64": (8, 12), "67": (5, 8),
          "72": (8, 8), "73": (8, 8), "77": (8, 8), "80": (8, 8), "82": (12, 12), "91": (12, 12)}
PRAZO_PADRAO = 5


def classificar(titulo: str) -> Classe:
    t = re.sub(r"\s+", " ", titulo or "")
    for classe, padrao in CLASSES:
        if padrao.search(t):
            if classe.item == "32" and instancia(t) == "2":
                return Classe("36", "Julgamento/Decisão 2ª Instância", "S", "N")
            if classe.item == "31" and instancia(t) == "2":
                return Classe("35", "Parecer Técnico/RC 2ª Instância", "S", "S")
            return classe
    return OUTRO


def _data(valor: str) -> date | None:
    v = (valor or "").strip()
    for fmt, n in (("%Y-%m-%d", 10), ("%d/%m/%Y", 10)):
        try:
            return datetime.strptime(v[:n], fmt).date()
        except ValueError:
            pass
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", v) or re.search(r"(\d{4})-(\d{2})-(\d{2})", v)
    if m:
        a, b, c = m.groups()
        try:
            return date(int(c), int(b), int(a)) if len(a) == 2 else date(int(a), int(b), int(c))
        except ValueError:
            return None
    return None


def somar_anos(d: date, anos: int) -> date:
    try:
        return d.replace(year=d.year + anos)
    except ValueError:      # 29/02
        return d.replace(year=d.year + anos, day=28)


def limite(inicio: date, anos: int, suspensoes: bool = True) -> date:
    """O dia em que prescreve: o seguinte ao ato + `anos` (como na maioria dos relatórios de análise
    de prescrição da caixa), mais os dias suspensos (MP 928/2020) que caírem nesse intervalo."""
    fim = somar_anos(inicio, anos) + timedelta(days=1)
    for a, b, _ in (SUSPENSOES if suspensoes else []):
        sobra = (min(fim, b) - max(inicio, a)).days + 1
        if sobra > 0:
            fim += timedelta(days=sobra)
    return fim


@dataclass
class Ato:
    data: date
    sei: str
    titulo: str
    classe: Classe


def primeiro_lapso(atos: list[Ato], fim: date, anos: int, interrompe) -> dict | None:
    """O primeiro intervalo entre atos que interrompem (e do último até `fim`) maior que `anos`."""
    validos = [a for a in atos if interrompe(a)]
    for antes, depois in zip(validos, validos[1:] + [None]):
        ate = depois.data if depois else fim
        prescreve = limite(antes.data, anos)
        if ate >= prescreve:
            return {"inicio": antes, "fim": depois, "ate": ate, "data": prescreve, "anos": anos,
                    "data_sem_suspensao": limite(antes.data, anos, suspensoes=False)}
    return None


def calcular(atos: list[Ato], fim: date, prazo: tuple[int, int]) -> dict:
    """As duas prescrições nos dois cenários. `atos` em ordem de data, o primeiro é a lavratura."""
    def efeito(campo, ambiguo_interrompe):
        return lambda a: getattr(a.classe, campo) == "S" or (getattr(a.classe, campo) == "?" and ambiguo_interrompe)

    r = {}
    for nome, campo, anos_min, anos_max in (("intercorrente", "inter", TRES_ANOS, TRES_ANOS),
                                           ("quinquenal", "quinq", prazo[1], prazo[0])):
        minimo = primeiro_lapso(atos, fim, anos_min, efeito(campo, True))     # o mais difícil de prescrever
        maximo = primeiro_lapso(atos, fim, anos_max, efeito(campo, False))    # o mais fácil
        if minimo:
            situacao, lapso = "prescrito", minimo
        elif maximo:
            situacao, lapso = "depende de leitura", maximo
        else:
            situacao, lapso = "não prescrito", None
        decisivos = []
        if situacao == "depende de leitura":
            ini, ate = maximo["inicio"].data, maximo["ate"]
            decisivos = [a for a in atos if ini < a.data < ate and getattr(a.classe, campo) == "?"]
        r[nome] = {"situacao": situacao, "lapso": lapso, "decisivos": decisivos}
    return r


# ---------------------------------------------------------------- por processo
def _assinaturas(andamentos: list[dict]) -> dict[str, str]:
    assinado: dict[str, str] = {}
    for a in andamentos:
        m = ASSINADO.match(a.get("descricao") or "")
        if m and a.get("data_hora") and a["data_hora"] > assinado.get(m[1], ""):
            assinado[m[1]] = a["data_hora"]
    return assinado


def _sem_sei(titulo: str) -> str:
    return re.sub(r"\s*\(?\d{6,}\)?\s*$", "", titulo or "").strip()


def artigos_e_prazo(proc: dict, autos: list[dict], documentos: Path | None) -> tuple[list[str], str, tuple[int, int]]:
    """Os artigos do auto (texto do auto no SEI; senão o GAIJUL), a fonte e a faixa de prazo."""
    achados = []
    for d in proc["documentos"]:
        if d.get("tipo") == "DOCUMENTO" and classificar(d.get("titulo", "")) == LAVRATURA:
            achados += list(artigos_no_texto(_ler(d.get("texto") or "", documentos)))
    fonte = "texto do auto"
    if not achados:
        for a in autos:
            for campo in ("artigo_1", "artigo_2", "enq_vigente_1", "enq_vigente_2"):
                if (art := artigo(a.get(campo, ""))):
                    achados.append(art)
        fonte = "GAIJUL" if achados else ""
    arts = sorted(dict.fromkeys(a.split("-")[0] for a in achados), key=lambda a: int(a))
    # art. 49, parágrafo único: 8 anos só na Mata Atlântica; com o bioma da UC no GAIJUL, decide
    biomas = " ".join(a.get("bioma_uc", "") for a in autos).lower()
    prazos = dict(PRAZOS)
    if biomas.strip():
        prazos["49"] = (8, 8) if "mata atl" in biomas else (PRAZO_PADRAO, PRAZO_PADRAO)
    faixas = [prazos.get(a, (PRAZO_PADRAO, PRAZO_PADRAO)) for a in arts] or [(PRAZO_PADRAO, PRAZO_PADRAO)]
    return arts, fonte, (max(f[0] for f in faixas), max(f[1] for f in faixas))


def lavratura(proc: dict, modelo: dict, autos: list[dict], atos_auto: list[Ato]) -> tuple[date | None, str]:
    for valor in (modelo.get("p20_valor") or "").split("|"):
        if (d := _data(valor)):
            return d, "modelo (p20)"
    datas = [d for a in autos if (d := _data(a.get("data_lavratura", "")))]
    if datas:
        return min(datas), "GAIJUL"
    if atos_auto:
        return min(a.data for a in atos_auto), "árvore (data do documento)"
    return None, ""


def analisar(proc: dict, modelo: dict, autos: list[dict], documentos: Path | None, ref: date) -> tuple[dict, list[dict]]:
    assinado = _assinaturas(proc["andamentos"])
    atos: list[Ato] = []
    linhas_doc = []
    gabarito = []
    for d in proc["documentos"]:
        if d.get("tipo") != "DOCUMENTO":
            continue
        cancelado = "cancelad" in ((d.get("situacao") or "") + (d.get("inacessivel_por") or "")).lower()
        titulo = d.get("titulo") or ""
        classe = classificar(titulo)
        quando = _data(assinado.get(d.get("sei") or "") or d.get("data") or "")
        fonte_data = "assinatura" if assinado.get(d.get("sei") or "") else "entrada na árvore"
        if classe.rotulo == "Análise ou declaração de prescrição":
            gabarito.append(_sem_sei(titulo))
        linhas_doc.append({"processo": proc["processo"], "processo_numeros": proc["processo_numeros"],
                           "ordem": d.get("ordem"), "sei": d.get("sei"), "titulo": titulo,
                           "data": quando.isoformat() if quando else "", "fonte_data": fonte_data,
                           "item_quadro": classe.item, "classe": classe.rotulo,
                           "interrompe_intercorrente": classe.inter, "interrompe_quinquenal": classe.quinq,
                           "cancelado": "sim" if cancelado else ""})
        if quando and not cancelado:
            atos.append(Ato(quando, d.get("sei") or "", _sem_sei(titulo), classe))

    autos_sei = [a for a in atos if a.classe == LAVRATURA]
    inicio, fonte_lav = lavratura(proc, modelo, autos, autos_sei)
    arts, fonte_art, prazo = artigos_e_prazo(proc, autos, documentos)
    transito = min((a.data for a in atos if a.classe == TRANSITO), default=None)
    fim = min(transito, ref) if transito else ref
    r = {"processo": proc["processo"], "processo_numeros": proc["processo_numeros"], "ano": proc.get("ano", ""),
         "e_auto": modelo.get("p01_valor", ""), "autos_gaijul": len(autos),
         "data_lavratura": inicio.isoformat() if inicio else "", "fonte_lavratura": fonte_lav,
         "artigos": ", ".join(arts), "fonte_artigos": fonte_art,
         "prazo_quinquenal": f"{prazo[0]}" if prazo[0] == prazo[1] else f"{prazo[0]} a {prazo[1]}",
         "transito_em_julgado": transito.isoformat() if transito else "", "data_referencia": fim.isoformat(),
         "prescricao_ja_tratada_no_processo": " | ".join(gabarito)}
    if not inicio:
        r.update({"intercorrente": "sem data de lavratura", "quinquenal": "sem data de lavratura"})
        return r, linhas_doc
    lav = Ato(inicio, autos_sei[0].sei if autos_sei else "", "Lavratura do Auto de Infração", LAVRATURA)
    linha = sorted([lav] + [a for a in atos if a.classe != LAVRATURA and inicio <= a.data <= fim],
                   key=lambda a: a.data)
    calc = calcular(linha, fim, prazo)
    # Processo físico digitalizado: os atos de antes da digitalização estão dentro do PDF, sem data
    # na árvore. Lapso que chega até a digitalização (ou a contém) não é prescrição, é falta de dado.
    digitais = [a for a in atos if DIGITALIZADO.search(a.titulo)]
    r["processo_fisico"] = "sim" if digitais else ""
    for nome in ("intercorrente", "quinquenal"):
        c = calc[nome]
        lap = c["lapso"]
        if lap and c["situacao"] != "não prescrito":
            dentro = [a for a in digitais if lap["inicio"].data <= a.data <= lap["ate"]]
            if dentro:
                c["situacao"], c["decisivos"] = "depende do PDF digitalizado", dentro
        r[nome] = c["situacao"]
        r[f"{nome}_data"] = lap["data"].isoformat() if lap else ""
        r[f"{nome}_data_sem_suspensao"] = lap["data_sem_suspensao"].isoformat() if lap else ""
        r[f"{nome}_desde"] = f"{lap['inicio'].data:%d/%m/%Y} {lap['inicio'].titulo}" if lap else ""
        r[f"{nome}_ate"] = (f"{lap['fim'].data:%d/%m/%Y} {lap['fim'].titulo}" if lap and lap["fim"]
                            else (f"{lap['ate']:%d/%m/%Y} (sem ato até a referência)" if lap else ""))
        r[f"{nome}_decisivos"] = " | ".join(f"{a.data:%d/%m/%Y} {a.titulo}" for a in c["decisivos"])
    # Julgamento de 1ª instância refeito (outro julgamento ou proposta de 1ª instância bem depois):
    # sinal de que o primeiro foi anulado, e ato anulado não interrompe a propriamente dita.
    primeira = sorted(a.data for a in linha if a.classe.item == "32" or
                      (a.classe.rotulo.startswith("Proposta") and instancia(a.titulo) == "1"))
    refeito = len(primeira) > 1 and (primeira[-1] - primeira[0]).days > 180
    r["julgamento_refeito"] = "sim" if refeito else ""
    if refeito and r["quinquenal"] == "não prescrito":
        r["quinquenal"] = "depende de leitura"
        r["quinquenal_decisivos"] = "julgamento de 1ª instância refeito: ver se houve anulação · " + " | ".join(
            f"{a.data:%d/%m/%Y} {a.titulo}" for a in linha if primeira[0] <= a.data <= primeira[-1]
            and (a.classe.item in ("32", "36") or a.classe.rotulo.startswith("Proposta") or a.titulo.lower().startswith("decis")))
    r["cabe_novo_auto"] ="sim" if r["intercorrente"] == "prescrito" and r["quinquenal"] == "não prescrito" else ""
    r["modelo_p10_prescricao"] = modelo.get("p10_valor", "")
    r["modelo_p19_intervalos_3_anos"] = modelo.get("p19_valor", "")
    return r, linhas_doc


COLUNAS = ["processo", "processo_numeros", "ano", "e_auto", "autos_gaijul", "data_lavratura", "fonte_lavratura",
           "artigos", "fonte_artigos", "prazo_quinquenal", "transito_em_julgado", "data_referencia",
           "processo_fisico", "julgamento_refeito",
           "intercorrente", "intercorrente_data", "intercorrente_data_sem_suspensao", "intercorrente_desde",
           "intercorrente_ate", "intercorrente_decisivos",
           "quinquenal", "quinquenal_data", "quinquenal_data_sem_suspensao", "quinquenal_desde", "quinquenal_ate",
           "quinquenal_decisivos",
           "cabe_novo_auto", "prescricao_ja_tratada_no_processo", "modelo_p10_prescricao", "modelo_p19_intervalos_3_anos"]
COLUNAS_DOC = ["processo", "processo_numeros", "ordem", "sei", "titulo", "data", "fonte_data", "item_quadro", "classe",
               "interrompe_intercorrente", "interrompe_quinquenal", "cancelado"]


def gravar(linhas: list[dict], colunas: list[str], arq: Path) -> None:
    with arq.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=colunas, delimiter=";", quoting=csv.QUOTE_ALL, extrasaction="ignore")
        w.writeheader()
        w.writerows(linhas)


def rodar(origem: str, pasta: str | None = None, so_autos: bool = True) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    diario = Diario("agamemnon", LOGS, tarefa=f"Análise de prescrição, caixa {origem} (sem ir ao SEI, sem modelo)",
                    unidade="processos", etapas=ETAPAS, destino=str(da_caixa))
    try:
        arq_t = _mais_recente(da_caixa, "tabela-processos-*.csv", "a tabela de processos")
        diario.inicio(f"lendo {arq_t.name}", etapa=0)
        tabela = list(ler_tabela(arq_t))
        modelo = ler_modelos(achar_modelos(da_caixa))
        arq_g = _mais_recente(config.DADOS / "gaijul", "*.csv", "o CSV do GAIJUL")
        gaijul = ler_gaijul(arq_g)
        documentos = config.OMNIUS_DADOS / "documentos"
        escopo = [p for p in tabela if not so_autos or (modelo.get(p["processo_numeros"], {}).get("p01_valor") == "sim")]
        diario.diga(f"{_milhar(len(escopo))} processos com auto (pergunta 1 do modelo) de {_milhar(len(tabela))}", etapa=0)
        linhas, docs = [], []
        for i, p in enumerate(escopo, 1):
            ref = _data(p.get("historico_coletado_em") or p.get("arvore_coletada_em") or "") or date.today()
            r, ld = analisar(p, modelo.get(p["processo_numeros"], {}), gaijul.get(p["processo_numeros"], []), documentos, ref)
            linhas.append(r)
            docs += ld
            diario.andamento(f"{p['processo']}: intercorrente {r['intercorrente']}, quinquenal {r['quinquenal']}",
                             etapa=1, feitos=i, total=len(escopo), sem_linha=bool(i % 100 and i != len(escopo)))
        agora = f"{datetime.now():%Y-%m-%d-%H%M}"
        arq = da_caixa / f"prescricao-{agora}.csv"
        gravar(linhas, COLUNAS, arq)
        gravar(docs, COLUNAS_DOC, da_caixa / f"prescricao-documentos-{agora}.csv")
        for nome in ("intercorrente", "quinquenal"):
            cont = {}
            for l in linhas:
                cont[l[nome]] = cont.get(l[nome], 0) + 1
            diario.diga(f"{nome}: " + " · ".join(f"{k} {v}" for k, v in sorted(cont.items())), etapa=2)
    except BaseException as e:
        diario.fim(f"interrompido: {type(e).__name__}: {str(e)[:200]}", ok=False)
        raise
    diario.fim(f"CONCLUÍDO: {_milhar(len(linhas))} processos · {arq}", etapa=2, feitos=len(linhas), total=len(linhas))
    return 0


def main(args: list[str]) -> int:
    if not args or "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    pasta = None
    if "--pasta" in args:
        i = args.index("--pasta")
        pasta, args = args[i + 1], args[:i] + args[i + 2:]
    todos = "--todos" in args
    args = [a for a in args if a != "--todos"]
    return rodar(args[0], pasta, so_autos=not todos)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
