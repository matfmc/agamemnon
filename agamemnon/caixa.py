"""Lista dos processos abertos numa caixa do SEI, em CSV. Não abre processo nenhum.

    uv run python -m agamemnon.caixa "EI CT Itaituba"                  lista a caixa
    uv run python -m agamemnon.caixa "EI CT Itaituba" --esperado 1983  e confere a contagem
    uv run python -m agamemnon.caixa                                   caixa padrão (config.CAIXA)

Quem vai ao SEI é o Omnius (`omnius --unidade <caixa> caixa --eventos`): ele entra, troca
para a caixa e percorre as páginas da tela de Controle de Processos, com a sessão travada
nessa tela. O Agamemnon mostra o andamento no painel, confere o total com o que o SEI
declara e grava `<EXTRACAO>/caixas/<caixa>/processos-<data>.csv`, com duas colunas: o
número com a máscara e só os dígitos. Tudo é texto: o CSV vai com aspas em todos os campos
e, ao lado, sai um `.xlsx` com as células em formato de texto, porque o Excel, ao abrir um
CSV, troca os 17 dígitos por notação científica e come o zero da frente. Se já havia uma
lista da caixa, a rodada diz quantos processos entraram e quantos saíram.

Para rodar numa janela própria, com o painel: `scripts/listar-caixa.ps1`.
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from rich.console import Console
from rich.live import Live

from . import omnius
from .config import CAIXAS, LOGS
from .painel import Painel, abertura


def _pasta(caixa: str) -> str:
    return "".join("_" if c in '<>:"/\\|?*' else c for c in caixa).strip()


def gravar_csv(processos: list[dict], arquivo: Path) -> None:
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with arquivo.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";", quoting=csv.QUOTE_ALL)
        w.writerows(_linhas(processos))
    planilha = Workbook()
    aba = planilha.active
    aba.title = "processos"
    for linha in _linhas(processos):
        aba.append(linha)
        for celula in aba[aba.max_row]:
            celula.number_format = "@"  # texto
    aba.column_dimensions["A"].width = aba.column_dimensions["B"].width = 24
    planilha.save(arquivo.with_suffix(".xlsx"))


def _linhas(processos: list[dict]) -> list[list[str]]:
    return [["processo", "processo_numeros"]] + [
        [p["numero"], "".join(c for c in p["numero"] if c.isdigit())] for p in processos]


def anterior(destino: Path) -> tuple[Path, set[str]] | None:
    """A lista mais recente já gravada para a caixa (pode ser a de hoje, que será regravada)."""
    arquivos = sorted(destino.glob("processos-*.csv"))
    if not arquivos:
        return None
    with arquivos[-1].open(encoding="utf-8-sig", newline="") as f:
        return arquivos[-1], {l[0] for l in list(csv.reader(f, delimiter=";"))[1:]}


def listar(caixa: str, esperado: int | None = None) -> int:
    agora = datetime.now()
    destino = CAIXAS / _pasta(caixa)
    arq_csv = destino / f"processos-{agora:%Y-%m-%d}.csv"
    LOGS.mkdir(parents=True, exist_ok=True)
    arq_log = LOGS / f"caixa-{_pasta(caixa)}-{agora:%Y-%m-%d-%H%M%S}.log"
    console = Console()
    painel = Painel(caixa=caixa, caixa_padrao=omnius.CAIXA, destino=destino, log=arq_log)

    with arq_log.open("w", encoding="utf-8") as log:
        def anotar(texto: str) -> None:
            log.write(f"{datetime.now():%H:%M:%S} {texto}\n")
            log.flush()

        anotar(f"caixa em uso: {caixa} (padrão: {omnius.CAIXA}); destino: {arq_csv}")
        abertura(console)
        # A saída de erro do Omnius fica na janela: é onde ele mostra a caixa em uso e
        # pede o login a quem supervisiona, quando o .env dele não tem usuário e senha.
        proc = subprocess.Popen(omnius.comando(caixa, "caixa", "--eventos"), cwd=omnius.OMNIUS_DIR,
                                env=omnius.ambiente(), stdout=subprocess.PIPE, text=True, encoding="utf-8")
        fim: dict | None = None
        mudanca = ""
        live: Live | None = None
        try:
            for linha in proc.stdout:
                try:
                    ev = json.loads(linha)
                except ValueError:
                    anotar(f"omnius: {linha.rstrip()}")
                    continue
                tipo = ev.get("evento")
                if tipo == "login":
                    anotar(f"entrando no SEI ({ev.get('url')})")
                elif tipo == "sessao_ok":
                    anotar(f"sessão aberta na caixa {ev.get('unidade')}")
                    painel.etapa, painel.inicio_lista = 2, time.monotonic()
                    console.clear()
                    live = Live(painel, console=console, refresh_per_second=8)
                    live.start()
                elif tipo == "pagina":
                    painel.pagina, painel.paginas = ev["pagina"], ev["paginas"]
                    painel.lidos, painel.total = ev["lidos"], ev["total"]
                    painel.ultimos.extend(ev.get("novos") or [])
                    anotar(f"página {ev['pagina']}/{ev['paginas']}: {ev['na_pagina']} processos, "
                           f"{ev['lidos']} de {ev['total']} lidos, {ev['ms']} ms")
                elif tipo == "erro":
                    painel.erros += 1
                    painel.resultado = ev.get("mensagem") or "erro no Omnius"
                    anotar(f"ERRO: {painel.resultado}")
                elif tipo == "fim":
                    fim = ev
            codigo = proc.wait()

            if fim is None or codigo not in (0, 2):
                painel.resultado = painel.resultado or f"o Omnius terminou sem a lista (código {codigo})"
            else:
                painel.etapa = 3
                problema = None
                if not fim["confere"]:
                    problema = (f"não confere: o SEI declara {fim['total']} e a leitura achou {fim['lidos']}. "
                                f"A caixa pode ter mudado durante a leitura; rode de novo")
                elif esperado is not None and fim["lidos"] != esperado:
                    problema = f"a caixa tem {fim['lidos']} processos, e o esperado era {esperado}"
                if problema:
                    painel.erros += 1
                    painel.resultado = problema
                else:
                    painel.etapa = 4
                    lista = json.loads(Path(fim["lista"]).read_text(encoding="utf-8"))
                    antes = anterior(destino)
                    gravar_csv(lista["processos"], arq_csv)
                    if antes:
                        agora_set = {p["numero"] for p in lista["processos"]}
                        mudanca = (f"desde {antes[0].name}: {len(agora_set - antes[1])} entraram, "
                                   f"{len(antes[1] - agora_set)} saíram")
                        anotar(mudanca)
                    painel.csv, painel.resultado = arq_csv, "ok"
                    anotar(f"CSV gravado: {arq_csv} ({len(lista['processos'])} processos)")
                    anotar(f"lista do Omnius: {fim['lista']}; bruto: {fim['bruto']}")
            painel.fim = time.monotonic()
            anotar(f"resultado: {painel.resultado}; {painel.lidos} de {painel.total} lidos; "
                   f"{painel.fim - painel.inicio:.0f} s")
        finally:
            if live is not None:
                live.stop()
            else:
                console.print(painel)
            if mudanca:
                console.print(f"  [bold]{mudanca}[/bold]")
    return 0 if painel.resultado == "ok" else 1


def main(args: list[str]) -> int:
    if "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    esperado = None
    if "--esperado" in args:
        i = args.index("--esperado")
        esperado = int(args[i + 1])
        args = args[:i] + args[i + 2:]
    caixa = args[0] if args else omnius.CAIXA
    return listar(caixa, esperado)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
