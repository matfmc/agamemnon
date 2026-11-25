"""Respostas do formulário pelo modelo, em lote (Message Batches API), sem ir ao SEI.

    uv run python -m agamemnon.lote "EI CT Itaituba" --piloto 20
    uv run python -m agamemnon.lote "EI CT Itaituba" --todos
    uv run python -m agamemnon.lote "EI CT Itaituba" --rodada piloto-2026-11-25-1030   # retoma

Precisa de ANTHROPIC_API_KEY e ANTHROPIC_WORKSPACE_ID no ambiente (o script
`scripts\\lote-caixa.ps1` os lê do 1Password). Nada é gravado com a chave.

Fluxo, para cada processo:

1. **Pacote** (`agamemnon.pacotes`): índice, andamentos e texto dos documentos.
2. **Leituras A e B** (Haiku 5.5, às cegas): as 21 perguntas, sem ver o GAIJUL nem o cruzamento.
   A lê os documentos em ordem direta com esforço médio; B, em ordem inversa com esforço alto.
3. **Conferência** (sem modelo): o SEI citado existe no processo e a evidência está no pacote.
4. **Seleção para revisão**, por pergunta: A e B discordam; evidência não confere; confiança
   baixa; as leituras divergem da referência (GAIJUL ou cruzamento sem modelo); ou o cruzamento
   já marcava divergência entre GAIJUL e SEI. Onde a referência é o GAIJUL, a revisão é reforçada.
5. **Revisão** (Opus 5.5): vê as leituras e a referência. Na reforçada (esforço alto), o GAIJUL só
   é corrigido com evidência literal e conclusiva.
6. **Consolidação**: `modelo-respostas-<rodada>.csv` e `resumo.json` na pasta da rodada.

Tudo fica em `<pasta>/agamemnon/caixas/<caixa>/modelo/<rodada>/`: pacotes, pedidos, resultados
brutos de cada lote (`<etapa>.jsonl`) e o estado (`estado.json`). Rodar de novo com `--rodada`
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
REVISOR = "claude-opus-5-5"
LEITURAS = {"a": {"ordem": "direta", "effort": "medium"}, "b": {"ordem": "inversa", "effort": "high"}}
MAX_TOKENS = 32_000
TENTATIVAS = 3
ESPERA = 30   # segundos entre consultas ao lote
# US$ por milhão de tokens, já com o desconto de 50% do lote (entrada, saída)
PRECO = {LEITOR: (0.05, 0.25), REVISOR: (2.00, 10.00)}
PRECO_LONGO = {LEITOR: (0.25, 1.25)}   # Haiku 5.5 acima de 100 mil tokens de entrada
ETAPAS = ["Escolher processos e montar pacotes", "Leituras A e B (Haiku 5.5)", "Conferir e escolher revisões",
          "Revisão (Opus 5.5)", "Consolidar"]

NUMS = [f"{i:02d}" for i in range(1, 22)]
SIM_NAO = {"01", "03", "04", "10", "14", "15", "16", "17", "18", "21"}
DATA = {"07", "13", "20"}
RESULTADO = {"11", "12"}
NUMERO = {"19"}
AUTO = {"02"}
LIVRE = {"08", "09"}        # texto livre: não se compara nem vai para revisão
CURTO = {"05", "06"}        # texto curto: compara por igualdade aproximada
# referência (coluna do respostas-*.csv) e se ela vem sempre do GAIJUL
REFERENCIA = {"01": "p01_e_auto", "02": "p02_numero_ai", "03": "p03_embargo", "04": "p04_apreensao",
              "05": "p05_tipo_ultimo_documento", "06": "p06_unidade_ultimo_documento", "07": "p07_data_ultimo_documento",
              "10": "p10_apoio_gaijul_prescrito", "11": "p11_decisao_1a", "12": "p12_decisao_2a",
              "13": "p13_data_decisao_1a", "14": "p14_apoio_gaijul_conversao_multa_1a", "15": "p15_apoio_gaijul_prad_1a",
              "17": "p17_relatorio_circunstanciado", "19": "p19_qtd_intervalos_3anos", "20": "p20_data_lavratura",
              "21": "p21_manifestacao_pfe"}
APOIO_GAIJUL = {"10", "14", "15"}
TEXTO_PERGUNTA = {n: t for n, t, *_ in PERGUNTAS}

_RESPOSTA = {"type": "object", "additionalProperties": False,
             "required": ["valor", "detalhe", "sei", "evidencia", "confianca", "obs"],
             "properties": {"valor": {"type": "string"}, "detalhe": {"type": "string"},
                            "sei": {"type": "array", "items": {"type": "string"}},
                            "evidencia": {"type": "string"},
                            "confianca": {"type": "string", "enum": ["alta", "media", "baixa", "sem_evidencia"]},
                            "obs": {"type": "string"}}}
# Uma lista de itens, e não um objeto com 21 chaves: o objeto gera uma gramática grande demais
# para a saída estruturada ("compiled grammar is too large"). `por_pergunta` volta ao dicionário.
SCHEMA_LEITURA = {"type": "object", "additionalProperties": False, "required": ["respostas"], "properties": {"respostas": {
    "type": "array", "items": {**_RESPOSTA, "required": ["pergunta", *_RESPOSTA["required"]],
                               "properties": {"pergunta": {"type": "string", "enum": [f"p{n}" for n in NUMS]},
                                              **_RESPOSTA["properties"]}}}}}


def por_pergunta(resposta: dict | None) -> dict | None:
    """{"respostas": [{pergunta, ...}]} -> {pNN: {...}}; pergunta que faltou vira resposta vazia."""
    if resposta is None:
        return None
    itens = {i["pergunta"]: {k: v for k, v in i.items() if k != "pergunta"} for i in resposta.get("respostas", [])}
    vazio = {"valor": "", "detalhe": "", "sei": [], "evidencia": "", "confianca": "sem_evidencia", "obs": "faltou na resposta"}
    return {f"p{n}": itens.get(f"p{n}", vazio) for n in NUMS}
DECISOES = ["confirma_gaijul", "corrige_gaijul", "leitura_a", "leitura_b", "outro", "indeterminado"]
SCHEMA_REVISAO = {"type": "object", "additionalProperties": False, "required": ["itens"], "properties": {"itens": {
    "type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["pergunta", "valor", "detalhe", "sei", "evidencia", "confianca", "decisao", "motivo"],
        "properties": {"pergunta": {"type": "string", "enum": [f"p{n}" for n in NUMS]},
                       **{k: v for k, v in _RESPOSTA["properties"].items() if k != "obs"},
                       "decisao": {"type": "string", "enum": DECISOES}, "motivo": {"type": "string"}}}}}}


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
            elif q.startswith("nao") or q.startswith("não"):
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


def confere(r: dict, texto_normal: str, seis: set[str]) -> bool:
    """A evidência está no pacote e os SEI citados existem no processo. Resposta vazia confere."""
    if not (r.get("valor") or "").strip() or r.get("confianca") == "sem_evidencia":
        return True
    ev = normal(r.get("evidencia") or "").strip("…. ")
    if not ev or ev not in texto_normal:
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


def itens_de_revisao(a: dict | None, b: dict | None, resp: dict, ok_a: dict, ok_b: dict) -> list[dict]:
    """Os itens de um processo que vão para revisão, com o motivo e se é reforçada."""
    itens = []
    for n in NUMS:
        if n in LIVRE:
            continue
        k = f"p{n}"
        ra, rb = (a or {}).get(k), (b or {}).get(k)
        motivos, reforcada = [], False
        if ra is None or rb is None:
            motivos.append("só uma leitura respondeu")
        elif concordam(n, ra["valor"], rb["valor"]) is False:
            motivos.append("leituras A e B discordam")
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
        if resp.get(f"p{n}_diverge") == "sim":
            motivos.append("o cruzamento já marcava divergência entre GAIJUL e SEI")
            reforcada = True
        if motivos:
            itens.append({"pergunta": k, "texto": TEXTO_PERGUNTA.get(n, ""), "motivo": "; ".join(dict.fromkeys(motivos)),
                          "reforcada": reforcada,
                          "leitura_a": None if ra is None else {**ra, "evidencia_confere": ok_a.get(k, True)},
                          "leitura_b": None if rb is None else {**rb, "evidencia_confere": ok_b.get(k, True)},
                          "referencia": {"valor": ref, "fonte": fonte,
                                         "contraprova_sei": next((resp[c] for c in resp if c.startswith(f"p{n}_sei_") and resp[c]), "")}
                          if ref else None})
    return itens


# ---------------------------------------------------------------- consolidação
COLUNAS_POR_PERGUNTA = ["valor", "detalhe", "fonte", "confianca", "sei", "evidencia", "referencia", "referencia_fonte",
                        "concorda_referencia", "revisao", "motivo"]
COLUNAS = ["processo", "processo_numeros", "rodada"] + [f"p{n}_{c}" for n in NUMS for c in COLUNAS_POR_PERGUNTA]


def consolidar(proc: dict, a: dict | None, b: dict | None, rev: dict | None, itens: list[dict], resp: dict,
               rodada: str) -> dict:
    linha = {"processo": proc["processo"], "processo_numeros": proc["processo_numeros"], "rodada": rodada}
    revisados = {i["pergunta"]: i for i in (rev or {}).get("itens", [])}
    pedidos = {i["pergunta"]: i for i in itens}
    for n in NUMS:
        k = f"p{n}"
        ra, rb = (a or {}).get(k), (b or {}).get(k)
        if k in revisados:
            r = revisados[k]
            fonte = "revisão reforçada (Opus)" if pedidos.get(k, {}).get("reforcada") else "revisão (Opus)"
        elif k in pedidos:      # foi pedida e não voltou: fica a leitura A, marcada
            r, fonte = ra or rb or {}, "leitura A (revisão pedida, sem resposta)"
        elif ra and rb:
            r = ra if ["alta", "media", "baixa", "sem_evidencia"].index(ra["confianca"]) <= \
                ["alta", "media", "baixa", "sem_evidencia"].index(rb["confianca"]) else rb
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
    return linha


# ---------------------------------------------------------------- lote
def cliente():
    import anthropic
    chave, ws = os.environ.get("ANTHROPIC_API_KEY"), os.environ.get("ANTHROPIC_WORKSPACE_ID")
    if not chave or not ws:
        raise SystemExit("faltam ANTHROPIC_API_KEY e ANTHROPIC_WORKSPACE_ID no ambiente (use scripts\\lote-caixa.ps1)")
    return anthropic.Anthropic(api_key=chave, default_headers={"anthropic-workspace-id": ws}, max_retries=5)


def _custo(modelo: str, uso: dict) -> float:
    entrada = uso.get("input_tokens", 0) + uso.get("cache_creation_input_tokens", 0) + uso.get("cache_read_input_tokens", 0)
    pe, ps = (PRECO_LONGO if entrada > 100_000 and modelo in PRECO_LONGO else PRECO)[modelo]
    return (entrada * pe + uso.get("output_tokens", 0) * ps) / 1e6


class Rodada:
    def __init__(self, pasta: Path, diario: Diario):
        self.pasta, self.diario = pasta, diario
        self.arq = pasta / "estado.json"
        self.estado = json.loads(self.arq.read_text(encoding="utf-8")) if self.arq.exists() else {"lotes": {}}
        self.custo = 0.0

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

    def executar(self, etapa: str, modelo: str, pedidos: dict[str, dict], etapa_idx: int, cli) -> dict[str, dict]:
        """Manda os pedidos que ainda não têm resultado, espera o lote e grava o que voltou.
        Repete para os que falharam, até TENTATIVAS lotes por etapa."""
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request
        feitos = self.resultados(etapa)
        lotes = self.estado["lotes"].setdefault(etapa, [])
        while True:
            faltam = {k: v for k, v in pedidos.items() if k not in feitos}
            pendente = next((l for l in lotes if not l.get("baixado")), None)
            if not faltam and not pendente:
                break
            if not pendente:
                if len(lotes) >= TENTATIVAS:
                    self.diario.diga(f"{etapa}: {len(faltam)} pedidos sem resposta depois de {TENTATIVAS} lotes", nivel="aviso",
                                     etapa=etapa_idx)
                    break
                lote = cli.messages.batches.create(requests=[
                    Request(custom_id=k, params=MessageCreateParamsNonStreaming(**v)) for k, v in faltam.items()])
                pendente = {"id": lote.id, "pedidos": len(faltam), "criado": f"{datetime.now():%Y-%m-%d %H:%M:%S}"}
                lotes.append(pendente)
                self.salvar()
                self.diario.diga(f"{etapa}: lote {lote.id} enviado com {len(faltam)} pedidos ({modelo})", etapa=etapa_idx)
            while True:
                b = cli.messages.batches.retrieve(pendente["id"])
                c = b.request_counts
                prontos = c.succeeded + c.errored + c.canceled + c.expired
                self.diario.andamento(f"{etapa}: {prontos} de {pendente['pedidos']} prontos ({c.succeeded} ok, {c.errored} com erro)",
                                      etapa=etapa_idx, feitos=prontos, total=pendente["pedidos"], sem_linha=b.processing_status != "ended")
                if b.processing_status == "ended":
                    break
                time.sleep(ESPERA)
            with (self.pasta / f"{etapa}.jsonl").open("a", encoding="utf-8") as f:
                for r in cli.messages.batches.results(pendente["id"]):
                    reg = {"id": r.custom_id, "lote": pendente["id"], "tipo": r.result.type, "ok": False}
                    if r.result.type == "succeeded":
                        msg = r.result.message
                        uso = msg.usage.model_dump() if msg.usage else {}
                        reg["uso"] = uso
                        reg["custo"] = _custo(modelo, uso)
                        self.custo += reg["custo"]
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
        return feitos


def _pedido(modelo: str, sistema: str, conteudo: str, schema: dict, effort: str) -> dict:
    return {"model": modelo, "max_tokens": MAX_TOKENS, "system": sistema,
            "messages": [{"role": "user", "content": conteudo}],
            "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}}}


def escolher(tabela: list[dict], resp: dict[str, dict], piloto: int | None) -> list[dict]:
    """Todos, ou o piloto: metade com divergência no cruzamento e metade sem, numa ordem estável."""
    if not piloto:
        return tabela
    chave = lambda p: hashlib.sha1(p["processo_numeros"].encode()).hexdigest()
    div = lambda p: any(v == "sim" for c, v in resp.get(p["processo_numeros"], {}).items() if c.endswith("_diverge"))
    com = sorted((p for p in tabela if div(p)), key=chave)[: piloto // 2]
    sem = sorted((p for p in tabela if not div(p)), key=chave)[: piloto - len(com)]
    return sorted(com + sem, key=lambda p: tabela.index(p))


def rodar(origem: str, pasta: str | None = None, piloto: int | None = None, nome: str | None = None) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    nome = nome or f"{'piloto' if piloto else 'caixa'}-{datetime.now():%Y-%m-%d-%H%M}"
    pasta_r = da_caixa / "modelo" / nome
    (pasta_r / "pacotes").mkdir(parents=True, exist_ok=True)
    diario = Diario("agamemnon", LOGS, tarefa=f"Respostas pelo modelo, caixa {origem}, rodada {nome} (sem ir ao SEI)",
                    unidade="processos", etapas=ETAPAS, destino=str(pasta_r), sem_sinal_apos=600,
                    config={"Leituras": f"{LEITOR} A (direta, médio) e B (inversa, alto)", "Revisão": f"{REVISOR}"})
    rod = Rodada(pasta_r, diario)
    try:
        cli = cliente()
        arq_t = _mais_recente(da_caixa, "tabela-processos-*.csv", "a tabela de processos")
        arq_r = _mais_recente(da_caixa, "respostas-*.csv", "as respostas sem modelo (rode antes agamemnon.respostas)")
        diario.inicio(f"lendo {arq_t.name} e {arq_r.name}", etapa=0)
        resp = {l["processo_numeros"]: l for l in csv.DictReader(arq_r.open(encoding="utf-8-sig"), delimiter=";")}
        tabela = list(ler_tabela(arq_t))
        if "processos" in rod.estado:
            escolhidos = [p for p in tabela if p["processo_numeros"] in set(rod.estado["processos"])]
        else:
            escolhidos = escolher(tabela, resp, piloto)
            rod.estado.update({"processos": [p["processo_numeros"] for p in escolhidos], "tabela": arq_t.name,
                               "respostas": arq_r.name, "criada": f"{datetime.now():%Y-%m-%d %H:%M}"})
            rod.salvar()
        total = len(escolhidos)
        docs = config.OMNIUS_DADOS / "documentos"
        sist_l = (config.AGENTE / "leitura.md").read_text(encoding="utf-8")
        sist_r = sist_l + "\n\n# Revisão\n\n" + (config.AGENTE / "revisao.md").read_text(encoding="utf-8")
        textos, pedidos = {}, {"a": {}, "b": {}}
        resumo_pac = {"inteiros": 0, "cortados": 0, "em_trechos": 0, "sem_texto": 0, "caracteres": 0}
        for i, p in enumerate(escolhidos, 1):
            k = p["processo_numeros"]
            for leitura, cfg in LEITURAS.items():
                texto, res = pacotes.montar(p, docs, cfg["ordem"])
                if leitura == "a":
                    textos[k] = texto
                    (pasta_r / "pacotes" / f"{k}.txt").write_text(texto, encoding="utf-8")
                    for c in resumo_pac:
                        resumo_pac[c] += res[c]
                pedidos[leitura][k] = _pedido(LEITOR, sist_l, texto, SCHEMA_LEITURA, cfg["effort"])
            diario.andamento(f"pacote de {p['processo']}", etapa=0, feitos=i, total=total, sem_linha=i != total)
        diario.diga(f"{total} pacotes: {_milhar(resumo_pac['inteiros'])} documentos inteiros, {_milhar(resumo_pac['cortados'])} "
                    f"cortados, {_milhar(resumo_pac['em_trechos'])} em trechos, {_milhar(resumo_pac['sem_texto'])} sem texto; "
                    f"~{resumo_pac['caracteres'] / 3.6 / 1e6:.2f} M tokens por leitura", etapa=0, nivel="ok")

        res = {}
        for leitura in LEITURAS:
            res[leitura] = {k: {**r, "resposta": por_pergunta(r["resposta"])}
                            for k, r in rod.executar(f"leitura-{leitura}", LEITOR, pedidos[leitura], 1, cli).items()}
        diario.diga(f"leituras: A {len(res['a'])} e B {len(res['b'])} de {total} · custo até aqui US$ {rod.custo:.2f}",
                    etapa=1, nivel="ok", contadores={"custo US$": round(rod.custo, 2)})

        itens, pedidos_r, ok = {}, {}, {"a": {}, "b": {}}
        for p in escolhidos:
            k = p["processo_numeros"]
            tn = normal(textos[k])
            seis = {re.sub(r"\D", "", d.get("sei") or "") for d in p["documentos"]} - {""}
            la, lb = (res["a"].get(k) or {}).get("resposta"), (res["b"].get(k) or {}).get("resposta")
            ok["a"][k] = {q: confere(r, tn, seis) for q, r in (la or {}).items()}
            ok["b"][k] = {q: confere(r, tn, seis) for q, r in (lb or {}).items()}
            itens[k] = itens_de_revisao(la, lb, resp.get(k, {}), ok["a"][k], ok["b"][k])
            if itens[k] and (la or lb):
                reforcada = any(i["reforcada"] for i in itens[k])
                corpo = (textos[k] + "\n\n== ITENS PARA REVISÃO\n"
                         + json.dumps([{c: v for c, v in i.items() if c != "texto"} | {"pergunta_texto": i["texto"]}
                                       for i in itens[k]], ensure_ascii=False, indent=1))
                pedidos_r[k] = _pedido(REVISOR, sist_r, corpo, SCHEMA_REVISAO, "high" if reforcada else "medium")
        n_itens = sum(len(v) for v in itens.values())
        n_ref = sum(i["reforcada"] for v in itens.values() for i in v)
        evid_falha = sum(not v for lado in ok.values() for proc in lado.values() for v in proc.values())
        diario.diga(f"revisão: {n_itens} itens em {len(pedidos_r)} processos ({n_ref} reforçados) · "
                    f"evidências que não conferem: {evid_falha}", etapa=2, nivel="ok")

        rev = rod.executar("revisao", REVISOR, pedidos_r, 3, cli) if pedidos_r else {}
        linhas = [consolidar(p, (res["a"].get(p["processo_numeros"]) or {}).get("resposta"),
                             (res["b"].get(p["processo_numeros"]) or {}).get("resposta"),
                             (rev.get(p["processo_numeros"]) or {}).get("resposta"), itens[p["processo_numeros"]],
                             resp.get(p["processo_numeros"], {}), nome) for p in escolhidos]
        arq = pasta_r / f"modelo-respostas-{nome}.csv"
        with arq.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUNAS, delimiter=";", quoting=csv.QUOTE_ALL)
            w.writeheader()
            w.writerows(linhas)
        resumo = resumir(linhas, itens, res, rev, total)
        resumo["custo_usd"] = round(sum(r.get("custo", 0) for e in ("leitura-a", "leitura-b", "revisao")
                                        for r in rod.resultados(e).values()), 4)
        (pasta_r / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")
        for n, q in resumo["perguntas"].items():
            diario.diga(f"p{n} {TEXTO_PERGUNTA.get(n, '')}: {q['respondidas']} respondidas · A=B {q['a_igual_b']} · "
                        f"revisadas {q['revisadas']} · concorda com a referência {q['concorda_ref']}/{q['com_ref']}"
                        + (f" · GAIJUL corrigido {q['corrige_gaijul']}" if q["corrige_gaijul"] else ""), etapa=4)
    except BaseException as e:
        diario.fim(f"interrompido: {type(e).__name__}: {str(e)[:200]}", ok=False)
        raise
    diario.fim(f"CONCLUÍDO: {total} processos · custo US$ {resumo['custo_usd']:.2f} · {arq}", etapa=4, feitos=total, total=total,
               contadores={"custo US$": resumo["custo_usd"]})
    return 0


def resumir(linhas: list[dict], itens: dict, res: dict, rev: dict, total: int) -> dict:
    perguntas = {}
    for n in NUMS:
        k = f"p{n}"
        iguais = sum(1 for p in linhas if (a := (res["a"].get(p["processo_numeros"]) or {}).get("resposta"))
                     and (b := (res["b"].get(p["processo_numeros"]) or {}).get("resposta"))
                     and concordam(n, a[k]["valor"], b[k]["valor"]))
        decisoes = [i["decisao"] for r in rev.values() for i in r.get("resposta", {}).get("itens", []) if i["pergunta"] == k]
        perguntas[n] = {"respondidas": sum(1 for l in linhas if l[f"{k}_valor"]),
                        "a_igual_b": iguais, "revisadas": sum(1 for v in itens.values() for i in v if i["pergunta"] == k),
                        "com_ref": sum(1 for l in linhas if l[f"{k}_concorda_referencia"]),
                        "concorda_ref": sum(1 for l in linhas if l[f"{k}_concorda_referencia"] == "sim"),
                        "corrige_gaijul": decisoes.count("corrige_gaijul"), "decisoes": {d: decisoes.count(d) for d in set(decisoes)}}
    return {"processos": total, "leituras": {k: len(v) for k, v in res.items()}, "revisoes": len(rev), "perguntas": perguntas}


def main(args: list[str]) -> int:
    if not args or "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    opc = {}
    for nome in ("--pasta", "--piloto", "--rodada"):
        if nome in args:
            i = args.index(nome)
            opc[nome], args = args[i + 1], args[:i] + args[i + 2:]
    todos = "--todos" in args
    args = [a for a in args if a != "--todos"]
    if not todos and "--piloto" not in opc and "--rodada" not in opc:
        raise SystemExit("diga --piloto N, --todos ou --rodada <nome> (para retomar)")
    return rodar(args[0], opc.get("--pasta"), int(opc["--piloto"]) if "--piloto" in opc else None, opc.get("--rodada"))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
