"""Revisão da prescrição pela API (paga por token), uma chamada por processo, para comparar modelos.

    uv run python -m agamemnon.prescricao_api "EI CT Itaituba" --piloto-de lote1-2026-12-03 lote2-2026-12-03 --n 20
    uv run python -m agamemnon.prescricao_api "EI CT Itaituba" --rodada <nome>            # retoma

Usa o mesmo prompt e o mesmo schema de `agamemnon.prescricao_revisao` e os **mesmos pacotes** que o
Sonnet leu pela assinatura (`revisao-<rodada>/pacotes/`), para a comparação ser justa. O schema vai
no prompt (a saída estruturada recusou o tamanho), validado aqui com uma correção, e o prompt do
sistema em cache. Uma chamada direta por processo (sem Batch, decisão de 04/12/2026), `--paralelo` ao mesmo
tempo; o que já tem resposta não vai de novo. Custo pelo preço da chamada direta (`PRECO_DIRETO`).

`--piloto-de`: escolhe `--n` processos já respondidos pelo Sonnet nessas rodadas, variados (prescritos,
indeterminados, sem auto, com divergência e comuns), grava em `revisao-api-<modelo>-<data>/` e, no
fim, compara com o Sonnet (`comparacao.csv`). Precisa de ANTHROPIC_API_KEY e ANTHROPIC_WORKSPACE_ID
(scripts\\prescricao-api.ps1 lê do 1Password).
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import config
from .caixa import _pasta
from .config import LOGS
from .diario import Diario
from .lote import cliente
from .prescricao_revisao import PROMPT, SCHEMA, _digitos, conferir

MODELOS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5"}
MAX_TOKENS = 48_000
PARALELO = 8
# A saída estruturada da API recusa este schema ("compiled grammar is too large", 04/12/2026): ele vai no
# prompt, a resposta é validada aqui e, se vier fora do schema, o pedido volta com os erros apontados.
INSTRUCAO_JSON = ("\n\n## Formato da resposta\n\nResponda **somente** com um objeto JSON válido, sem texto antes ou "
                  "depois e sem bloco de código, que siga exatamente este JSON Schema (todos os campos obrigatórios, "
                  "nenhum campo a mais, valores de enum exatamente como escritos):\n\n")
# US$ por milhão de tokens, chamada direta (sem o desconto do Batch): entrada, saída, leitura de cache.
# Haiku 5.5 acima de 100 mil tokens de entrada: 5 vezes mais.
PRECO_DIRETO = {"claude-haiku-5-5": (0.10, 0.50, 0.01), "claude-sonnet-5-5": (2.00, 10.00, 0.10)}


def custo_direto(modelo: str, u: dict) -> float:
    pe, ps, pc = PRECO_DIRETO[modelo]
    total = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
    k = 5 if modelo == "claude-haiku-5-5" and total > 100_000 else 1
    return k * (u.get("input_tokens", 0) * pe + u.get("cache_creation_input_tokens", 0) * pe * 1.25
                + u.get("cache_read_input_tokens", 0) * pc + u.get("output_tokens", 0) * ps) / 1e6


def _json(texto: str) -> dict:
    t = texto.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    return json.loads(t[t.index("{"):t.rindex("}") + 1])


def chamar_direto(cli, pedido: dict, validador) -> dict:
    """Uma chamada por processo, em streaming (saída longa). Resposta fora do schema volta ao modelo com os
    erros, uma vez; erro de rede, limite ou sobrecarga tenta de novo, até 3 vezes. O uso soma tudo."""
    import anthropic
    pedido = copy.deepcopy(pedido)
    uso_total: dict = {"custo": 0.0}   # o preço vale por chamada (o degrau dos 100 mil do Haiku também)
    erro = ""
    corrigiu = False
    for tentativa in range(4):
        try:
            with cli.messages.stream(**pedido) as st:
                msg = st.get_final_message()
        except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError) as e:
            erro = f"{type(e).__name__}: {e}"[:300]
            time.sleep(30 * (tentativa + 1))
            continue
        except anthropic.APIStatusError as e:
            return {"ok": False, "erro": f"{e.status_code}: {e.message}"[:300], "uso": uso_total}
        u = msg.usage.model_dump() if msg.usage else {}
        uso_total["custo"] += custo_direto(pedido["model"], u)
        for k, v in u.items():
            if isinstance(v, int):
                uso_total[k] = uso_total.get(k, 0) + v
        texto = "".join(x.text for x in msg.content if x.type == "text")
        if msg.stop_reason not in ("end_turn", "stop_sequence") or not texto:
            blocos = [(x.type, len(getattr(x, "text", "") or getattr(x, "thinking", "") or "")) for x in msg.content]
            return {"ok": False, "erro": f"parou por {msg.stop_reason}", "uso": uso_total,
                    "bruto": {"blocos": blocos, "inicio": texto[:3000], "fim": texto[-3000:]}}
        try:
            resp = _json(texto)
            problemas = [f"{'/'.join(map(str, e.path))}: {e.message}" for e in validador.iter_errors(resp)]
        except ValueError as e:
            resp, problemas = None, [f"JSON inválido: {e}"]
        if not problemas:
            return {"ok": True, "resposta": resp, "uso": uso_total, "corrigido": corrigiu}
        if corrigiu:
            return {"ok": False, "erro": "fora do schema depois da correção: " + "; ".join(problemas[:5]), "uso": uso_total}
        corrigiu = True
        pedido["messages"] = pedido["messages"] + [
            {"role": "assistant", "content": texto},
            {"role": "user", "content": "A resposta não segue o schema. Corrija estes pontos e responda de novo só com o "
                                        "JSON completo:\n- " + "\n- ".join(problemas[:20])}]
    return {"ok": False, "erro": erro or "sem resposta", "uso": uso_total}


def schema_expandido() -> dict:
    s = json.loads(SCHEMA.read_text(encoding="utf-8"))
    defs = s.pop("$defs", {})

    def troca(n):
        if isinstance(n, dict):
            if "$ref" in n:
                return troca(copy.deepcopy(defs[n["$ref"].split("/")[-1]]))
            return {k: troca(v) for k, v in n.items()}
        if isinstance(n, list):
            return [troca(x) for x in n]
        return n
    return troca(s)


def escolher_piloto(destinos: list[Path], n: int) -> list[tuple[str, Path]]:
    """Variados: prescritos, indeterminados, sem auto, com divergência confirmada, comuns."""
    todos = []
    for d in destinos:
        for f in sorted((d / "respostas").glob("*.json")):
            r = json.loads(f.read_text(encoding="utf-8"))
            if r.get("schema_ok") and (d / "pacotes" / f"{f.stem}.txt").exists():
                todos.append((r, d))
    grupos = {
        "prescrito": lambda x: "prescrito" in (x["intercorrente"]["situacao"], x["propriamente_dita"]["situacao"]),
        "indeterminado": lambda x: "indeterminado" in (x["intercorrente"]["situacao"], x["propriamente_dita"]["situacao"]),
        "sem auto": lambda x: x["tipo_caso"] != "auto de infração",
        "divergência": lambda x: any(d["confirmada"] for d in x["divergencias_planilha"]),
        "comum": lambda x: True,
    }
    cotas = {"prescrito": 5, "indeterminado": 3, "sem auto": 3, "divergência": 3, "comum": 6}
    escolha, vistos = [], set()
    for g, f in grupos.items():
        cota = max(1, round(cotas[g] * n / 20))
        for r, d in todos:   # pega espalhado, não só os primeiros
            if g == "comum" and d != destinos[-1]:
                continue        # os comuns vêm da última rodada (o lote 2, onde o modelo barato seria usado)
            if cota and r["processo"] not in vistos and f(r["resposta"]) and len(escolha) < n:
                if int(_digitos(r["processo"])) % 3 == 0 or g in ("indeterminado", "sem auto"):
                    escolha.append((r["processo"], d))
                    vistos.add(r["processo"])
                    cota -= 1
    for r, d in todos:
        if len(escolha) >= n:
            break
        if r["processo"] not in vistos:
            escolha.append((r["processo"], d))
            vistos.add(r["processo"])
    return escolha


def comparar(destino: Path, origem: dict[str, Path]) -> list[dict]:
    linhas = []
    for f in sorted((destino / "respostas").glob("*.json")):
        h = json.loads(f.read_text(encoding="utf-8"))
        s = json.loads((origem[h["processo"]] / "respostas" / f.name).read_text(encoding="utf-8"))
        a, b = s["resposta"], h["resposta"]
        linhas.append({
            "processo": h["processo"],
            "tipo_caso_sonnet": a["tipo_caso"], "tipo_caso_haiku": b["tipo_caso"],
            "inter_sonnet": a["intercorrente"]["situacao"], "inter_haiku": b["intercorrente"]["situacao"],
            "inter_data_sonnet": a["intercorrente"]["data_consumacao"], "inter_data_haiku": b["intercorrente"]["data_consumacao"],
            "quinq_sonnet": a["propriamente_dita"]["situacao"], "quinq_haiku": b["propriamente_dita"]["situacao"],
            "quinq_data_sonnet": a["propriamente_dita"]["data_consumacao"], "quinq_data_haiku": b["propriamente_dita"]["data_consumacao"],
            "prazo_sonnet": f"{a['prazo']['anos_min']}-{a['prazo']['anos_max']}", "prazo_haiku": f"{b['prazo']['anos_min']}-{b['prazo']['anos_max']}",
            "lavratura_sonnet": a["auto"]["data_lavratura"], "lavratura_haiku": b["auto"]["data_lavratura"],
            "julg1_data_sonnet": a["julgamentos"]["primeira"]["data"], "julg1_data_haiku": b["julgamentos"]["primeira"]["data"],
            "marcos_sonnet": len(a["marcos"]), "marcos_haiku": len(b["marcos"]),
            "div_conf_sonnet": sum(d["confirmada"] for d in a["divergencias_planilha"]),
            "div_conf_haiku": sum(d["confirmada"] for d in b["divergencias_planilha"]),
            "confianca_sonnet": a["confianca"], "confianca_haiku": b["confianca"],
            "conta_bate_haiku": ",".join(f"{k}={v}" for k, v in (h.get("conferencia") or {}).items() if k.endswith("_bate")),
            "custo_haiku_usd": round(h["uso"].get("custo_usd") or 0, 4),
            "entrada_haiku": h["uso"]["entrada"], "saida_haiku": h["uso"]["saida"],
        })
    if linhas:
        with (destino / "comparacao.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(linhas[0]), delimiter=";")
            w.writeheader()
            w.writerows(linhas)
    return linhas


def rodar(origem: str, modelo: str, rodada: str | None, piloto_de: list[str] | None, n: int, effort: str,
          pasta: str | None, paralelo: int = PARALELO, so: list[str] | None = None) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    nome = rodada or f"api-{modelo}-{datetime.now():%Y-%m-%d-%H%M}"
    destino = da_caixa / "prescricao" / f"revisao-{nome}"
    (destino / "respostas").mkdir(parents=True, exist_ok=True)
    diario = Diario("agamemnon", LOGS, tarefa=f"Revisão da prescrição pela API (chamada direta) ({modelo}) · caixa {origem}",
                    unidade="processos", etapas=["Escolher e montar pedidos", "Batch API", "Gravar e comparar"],
                    destino=str(destino), config={"Modelo": MODELOS[modelo], "Effort": effort})
    lista_arq = destino / "lista.json"
    if lista_arq.exists():
        lista = json.loads(lista_arq.read_text(encoding="utf-8"))
    else:
        if not piloto_de:
            raise SystemExit("rodada nova precisa de --piloto-de")
        dests = [da_caixa / "prescricao" / f"revisao-{r}" for r in piloto_de]
        lista = {p: str(d) for p, d in escolher_piloto(dests, n)}
        lista_arq.write_text(json.dumps(lista, ensure_ascii=False, indent=1), encoding="utf-8")
    origem_de = {p: Path(d) for p, d in lista.items()}
    diario.inicio(f"{len(lista)} processos para o {MODELOS[modelo]} pela API (chamada direta)", etapa=0)
    sistema = PROMPT.read_text(encoding="utf-8")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))   # vai no prompt (ver INSTRUCAO_JSON)
    pedidos = {}
    for p, d in origem_de.items():
        texto = (d / "pacotes" / f"{_digitos(p)}.txt").read_text(encoding="utf-8")
        pedidos[_digitos(p)] = {"model": MODELOS[modelo], "max_tokens": MAX_TOKENS,
                                "system": [{"type": "text", "text": sistema + INSTRUCAO_JSON + json.dumps(schema, ensure_ascii=False),
                                            "cache_control": {"type": "ephemeral"}}],
                                "messages": [{"role": "user", "content": texto}],
                                "output_config": {"effort": effort}}
    from jsonschema import Draft202012Validator
    validador = Draft202012Validator(schema)
    cli = cliente()
    ja = {f.stem for f in (destino / "respostas").glob("*.json")}
    faltam = {k: v for k, v in pedidos.items() if k not in ja and (not so or k in so)}
    diario.diga(f"{len(faltam)} chamadas diretas à API, {paralelo} em paralelo", etapa=1)
    feitos, n_ok = {}, 0
    with ThreadPoolExecutor(max_workers=paralelo) as ex:
        for k, reg in zip(faltam, ex.map(lambda v: chamar_direto(cli, v, validador), faltam.values())):
            reg["custo"] = (reg.get("uso") or {}).get("custo", 0.0)
            if reg["ok"]:
                feitos[k] = reg
                n_ok += 1
            else:
                with (destino / "erros.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"id": k, **{x: reg[x] for x in ("erro", "custo")}}, ensure_ascii=False) + "\n")
                if reg.get("bruto"):
                    (destino / "brutos").mkdir(exist_ok=True)
                    (destino / "brutos" / f"{k}.json").write_text(json.dumps(reg["bruto"], ensure_ascii=False, indent=1), encoding="utf-8")
                diario.diga(f"{k}: {reg['erro']}", nivel="aviso", etapa=1)
            diario.andamento(f"{n_ok} com resposta", etapa=1, feitos=len(feitos), total=len(faltam))
    por_id = {_digitos(p): p for p in lista}
    custo = 0.0
    for k, reg in feitos.items():
        p = por_id[k]
        resp = reg["resposta"]
        problemas = [f"{'/'.join(map(str, e.path))}: {e.message}" for e in validador.iter_errors(resp)]
        u = reg.get("uso") or {}
        entrada = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        custo += reg.get("custo", 0)
        (destino / "respostas" / f"{k}.json").write_text(json.dumps({
            "processo": p, "motivos": ["piloto pela API (chamada direta)"], "uso": {"custo_usd": reg.get("custo", 0), "entrada": entrada,
            "saida": u.get("output_tokens", 0), "via": "API direta", "corrigido": reg.get("corrigido", False)}, "schema_ok": not problemas,
            "problemas_schema": problemas[:10], "resposta": resp, "conferencia": conferir(resp) if not problemas else {},
            "rodada": nome, "gravado_em": datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False, indent=1),
            encoding="utf-8")
    linhas = comparar(destino, origem_de)
    diario.fim(f"{len(feitos)} de {len(lista)} com resposta · US$ {custo:.2f} (API direta) · "
               f"comparação em {destino / 'comparacao.csv'}", feitos=len(feitos), total=len(lista))
    print(f"comparados: {len(linhas)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("origem")
    ap.add_argument("--modelo", choices=list(MODELOS), default="haiku")
    ap.add_argument("--rodada")
    ap.add_argument("--piloto-de", nargs="*")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--pasta")
    ap.add_argument("--paralelo", type=int, default=PARALELO)
    ap.add_argument("--so", nargs="*", help="só estes processos (só dígitos)")
    ap.add_argument("--max-tokens", type=int)
    ap.add_argument("--cancelar-lote", help="cancela um lote da Batch API e sai")
    a = ap.parse_args(argv)
    if a.cancelar_lote:
        b = cliente().messages.batches.cancel(a.cancelar_lote)
        print(f"lote {b.id}: {b.processing_status} · {b.request_counts}")
        return 0
    if a.max_tokens:
        global MAX_TOKENS
        MAX_TOKENS = a.max_tokens
    return rodar(a.origem, a.modelo, a.rodada, a.piloto_de, a.n, a.effort, a.pasta, a.paralelo, a.so)


if __name__ == "__main__":
    sys.exit(main())
