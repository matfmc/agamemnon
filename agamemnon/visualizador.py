"""Página local para ver a tabela de processos: a lista em cima e, ao clicar, o processo.

    uv run python -m agamemnon.visualizador "EI CT Itaituba"
    uv run python -m agamemnon.visualizador "EI CT Itaituba" --abrir    gera e abre no navegador

Não vai ao SEI. Lê a `tabela-processos-*.csv` mais recente da caixa (rode antes
`agamemnon.tabela`) e grava em `<pasta>/agamemnon/caixas/<caixa>/visualizador/`:

    index.html        a página (cópia de `agamemnon/visualizador.html`, sem dado nenhum)
    processos.js      as colunas simples de todos os processos
    p/<processo>.js   documentos, andamentos e contagens de um processo, lidos ao clicar

Abre com dois cliques no `index.html`, sem servidor: por isso os dados vão em `.js`, que a
página carrega do disco (um `fetch` de arquivo local o navegador recusa). É só leitura. Tem os
mesmos dados pessoais da tabela e fica só na pasta de salvamento.
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from . import config
from .caixa import _milhar, _pasta
from .config import LOGS
from .diario import Diario
from .tabela import EM_JSON, _mais_recente

ETAPAS = ["Ler a tabela de processos", "Gravar um arquivo por processo", "Gravar a página"]
PAGINA = Path(__file__).with_name("visualizador.html")


def _js(chamada: str, dados, fecho: str) -> str:
    return chamada + json.dumps(dados, ensure_ascii=False, separators=(",", ":")) + fecho + "\n"


def gerar(linhas: list[dict], destino: Path, origem: str, tabela: str, ao_gravar=None) -> Path:
    """Grava a página e os dados em `destino`. `linhas` são as da tabela, com o JSON já lido."""
    por_processo = destino / "p"
    por_processo.mkdir(parents=True, exist_ok=True)
    nomes = set()
    for i, l in enumerate(linhas, 1):
        nome = f"{l['processo_numeros']}.js"
        nomes.add(nome)
        (por_processo / nome).write_text(_js("AGAMEMNON_PROCESSO(", l, ");"), encoding="utf-8")
        if ao_gravar:
            ao_gravar(i, l)
    for velho in por_processo.glob("*.js"):   # processo que saiu da caixa não fica para trás
        if velho.name not in nomes:
            velho.unlink()
    resumo = {"caixa": origem, "gerado_em": f"{datetime.now():%Y-%m-%d %H:%M}", "tabela": tabela,
              "processos": [{k: v for k, v in l.items() if k not in EM_JSON} for l in linhas]}
    (destino / "processos.js").write_text(_js("window.AGAMEMNON=", resumo, ";"), encoding="utf-8")
    shutil.copyfile(PAGINA, destino / "index.html")
    return destino / "index.html"


def ler_tabela(arquivo: Path) -> list[dict]:
    csv.field_size_limit(10 ** 9)
    with arquivo.open(encoding="utf-8-sig", newline="") as f:
        return [{**l, **{c: json.loads(l[c]) for c in EM_JSON}} for l in csv.DictReader(f, delimiter=";")]


def rodar(origem: str, pasta: str | None = None, abrir: bool = False) -> int:
    config.escolher_dados(pasta)
    da_caixa = config.CAIXAS / _pasta(origem)
    destino = da_caixa / "visualizador"
    diario = Diario("agamemnon", LOGS, tarefa=f"Visualizador dos processos da caixa {origem} (sem ir ao SEI)",
                    unidade="processos", etapas=ETAPAS, destino=str(destino))
    try:
        arq = _mais_recente(da_caixa, "tabela-processos-*.csv", "a tabela de processos (rode antes agamemnon.tabela)")
        diario.inicio(f"lendo {arq.name}", etapa=0)
        linhas = ler_tabela(arq)
        pagina = gerar(linhas, destino, origem, arq.name, lambda i, l: diario.andamento(
            f"gravando {l['processo']}", etapa=1, feitos=i, total=len(linhas), sem_linha=bool(i % 200 and i != len(linhas))))
    except BaseException as e:
        diario.fim(f"interrompido: {type(e).__name__}", ok=False)
        raise
    diario.fim(f"CONCLUÍDO: {_milhar(len(linhas))} processos; abra {pagina}", etapa=2, feitos=len(linhas), total=len(linhas))
    if abrir:
        webbrowser.open(pagina.as_uri())
    return 0


def main(args: list[str]) -> int:
    if not args or "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    abrir = "--abrir" in args
    args = [a for a in args if a != "--abrir"]
    pasta = None
    if "--pasta" in args:
        i = args.index("--pasta")
        pasta, args = args[i + 1], args[:i] + args[i + 2:]
    return rodar(args[0], pasta, abrir)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
