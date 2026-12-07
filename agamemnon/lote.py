"""Respostas do formulário pelo modelo, em lote (Message Batches API), sem ir ao SEI.

    uv run python -m agamemnon.lote "EI CT Itaituba" --piloto 20 --desde 2022
    uv run python -m agamemnon.lote "EI CT Itaituba" --todos --desde 2022 --orcamento 90
    uv run python -m agamemnon.lote "EI CT Itaituba" --todos --ate 2021 --so-fiscalizacao --orcamento 15
    uv run python -m agamemnon.lote "EI CT Itaituba" --rodada <nome>        # retoma

Precisa de ANTHROPIC_API_KEY no ambiente; ANTHROPIC_WORKSPACE_ID é opcional (o script
`scripts\\lote-caixa.ps1` os lê do 1Password). Nada é gravado com a chave.

**Quais e em que ordem.** `--desde` deixa só os processos desse ano de protocolo em diante e
`--ate`, só os até esse ano. `--so-fiscalizacao` tira os processos sem nenhum sinal de auto nem de
fiscalização (frequência, diárias, protocolo...). A
ordem é a de prioridade: primeiro os autos de infração (pergunta 1 do cruzamento sem modelo),
do ano mais antigo do escopo para o mais novo; depois os demais. A rodada anda em blocos de
`BLOCO` processos, cada um do pacote à consolidação; antes de cada bloco, confere o gasto e para
se o próximo passar do `--orcamento` (US$). O que ficou de fora sai numa rodada retomada com um
orçamento maior.

Fluxo, para cada processo de um bloco:

1. **Pacote** (`agamemnon.pacotes`): índice, andamentos e texto dos documentos.
2. **Leituras A e B** (Haiku 5.5, às cegas, esforço médio): as 21 perguntas, sem ver o GAIJUL nem
   o cruzamento. A recebe os documentos do mais recente para o mais antigo; B, primeiro as
   decisões, resumos e relatórios. Os dois lotes vão juntos.
3. **Conferência** (sem modelo): o SEI citado existe no processo e a evidência está no pacote
   (aceita pequenas diferenças: quase todas as sequências de palavras precisam aparecer).
4. **Seleção para revisão**, por pergunta: A e B discordam; evidência não confere; confiança
   baixa; as leituras divergem da referência (GAIJUL ou cruzamento sem modelo); ou o cruzamento
   já marcava divergência entre GAIJUL e SEI. Onde a referência é o GAIJUL, a revisão é reforçada.
5. **Revisão**, com um pacote menor (só os documentos ligados aos itens): a reforçada no Opus 5.5
   (esforço alto), que só corrige o GAIJUL com evidência literal e conclusiva, salvo nos
   julgamentos (p11 a p13), em que a decisão assinada no SEI prevalece; a comum no Sonnet 5.5.
   Com `--reforcada-sonnet` (gravado na rodada, vale também ao retomar), a reforçada vai ao Sonnet
   5.5 com esforço alto, pela metade do preço; o bloco que já teve a reforçada no Opus fica como está.
   Com `--revisao-enxuta` (idem), só vai para revisão o item com conflito (uma leitura só, A e B
   discordam, divergência com a referência ou GAIJUL × SEI), num pedido só por processo ao Sonnet,
   com o pacote da revisão limitado a `TETO_REVISAO` caracteres.
6. **Consolidação**: `modelo-respostas-<rodada>.csv` e `resumo.json` na pasta da rodada.

Tudo fica em `<pasta>/agamemnon/caixas/<caixa>/modelo/<rodada>/`: pacotes, resultados brutos de
cada lote (`<etapa>-<bloco>.jsonl`) e o estado (`estado.json`). Rodar de novo com `--rodada`
retoma: lote já enviado não é reenviado, e o que deu erro vai num lote novo (até 3 tentativas).
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from . import config, pacotes
from .caixa import _milhar, _pasta
from .config import LOGS
from .diario import Diario
from .respostas import PERGUNTAS, ler_tabela
from .tabela import _mais_recente

LEITOR = "claude-haiku-5-5"
REVISOR = "claude-opus-5-5"          # revisão reforçada
REVISOR_COMUM = "claude-sonnet-5-5"  # revisão comum
LEITURAS = {"a": {"ordem": "recente", "effort": "medium"}, "b": {"ordem": "prioridade", "effort": "medium"}}
MAX_TOKENS = 32_000
TENTATIVAS = 3
ESPERA = 30      # segundos entre consultas ao lote
BLOCO = 200      # processos por bloco
# caracteres por pacote: ~93 mil tokens (2,09 caracteres por token na rodada de 25/11), abaixo dos
# 100 mil acima dos quais o Haiku 5.5 cobra cinco vezes mais
TETO_PACOTE = 190_000
TETO_REVISAO = 80_000   # pacote da revisão enxuta (~40 mil tokens)
# US$ por milhão de tokens, já com o desconto de 50% do lote (entrada, saída)
PRECO = {LEITOR: (0.05, 0.25), REVISOR: (2.00, 10.00), REVISOR_COMUM: (1.00, 5.00)}
PRECO_LONGO = {LEITOR: (0.25, 1.25)}   # Haiku 5.5 acima de 100 mil tokens de entrada
ETAPAS = ["Escolher processos e montar pacotes", "Leituras A e B (Haiku 5.5)", "Conferir e escolher revisões",
          "Revisão (Opus 5.5 e Sonnet 5.5)", "Consolidar"]

NUMS = [f"{i:02d}" for i in range(1, 22)]
SIM_NAO = {"01", "03", "04", "10", "14", "15", "16", "17", "18", "21"}
DATA = {"07", "13", "20"}
RESULTADO = {"11", "12"}
NUMERO = {"19"}
AUTO = {"02"}
LIVRE = {"08", "09"}        # texto livre: não se compara nem vai para revisão
CURTO = {"05", "06"}        # texto curto: compara por igualdade aproximada
JULGAMENTO = {"11", "12", "13"}   # o GAIJUL pode estar desatualizado: a decisão assinada no SEI prevalece
# referência (coluna do respostas-*.csv) e se ela vem sempre do GAIJUL
REFERENCIA = {"01": "p01_e_auto", "02": "p02_numero_ai", "03": "p03_embargo", "04": "p04_apreensao",
              "05": "p05_tipo_ultimo_documento", "06": "p06_unidade_ultimo_documento", "07": "p07_data_ultimo_documento",
              "10": "p10_apoio_gaijul_prescrito", "11": "p11_decisao_1a", "12": "p12_decisao_2a",
              "13": "p13_data_decisao_1a", "14": "p14_apoio_gaijul_conversao_multa_1a", "15": "p15_apoio_gaijul_prad_1a",
              "17": "p17_relatorio_circunstanciado", "19": "p19_qtd_intervalos_3anos", "20": "p20_data_lavratura",
              "21": "p21_manifestacao_pfe"}
APOIO_GAIJUL = {"10", "14", "15"}
TEXTO_PERGUNTA = {n: t for n, t, *_ in PERGUNTAS}
ORDEM_CONFIANCA = ["alta", "media", "baixa", "sem_evidencia"]

_RESPOSTA = {"type": "object", "additionalProperties": False,
             "required": ["valor", "detalhe", "sei", "evidencia", "confianca", "obs"],
             "properties": {"valor": {"type": "string"}, "detalhe": {"type": "string"},
                            "sei": {"type": "array", "items": {"type": "string"}},
                            "evidencia": {"type": "string"},
                            "confianca": {"type": "string", "enum": ORDEM_CONFIANCA},
                            "obs": {"type": "string"}}}
# Uma lista de itens, e não um objeto com 21 chaves: o objeto gera uma gramática grande demais
# para a saída estruturada ("compiled grammar is too large"). `por_pergunta` volta ao dicionário.
SCHEMA_LEITURA = {"type": "object", "additionalProperties": False, "required": ["respostas"], "properties": {"respostas": {
    "type": "array", "items": {**_RESPOSTA, "required": ["pergunta", *_RESPOSTA["required"]],
                               "properties": {"pergunta": {"type": "string", "enum": [f"p{n}" for n in NUMS]},
                                              **_RESPOSTA["properties"]}}}}}
DECISOES = ["confirma_gaijul", "corrige_gaijul", "leitura_a", "leitura_b", "outro", "indeterminado"]
SCHEMA_REVISAO = {"type": "object", "additionalProperties": False, "required": ["itens"], "properties": {"itens": {
    "type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["pergunta", "valor", "detalhe", "sei", "evidencia", "confianca", "decisao", "motivo"],
        "properties": {"pergunta": {"type": "string", "enum": [f"p{n}" for n in NUMS]},
                       **{k: v for k, v in _RESPOSTA["properties"].items() if k != "obs"},
                       "decisao": {"type": "string", "enum": DECISOES}, "motivo": {"type": "string"}}}}}}


def por_pergunta(resposta: dict | None) -> dict | None:
    """{"respostas": [{pergunta, ...}]} -> {pNN: {...}}; pergunta que faltou vira resposta vazia."""
    if resposta is None:
        return None
    itens = {i["pergunta"]: {k: v for k, v in i.items() if k != "pergunta"} for i in resposta.get("respostas", [])}
    vazio = {"valor": "", "detalhe": "", "sei": [], "evidencia": "", "confianca": "sem_evidencia", "obs": "faltou na resposta"}
    return {f"p{n}": itens.get(f"p{n}", vazio) for n in NUMS}


# ---------------------------------------------------------------- comparação
def _sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def normal(s: str) -> str:
    return " ".join(_sem_acento(str(s or "")).lower().split())


def valores(n: str, s: str) -> frozenset | None:
    """Os valores comparáveis de uma resposta (um por auto). None quando não dá para comparar."""
    partes = [p.strip() for p in str(s or "").split("|")]
    saida = set()
    for p in partes:
        q = normal(p)
        if q in ("", "-"):
            continue
        if n in SIM_NAO:
            if q.startswith("sim"):
                saida.add("sim")
            elif q.startswith("nao"):
                saida.add("nao")
            else:
                return None    # "indício", "indeterminado": não compara
        elif n in DATA:
            m = re.search(r"(\d{4})-(\d{2})-(\d{2})", q) or re.search(r"(\d{2})/(\d{2})/(\d{4})", q)
            if not m:
                continue
            a, b, c = m.groups()
            saida.add(f"{a}-{b}-{c}" if len(a) == 4 else f"{c}-{b}-{a}")
        elif n in AUTO:
            for num, serie in re.findall(r"(\d{3,})\s*-?\s*([a-z])?(?![a-z])", q):
                saida.add(f"{int(num)}{serie.upper()}")
        elif n in RESULTADO:
            if re.search(r"sem julgamento|nao ha decisao|sem decisao", q):
                saida.add("SEM")
            elif q.startswith("ha decisao"):
                return None
            else:
                saida.add(q.split()[0].upper())
        elif n in NUMERO:
            m = re.search(r"\d+", q)
            if m:
                saida.add(int(m.group()))
        else:
            saida.add(q)
    return frozenset(saida)


def concordam(n: str, a: str, b: str) -> bool | None:
    """True/False; None quando a pergunta não se compara ou um dos lados não é comparável."""
    if n in LIVRE:
        return None
    va, vb = valores(n, a), valores(n, b)
    if va is None or vb is None:
        return None
    if n in CURTO and va and vb:
        x, y = next(iter(va)), next(iter(vb))
        return x == y or x in y or y in x
    return va == vb


class Texto:
    """O pacote normalizado, com as sequências de 4 palavras, para conferir evidências."""
    def __init__(self, texto: str):
        self.normal = normal(texto)
        palavras = re.findall(r"\w+", self.normal)
        self.quadras = {tuple(palavras[i:i + 4]) for i in range(len(palavras) - 3)}

    def contem(self, evidencia: str, minimo: float = 0.85) -> bool:
        ev = normal(evidencia).strip("…. ")
        if not ev:
            return False
        if ev in self.normal:
            return True
        p = re.findall(r"\w+", ev)
        quadras = [tuple(p[i:i + 4]) for i in range(len(p) - 3)]
        return bool(quadras) and sum(q in self.quadras for q in quadras) / len(quadras) >= minimo


def confere(r: dict, texto: Texto, seis: set[str]) -> bool:
    """A evidência está no pacote e os SEI citados existem no processo. Resposta vazia confere."""
    if not (r.get("valor") or "").strip() or r.get("confianca") == "sem_evidencia":
        return True
    if not texto.contem(r.get("evidencia") or ""):
        return False
    return all(re.sub(r"\D", "", s) in seis for s in r.get("sei") or [] if re.sub(r"\D", "", s))


# ---------------------------------------------------------------- seleção para revisão
def referencia(n: str, resp: dict) -> tuple[str, str]:
    """(valor, fonte) da referência: fonte 'GAIJUL' ou 'cruzamento'; vazio se não há."""
    col = REFERENCIA.get(n)
    valor = (resp.get(col) or "").strip() if col else ""
    if not valor:
        return "", ""
    fonte = "GAIJUL" if n in APOIO_GAIJUL or "gaijul" in (resp.get(f"p{n}_fonte") or "") else "cruzamento"
    return valor, fonte


def itens_de_revisao(a: dict | None, b: dict | None, resp: dict, ok_a: dict, ok_b: dict,
                     enxuta: bool = False) -> list[dict]:
    """Os itens de um processo que vão para revisão, com o motivo e se é reforçada.

    `enxuta`: só há revisão quando há conflito (uma leitura só, A e B discordam, as leituras
    divergem da referência ou o cruzamento já marcava GAIJUL × SEI). Evidência que não confere e
    confiança baixa entram no motivo, mas sozinhas não mandam o item para revisão."""
    itens = []
    for n in NUMS:
        if n in LIVRE:
            continue
        k = f"p{n}"
        ra, rb = (a or {}).get(k), (b or {}).get(k)
        motivos, reforcada, conflito = [], False, False
        if ra is None or rb is None:
            motivos.append("só uma leitura respondeu")
            conflito = True
        elif concordam(n, ra["valor"], rb["valor"]) is False:
            motivos.append("leituras A e B discordam")
            conflito = True
        for nome, r, ok in (("A", ra, ok_a), ("B", rb, ok_b)):
            if r is not None and not ok.get(k, True):
                motivos.append(f"evidência da leitura {nome} não confere com o pacote")
            if r is not None and r.get("confianca") == "baixa":
                motivos.append(f"leitura {nome} com confiança baixa")
        ref, fonte = referencia(n, resp)
        consenso = (ra or rb or {}).get("valor", "")
        if ref and concordam(n, consenso, ref) is False:
            motivos.append(f"leituras divergem do {fonte}")
            reforcada = reforcada or fonte == "GAIJUL"
            conflito = True
        if resp.get(f"p{n}_diverge") == "sim":
            motivos.append("o cruzamento já marcava divergência entre GAIJUL e SEI")
            reforcada = True
            conflito = True
        if motivos and (conflito or not enxuta):
            itens.append({"pergunta": k, "texto": TEXTO_PERGUNTA.get(n, ""), "motivo": "; ".join(dict.fromkeys(motivos)),
                          "reforcada": reforcada, "julgamento": n in JULGAMENTO,
                          "leitura_a": None if ra is None else {**ra, "evidencia_confere": ok_a.get(k, True)},
                          "leitura_b": None if rb is None else {**rb, "evidencia_confere": ok_b.get(k, True)},
                          "referencia": {"valor": ref, "fonte": fonte,
                                         "contraprova_sei": next((resp[c] for c in resp if c.startswith(f"p{n}_sei_") and resp[c]), "")}
                          if ref else None})
    return itens


# ---------------------------------------------------------------- consolidação
COLUNAS_POR_PERGUNTA = ["valor", "detalhe", "fonte", "confianca", "sei", "evidencia", "referencia", "referencia_fonte",
                        "concorda_referencia", "revisao", "motivo"]
COLUNAS = ["processo", "processo_numeros", "ano", "rodada", "alertas"] + [f"p{n}_{c}" for n in NUMS for c in COLUNAS_POR_PERGUNTA]
# Alertas do processo (coluna `alertas`, separados por " | "). Achados da rodada de 25/11/2026: nos
# processos de 2025-26 o modelo costuma dizer que não há auto (apuração ainda sem auto lavrado),
# contra o cruzamento, que olha o tipo do processo; muitos estão fora do GAIJUL; e o "não" de uma
# pergunta vem sem trecho literal, porque não há o que copiar quando algo falta.
SEM_AUTO = "sem auto lavrado: o modelo diz que não é auto, o cruzamento diz que é"
FORA_GAIJUL = "fora do GAIJUL"
POR_AUSENCIA = "respostas 'não' sem trecho literal (por ausência)"


def alertas(linha: dict, resp: dict) -> str:
    saida = []
    if normal(linha.get("p01_valor")).startswith("nao") and normal(resp.get("p01_e_auto")).startswith("sim"):
        saida.append(SEM_AUTO)
    if (resp.get("gaijul_autos") or "").strip() in ("", "0"):
        saida.append(FORA_GAIJUL)
    ausentes = sum(1 for n in SIM_NAO if normal(linha.get(f"p{n}_valor")).startswith("nao")
                   and (not (linha.get(f"p{n}_evidencia") or "").strip() or linha.get(f"p{n}_confianca") == "sem_evidencia"))
    if ausentes:
        saida.append(f"{ausentes} {POR_AUSENCIA}")
    return " | ".join(saida)


def remarcar(arq: Path, resp: dict[str, dict]) -> int:
    """Refaz a coluna `alertas` de um `modelo-respostas-*.csv` já gravado, sem ir à API."""
    with arq.open(encoding="utf-8-sig", newline="") as f:
        linhas = list(csv.DictReader(f, delimiter=";"))
    for l in linhas:
        l["alertas"] = alertas(l, resp.get(l["processo_numeros"], {}))
    gravar([{c: l.get(c, "") for c in COLUNAS} for l in linhas], arq)
    return sum(1 for l in linhas if l["alertas"])


def consolidar(proc: dict, a: dict | None, b: dict | None, revisados: dict[str, dict], itens: list[dict], resp: dict,
               rodada: str, reforcada_por: str = "Opus") -> dict:
    """Uma linha do CSV. `revisados`: pNN -> item da revisão (de qualquer revisor)."""
    linha = {"processo": proc["processo"], "processo_numeros": proc["processo_numeros"], "ano": proc.get("ano", ""),
             "rodada": rodada}
    pedidos = {i["pergunta"]: i for i in itens}
    for n in NUMS:
        k = f"p{n}"
        ra, rb = (a or {}).get(k), (b or {}).get(k)
        if k in revisados:
            r = revisados[k]
            fonte = f"revisão reforçada ({reforcada_por})" if pedidos.get(k, {}).get("reforcada") else "revisão (Sonnet)"
        elif k in pedidos:      # foi pedida e não voltou: fica a leitura A, marcada
            r, fonte = ra or rb or {}, "leitura A (revisão pedida, sem resposta)"
        elif ra and rb:
            r = ra if ORDEM_CONFIANCA.index(ra["confianca"]) <= ORDEM_CONFIANCA.index(rb["confianca"]) else rb
            fonte = "leitura A" if n in LIVRE else "leituras A e B"
        else:
            r, fonte = ra or rb or {}, "uma leitura"
        ref, ref_fonte = referencia(n, resp)
        conc = concordam(n, r.get("valor", ""), ref) if ref else None
        linha.update({f"{k}_valor": r.get("valor", ""), f"{k}_detalhe": r.get("detalhe", ""), f"{k}_fonte": fonte if r else "",
                      f"{k}_confianca": r.get("confianca", ""), f"{k}_sei": " | ".join(r.get("sei") or []),
                      f"{k}_evidencia": r.get("evidencia", ""), f"{k}_referencia": ref, f"{k}_referencia_fonte": ref_fonte,
                      f"{k}_concorda_referencia": "" if conc is None else ("sim" if conc else "não"),
                      f"{k}_revisao": revisados.get(k, {}).get("decisao", ""),
                      f"{k}_motivo": revisados.get(k, {}).get("motivo") or pedidos.get(k, {}).get("motivo", "")})
    linha["alertas"] = alertas(linha, resp)
    return linha


# ---------------------------------------------------------------- lote
def cliente():
    import anthropic
    chave, ws = os.environ.get("ANTHROPIC_API_KEY"), os.environ.get("ANTHROPIC_WORKSPACE_ID")
    if not chave:
        raise SystemExit("falta ANTHROPIC_API_KEY no ambiente (use scripts\\lote-caixa.ps1)")
    cabecalhos = {"anthropic-workspace-id": ws} if ws else None
    return anthropic.Anthropic(api_key=chave, default_headers=cabecalhos, max_retries=5)


def _custo(modelo: str, uso: dict) -> float:
    entrada = uso.get("input_tokens", 0) + uso.get("cache_creation_input_tokens", 0) + uso.get("cache_read_input_tokens", 0)
    pe, ps = (PRECO_LONGO if entrada > 100_000 and modelo in PRECO_LONGO else PRECO)[modelo]
    return (entrada * pe + uso.get("output_tokens", 0) * ps) / 1e6


class Rodada:
    def __init__(self, pasta: Path, diario: Diario):
        self.pasta, self.diario = pasta, diario
        self.arq = pasta / "estado.json"
        self.estado = json.loads(self.arq.read_text(encoding="utf-8")) if self.arq.exists() else {"lotes": {}}

    def salvar(self):
        self.arq.write_text(json.dumps(self.estado, ensure_ascii=False, indent=1), encoding="utf-8")

    def resultados(self, etapa: str) -> dict[str, dict]:
        arq = self.pasta / f"{etapa}.jsonl"
        saida = {}
        if arq.exists():
            for l in arq.read_text(encoding="utf-8").splitlines():
                r = json.loads(l)
                if r.get("ok"):
                    saida[r["id"]] = r
        return saida

    def gasto(self) -> float:
        return sum(json.loads(l).get("custo", 0) for arq in self.pasta.glob("*.jsonl")
                   for l in arq.read_text(encoding="utf-8").splitlines())

    def executar(self, trabalhos: list[tuple[str, str, dict[str, dict]]], etapa_idx: int, cli) -> dict[str, dict[str, dict]]:
        """Para cada (etapa, modelo, pedidos): manda o que ainda não tem resultado, todos os lotes
        ao mesmo tempo; espera, grava e repete para o que falhou, até TENTATIVAS lotes por etapa."""
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request
        feitos = {e: self.resultados(e) for e, _, _ in trabalhos}
        modelo_de = {e: m for e, m, _ in trabalhos}
        while True:
            abertos = []
            for etapa, modelo, pedidos in trabalhos:
                lotes = self.estado["lotes"].setdefault(etapa, [])
                pendente = next((l for l in lotes if not l.get("baixado")), None)
                faltam = {k: v for k, v in pedidos.items() if k not in feitos[etapa]}
                if not pendente and faltam:
                    if len(lotes) >= TENTATIVAS:
                        self.diario.diga(f"{etapa}: {len(faltam)} pedidos sem resposta depois de {TENTATIVAS} lotes",
                                         nivel="aviso", etapa=etapa_idx)
                        continue
                    lote = cli.messages.batches.create(requests=[
                        Request(custom_id=k, params=MessageCreateParamsNonStreaming(**v)) for k, v in faltam.items()])
                    pendente = {"id": lote.id, "pedidos": len(faltam), "criado": f"{datetime.now():%Y-%m-%d %H:%M:%S}"}
                    lotes.append(pendente)
                    self.salvar()
                    self.diario.diga(f"{etapa}: lote {lote.id} enviado com {len(faltam)} pedidos ({modelo})", etapa=etapa_idx)
                if pendente:
                    abertos.append((etapa, pendente))
            if not abertos:
                return feitos
            while True:
                fim = True
                partes, prontos, total = [], 0, 0
                for etapa, pendente in abertos:
                    b = cli.messages.batches.retrieve(pendente["id"])
                    c = b.request_counts
                    pr = c.succeeded + c.errored + c.canceled + c.expired
                    prontos, total = prontos + pr, total + pendente["pedidos"]
                    partes.append(f"{etapa} {pr}/{pendente['pedidos']}")
                    pendente["terminou"] = b.processing_status == "ended"
                    fim = fim and pendente["terminou"]
                self.diario.andamento("lotes: " + " · ".join(partes), etapa=etapa_idx, feitos=prontos, total=total,
                                      sem_linha=not fim)
                if fim:
                    break
                time.sleep(ESPERA)
            for etapa, pendente in abertos:
                self._baixar(etapa, modelo_de[etapa], pendente, feitos[etapa], etapa_idx, cli)

    def _baixar(self, etapa, modelo, pendente, feitos, etapa_idx, cli):
        with (self.pasta / f"{etapa}.jsonl").open("a", encoding="utf-8") as f:
            for r in cli.messages.batches.results(pendente["id"]):
                reg = {"id": r.custom_id, "lote": pendente["id"], "tipo": r.result.type, "ok": False}
                if r.result.type == "succeeded":
                    msg = r.result.message
                    uso = msg.usage.model_dump() if msg.usage else {}
                    reg["uso"], reg["custo"] = uso, _custo(modelo, uso)
                    texto = next((x.text for x in msg.content if x.type == "text"), "")
                    if msg.stop_reason in ("end_turn", "stop_sequence") and texto:
                        try:
                            reg["resposta"], reg["ok"] = json.loads(texto), True
                        except json.JSONDecodeError:
                            reg["erro"] = "JSON inválido"
                    else:
                        reg["erro"] = f"parou por {msg.stop_reason}"
                elif r.result.type == "errored":
                    reg["erro"] = str(getattr(r.result.error, "error", r.result.error))[:300]
                f.write(json.dumps(reg, ensure_ascii=False) + "\n")
                if reg["ok"]:
                    feitos[r.custom_id] = reg
                else:
                    self.diario.diga(f"{etapa}: {r.custom_id} sem resposta ({reg.get('erro') or r.result.type})",
                                     nivel="aviso", etapa=etapa_idx)
        pendente["baixado"] = True
        self.salvar()


def _pedido(modelo: str, sistema: str, conteudo: str, schema: dict, effort: str) -> dict:
    return {"model": modelo, "max_tokens": MAX_TOKENS, "system": sistema,
            "messages": [{"role": "user", "content": conteudo}],
            "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}}}


def e_auto(resp: dict) -> bool:
    return (resp.get("p01_e_auto") or "").strip().lower().startswith("sim")


def escolher(tabela: list[dict], resp: dict[str, dict], piloto: int | None = None, desde: int | None = None,
             ate: int | None = None, so_fiscalizacao: bool = False) -> list[dict]:
    """Os processos do escopo na ordem de prioridade: autos de infração primeiro, do ano mais antigo
    do escopo para o mais novo; depois os demais. O piloto pega metade com divergência no
    cruzamento e metade sem, entre os autos do escopo, numa ordem estável.

    `ate` deixa só os processos até esse ano de protocolo. `so_fiscalizacao` tira os que não têm
    nenhum sinal de auto nem de fiscalização (pergunta 1 do cruzamento sem modelo: GAIJUL,
    documento Auto de Infração na árvore ou tipo de processo de fiscalização), como frequência,
    diárias e protocolo."""
    ano = lambda p: int(p.get("ano") or 0)
    r = lambda p: resp.get(p["processo_numeros"], {})
    escopo = [p for p in tabela if (not desde or ano(p) >= desde) and (not ate or ano(p) <= ate)
              and (not so_fiscalizacao or e_auto(r(p)))]
    prioridade = lambda p: (not e_auto(r(p)), ano(p), tabela.index(p))
    if not piloto:
        return sorted(escopo, key=prioridade)
    chave = lambda p: hashlib.sha1(p["processo_numeros"].encode()).hexdigest()
    div = lambda p: any(v == "sim" for c, v in r(p).items() if c.endswith("_diverge"))
    autos = [p for p in escopo if e_auto(r(p))] or escopo
    com = sorted((p for p in autos if div(p)), key=chave)[: piloto // 2]
    sem = sorted((p for p in autos if not div(p)), key=chave)[: piloto - len(com)]
    return sorted(com + sem, key=prioridade)


def rodar(origem: str, pasta: str | None = None, piloto: int | None = None, nome: str | None = None,
          desde: int | None = None, orcamento: float | None = None, ate: int | None = None,
          so_fiscalizacao: bool = False, reforcada_sonnet: bool = False, revisao_enxuta: bool = False) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    nome = nome or f"{'piloto' if piloto else 'caixa'}-{datetime.now():%Y-%m-%d-%H%M}"
    pasta_r = da_caixa / "modelo" / nome
    (pasta_r / "pacotes").mkdir(parents=True, exist_ok=True)
    diario = Diario("agamemnon", LOGS, tarefa=f"Respostas pelo modelo, caixa {origem}, rodada {nome} (sem ir ao SEI)",
                    unidade="processos", etapas=ETAPAS, destino=str(pasta_r), sem_sinal_apos=900,
                    config={"Leituras": f"{LEITOR} A (recente primeiro) e B (decisões primeiro)",
                            "Revisão": f"{REVISOR} (reforçada) e {REVISOR_COMUM} (comum)"})
    rod = Rodada(pasta_r, diario)
    try:
        cli = cliente()
        arq_t = _mais_recente(da_caixa, "tabela-processos-*.csv", "a tabela de processos")
        arq_r = _mais_recente(da_caixa, "respostas-*.csv", "as respostas sem modelo (rode antes agamemnon.respostas)")
        diario.inicio(f"lendo {arq_t.name} e {arq_r.name}", etapa=0)
        resp = {l["processo_numeros"]: l for l in csv.DictReader(arq_r.open(encoding="utf-8-sig"), delimiter=";")}
        tabela = list(ler_tabela(arq_t))
        if "processos" not in rod.estado:
            escolhidos = escolher(tabela, resp, piloto, desde, ate, so_fiscalizacao)
            rod.estado.update({"processos": [p["processo_numeros"] for p in escolhidos], "tabela": arq_t.name,
                               "respostas": arq_r.name, "desde": desde, "ate": ate, "so_fiscalizacao": so_fiscalizacao,
                               "criada": f"{datetime.now():%Y-%m-%d %H:%M}"})
            rod.salvar()
        if orcamento is not None:
            rod.estado["orcamento"] = orcamento
            rod.salvar()
        if reforcada_sonnet or revisao_enxuta:
            rod.estado["reforcada_no_sonnet"] = True
            rod.estado["revisao_enxuta"] = rod.estado.get("revisao_enxuta") or revisao_enxuta
            rod.salvar()
        orcamento = rod.estado.get("orcamento")
        por_num = {p["processo_numeros"]: p for p in tabela}
        escolhidos = [por_num[k] for k in rod.estado["processos"] if k in por_num]
        total = len(escolhidos)
        autos = sum(e_auto(resp.get(p["processo_numeros"], {})) for p in escolhidos)
        diario.diga(f"{total} processos no escopo ({autos} autos de infração)" + (f", desde {desde}" if desde else "")
                    + (f", até {ate}" if ate else "") + (", só fiscalização" if so_fiscalizacao else "")
                    + (f" · orçamento US$ {orcamento:.2f}" if orcamento else ""), etapa=0)
        blocos = [escolhidos[i:i + BLOCO] for i in range(0, total, BLOCO)]
        linhas, feitos_n = [], 0
        for nb, bloco in enumerate(blocos, 1):
            gasto = rod.gasto()
            media = gasto / feitos_n if feitos_n else None
            if orcamento and media and gasto + media * len(bloco) > orcamento and not rod.estado["lotes"].get(f"leitura-a-{nb}"):
                diario.diga(f"PAROU antes do bloco {nb}: gasto US$ {gasto:.2f} + previsão US$ {media * len(bloco):.2f} passaria do "
                            f"orçamento de US$ {orcamento:.2f}; {total - feitos_n} processos ficam para depois", nivel="aviso", etapa=4)
                break
            linhas += rodar_bloco(rod, cli, bloco, nb, len(blocos), resp, nome, diario)
            feitos_n += len(bloco)
            gravar(linhas, pasta_r / f"modelo-respostas-{nome}.csv")
            diario.andamento(f"bloco {nb} de {len(blocos)} pronto · gasto US$ {rod.gasto():.2f}", etapa=4,
                             feitos=feitos_n, total=total, contadores={"custo US$": round(rod.gasto(), 2)})
        resumo = resumir(linhas, pasta_r)
        resumo["custo_usd"] = round(rod.gasto(), 4)
        (pasta_r / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")
        for n, q in resumo["perguntas"].items():
            diario.diga(f"p{n} {TEXTO_PERGUNTA.get(n, '')}: {q['respondidas']} respondidas · revisadas {q['revisadas']} · "
                        f"concorda com a referência {q['concorda_ref']}/{q['com_ref']}"
                        + (f" · GAIJUL corrigido {q['corrige_gaijul']}" if q["corrige_gaijul"] else ""), etapa=4)
    except BaseException as e:
        diario.fim(f"interrompido: {type(e).__name__}: {str(e)[:200]}", ok=False)
        raise
    diario.fim(f"CONCLUÍDO: {len(linhas)} de {total} processos · custo US$ {resumo['custo_usd']:.2f} · "
               f"{pasta_r / f'modelo-respostas-{nome}.csv'}", etapa=4, feitos=len(linhas), total=total,
               contadores={"custo US$": resumo["custo_usd"]})
    return 0


def rodar_bloco(rod: Rodada, cli, bloco: list[dict], nb: int, nblocos: int, resp: dict, nome: str, diario: Diario) -> list[dict]:
    docs = config.OMNIUS_DADOS / "documentos"
    sist_l = (config.AGENTE / "leitura.md").read_text(encoding="utf-8")
    sist_r = sist_l + "\n\n# Revisão\n\n" + (config.AGENTE / "revisao.md").read_text(encoding="utf-8")
    textos, pedidos = {}, {"a": {}, "b": {}}
    for i, p in enumerate(bloco, 1):
        k = p["processo_numeros"]
        for leitura, cfg in LEITURAS.items():
            texto, _ = pacotes.montar(p, docs, cfg["ordem"], teto_pacote=TETO_PACOTE)
            if leitura == "a":
                textos[k] = Texto(texto)
                (rod.pasta / "pacotes" / f"{k}.txt").write_text(texto, encoding="utf-8")
            pedidos[leitura][k] = _pedido(LEITOR, sist_l, texto, SCHEMA_LEITURA, cfg["effort"])
        diario.andamento(f"bloco {nb}/{nblocos}: pacote de {p['processo']}", etapa=0, feitos=i, total=len(bloco),
                         sem_linha=i != len(bloco))
    tokens = sum(len(t.normal) for t in textos.values()) / 3.6
    diario.diga(f"bloco {nb}/{nblocos}: {len(bloco)} pacotes, ~{tokens / 1e6:.2f} M tokens por leitura", etapa=0)

    lidos = rod.executar([(f"leitura-{l}-{nb}", LEITOR, pedidos[l]) for l in LEITURAS], 1, cli)
    res = {l: {k: por_pergunta(r["resposta"]) for k, r in lidos[f"leitura-{l}-{nb}"].items()} for l in LEITURAS}
    diario.diga(f"bloco {nb}: leituras A {len(res['a'])} e B {len(res['b'])} de {len(bloco)} · gasto US$ {rod.gasto():.2f}",
                etapa=1, nivel="ok", contadores={"custo US$": round(rod.gasto(), 2)})

    itens, pedidos_r = {}, {"opus": {}, "sonnet": {}, "unica": {}}
    falhas = 0
    # As opções da rodada valem só para bloco que ainda não foi revisado: o que já foi segue como
    # estava, lido do que já voltou, sem reenviar.
    # `reforcada_no_sonnet`: a revisão reforçada vai ao Sonnet (esforço alto), não ao Opus.
    # `revisao_enxuta`: só revisa conflito (ver `itens_de_revisao`), num pedido só por processo
    # ao Sonnet, com o pacote da revisão limitado a `TETO_REVISAO`.
    ja_revisado = any((rod.pasta / f"revisao-{g}-{nb}.jsonl").exists() for g in ("opus", "sonnet", "reforcada"))
    enxuta = bool(rod.estado.get("revisao_enxuta")) and not ja_revisado
    no_sonnet = enxuta or (bool(rod.estado.get("reforcada_no_sonnet")) and not (rod.pasta / f"revisao-opus-{nb}.jsonl").exists())
    rev_reforcada = REVISOR_COMUM if no_sonnet else REVISOR
    for p in bloco:
        k = p["processo_numeros"]
        seis = {re.sub(r"\D", "", d.get("sei") or "") for d in p["documentos"]} - {""}
        la, lb = res["a"].get(k), res["b"].get(k)
        ok_a = {q: confere(r, textos[k], seis) for q, r in (la or {}).items()}
        ok_b = {q: confere(r, textos[k], seis) for q, r in (lb or {}).items()}
        falhas += sum(not v for v in [*ok_a.values(), *ok_b.values()])
        itens[k] = itens_de_revisao(la, lb, resp.get(k, {}), ok_a, ok_b, enxuta)
        if not itens[k] or not (la or lb):
            continue
        grupos = ((("unica", itens[k]),) if enxuta else
                  (("opus", [i for i in itens[k] if i["reforcada"]]), ("sonnet", [i for i in itens[k] if not i["reforcada"]])))
        for grupo, sel in grupos:
            if not sel:
                continue
            citados = {s for i in sel for lado in ("leitura_a", "leitura_b") for s in ((i[lado] or {}).get("sei") or [])}
            foco = pacotes.foco_de([i["pergunta"] for i in sel], citados)
            pacote, _ = pacotes.montar(p, docs, "recente", foco, teto_pacote=TETO_REVISAO if enxuta else TETO_PACOTE)
            corpo = (pacote + "\n\n== ITENS PARA REVISÃO\n"
                     + json.dumps([{c: v for c, v in i.items() if c not in ("texto", "reforcada", "julgamento")}
                                   | {"pergunta_texto": i["texto"],
                                      "regra": "julgamento: a decisão assinada no SEI prevalece sobre o GAIJUL" if i["julgamento"]
                                      else ("reforçada: mantenha o GAIJUL salvo evidência literal e conclusiva" if i["reforcada"]
                                            else "comum")}
                                   for i in sel], ensure_ascii=False, indent=1))
            if grupo == "unica":
                modelo, effort = REVISOR_COMUM, ("high" if any(i["reforcada"] for i in sel) else "medium")
            else:
                modelo, effort = (rev_reforcada, "high") if grupo == "opus" else (REVISOR_COMUM, "medium")
            pedidos_r[grupo][k] = _pedido(modelo, sist_r, corpo, SCHEMA_REVISAO, effort)
    n_itens = sum(len(v) for v in itens.values())
    n_ref = sum(i["reforcada"] for v in itens.values() for i in v)
    if enxuta:
        grupos_txt = f"um pedido por processo (Sonnet) {len(pedidos_r['unica'])} processos"
    else:
        grupos_txt = (f"reforçada ({_nome(rev_reforcada)}) {len(pedidos_r['opus'])} e comum (Sonnet) "
                      f"{len(pedidos_r['sonnet'])} processos")
    diario.diga(f"bloco {nb}: revisão de {n_itens} itens ({n_ref} reforçados) · {grupos_txt} · "
                f"evidências que não conferem: {falhas}", etapa=2, nivel="ok")

    etapa_ref = "reforcada" if no_sonnet else "opus"
    nomes = {"opus": etapa_ref, "sonnet": "sonnet", "unica": "unica"}
    trabalhos = [(f"revisao-{nomes[g]}-{nb}", rev_reforcada if g == "opus" else REVISOR_COMUM, pedidos_r[g])
                 for g in ("opus", "sonnet", "unica") if pedidos_r[g]]
    rev = rod.executar(trabalhos, 3, cli) if trabalhos else {}
    revisados: dict[str, dict[str, dict]] = {}
    for etapa, regs in rev.items():
        for k, r in regs.items():
            for i in r["resposta"].get("itens", []):
                revisados.setdefault(k, {})[i["pergunta"]] = i
    return [consolidar(p, res["a"].get(p["processo_numeros"]), res["b"].get(p["processo_numeros"]),
                       revisados.get(p["processo_numeros"], {}), itens[p["processo_numeros"]],
                       resp.get(p["processo_numeros"], {}), nome, _nome(rev_reforcada)) for p in bloco]


def _nome(modelo: str) -> str:
    return "Opus" if "opus" in modelo else "Sonnet"


def gravar(linhas: list[dict], arq: Path) -> None:
    with arq.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, delimiter=";", quoting=csv.QUOTE_ALL)
        w.writeheader()
        w.writerows(linhas)


def resumir(linhas: list[dict], pasta: Path) -> dict:
    perguntas = {}
    for n in NUMS:
        k = f"p{n}"
        decisoes = [l[f"{k}_revisao"] for l in linhas if l[f"{k}_revisao"]]
        perguntas[n] = {"respondidas": sum(1 for l in linhas if l[f"{k}_valor"]),
                        "revisadas": sum(1 for l in linhas if l[f"{k}_fonte"].startswith("revisão")),
                        "com_ref": sum(1 for l in linhas if l[f"{k}_concorda_referencia"]),
                        "concorda_ref": sum(1 for l in linhas if l[f"{k}_concorda_referencia"] == "sim"),
                        "corrige_gaijul": decisoes.count("corrige_gaijul"), "decisoes": {d: decisoes.count(d) for d in set(decisoes)}}
    custos = {arq.stem: round(sum(json.loads(l).get("custo", 0) for l in arq.read_text(encoding="utf-8").splitlines()), 4)
              for arq in sorted(pasta.glob("*.jsonl"))}
    return {"processos": len(linhas), "custo_por_etapa": custos, "perguntas": perguntas}


def main(args: list[str]) -> int:
    if not args or "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    opc = {}
    for nome in ("--pasta", "--piloto", "--rodada", "--desde", "--ate", "--orcamento"):
        if nome in args:
            i = args.index(nome)
            opc[nome], args = args[i + 1], args[:i] + args[i + 2:]
    if "--remarcar" in args:     # só refaz a coluna `alertas` do CSV da rodada, sem API
        config.escolher_dados(opc.get("--pasta"))
        da_caixa = config.CAIXAS / _pasta(args[0])
        arq = da_caixa / "modelo" / opc["--rodada"] / f"modelo-respostas-{opc['--rodada']}.csv"
        arq_r = _mais_recente(da_caixa, "respostas-*.csv", "as respostas sem modelo")
        resp = {l["processo_numeros"]: l for l in csv.DictReader(arq_r.open(encoding="utf-8-sig"), delimiter=";")}
        print(f"{remarcar(arq, resp)} processos com alerta em {arq}")
        return 0
    todos = "--todos" in args
    so_fisc = "--so-fiscalizacao" in args
    ref_sonnet = "--reforcada-sonnet" in args
    enxuta = "--revisao-enxuta" in args
    args = [a for a in args if a not in ("--todos", "--so-fiscalizacao", "--reforcada-sonnet", "--revisao-enxuta")]
    if not todos and "--piloto" not in opc and "--rodada" not in opc:
        raise SystemExit("diga --piloto N, --todos ou --rodada <nome> (para retomar)")
    return rodar(args[0], opc.get("--pasta"), int(opc["--piloto"]) if "--piloto" in opc else None, opc.get("--rodada"),
                 int(opc["--desde"]) if "--desde" in opc else None,
                 float(opc["--orcamento"]) if "--orcamento" in opc else None,
                 int(opc["--ate"]) if "--ate" in opc else None, so_fisc, ref_sonnet, enxuta)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
