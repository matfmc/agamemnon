"""Árvores de todos os processos de uma caixa, a partir da lista já gravada (agamemnon.caixa).

    uv run python -m agamemnon.arvores "EI CT Itaituba"                 todos os processos da lista
    uv run python -m agamemnon.arvores "EI CT Itaituba" --limite 20     só os 20 primeiros (piloto)
    uv run python -m agamemnon.arvores "EI CT Itaituba" --paralelo 8    sessões do SEI ao mesmo tempo
    uv run python -m agamemnon.arvores "EI CT Itaituba" --caixa "EJUNI"  navega por outra caixa
    uv run python -m agamemnon.arvores "EI CT Itaituba" --sem-baixar    só reexporta, sem ir ao SEI
    uv run python -m agamemnon.arvores "EI CT Itaituba" --atualizar     baixa tudo de novo e diz o que mudou

O primeiro argumento é a caixa de ORIGEM da lista: de onde vieram os números. A navegação no
SEI é pela caixa padrão do Agamemnon (`config.CAIXA`, "Auto de Infração"), a não ser que
`--caixa` peça outra. Abrir os processos por outra caixa não mexe na fila da caixa de origem.

O Omnius abre cada processo e guarda a árvore (a lista de documentos; o conteúdo dos documentos
não é baixado). A rodada é retomável: o que já tem árvore não volta ao SEI. Depois o Agamemnon
exporta cada árvore em `<pasta>/agamemnon/<processo>/` e junta todos os documentos em
`<pasta>/agamemnon/caixas/<origem>/documentos-<data>.csv`. O documento que aparece na árvore
mas a caixa da consulta não pôde abrir sai marcado, na coluna `acesso`, como "NÃO OBTEVE ACESSO".
A coluna `coletado_em` diz quando a árvore veio do SEI.

Sem `--atualizar`, só os processos que ainda não têm árvore vão ao SEI. Com ele, todos são
baixados de novo. Nos dois casos a rodada compara cada árvore com a exportação anterior do
processo e grava `mudancas-arvores-<data-hora>.csv`: documentos novos, que saíram ou que mudaram.
"""
from __future__ import annotations

import csv
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from rich.console import Console

from . import config, omnius
from .arvore import COLUNAS, exportar, ler, linha_csv
from .mudancas import Mudancas, ler_csv
from .caixa import _milhar, _pasta
from .config import ESTADO, LOGS
from .diario import Diario
from .painel import abertura

ETAPAS = ["Baixar as árvores pelo Omnius", "Exportar cada árvore", "Juntar os documentos num CSV"]


def numeros_da_caixa(origem: str) -> tuple[Path, list[str]]:
    """A lista mais recente gravada para a caixa: (arquivo, números só com dígitos)."""
    arquivos = sorted((config.CAIXAS / _pasta(origem)).glob("processos-*.csv"))
    if not arquivos:
        raise SystemExit(f"não há lista da caixa {origem}: rode antes `python -m agamemnon.caixa \"{origem}\"`")
    with arquivos[-1].open(encoding="utf-8-sig", newline="") as f:
        return arquivos[-1], [l["processo_numeros"] for l in csv.DictReader(f, delimiter=";")]


def exportar_todas(numeros: list[str], origem: str, diario: Diario) -> tuple[int, int, Path, Mudancas]:
    """Exporta as árvores que o Omnius guardou, compara cada uma com a exportação anterior e
    junta os documentos num CSV só. Devolve (árvores exportadas, documentos, CSV, o que mudou)."""
    mudancas = Mudancas()
    brutos = config.OMNIUS_DADOS / "brutos" / "arvore"
    arq = config.CAIXAS / _pasta(origem) / f"documentos-{datetime.now():%Y-%m-%d}.csv"
    arq.parent.mkdir(parents=True, exist_ok=True)
    feitas = documentos = sem_acesso = 0
    with arq.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["processo", "processo_numeros", "tipo_processo", *COLUNAS],
                           delimiter=";", quoting=csv.QUOTE_ALL)
        w.writeheader()
        for i, numero in enumerate(numeros, 1):
            if not (brutos / f"{numero}.json.gz").exists():
                continue
            try:
                arv = ler(numero)
                antes = ler_csv(config.EXTRACAO / numero / "documentos.csv")   # antes de regravar
                exportar(arv)
            except Exception as e:   # uma árvore estranha não derruba as outras
                diario.diga(f"{numero}: não consegui exportar a árvore ({type(e).__name__}: {e})", nivel="erro")
                continue
            linhas = [linha_csv(d, arv.get("coletado_em")) for d in arv["documentos"]]
            mudancas.documentos(arv, antes, linhas)
            for l in linhas:
                w.writerow({"processo": arv["protocolo"], "processo_numeros": numero,
                            "tipo_processo": arv["tipo_processo"], **l})
            feitas += 1
            documentos += len(arv["documentos"])
            sem_acesso += sum(1 for d in arv["documentos"] if not d["acessivel"])
            diario.andamento(f"exportando {arv['protocolo']} · {len(arv['documentos'])} documentos",
                             etapa=1, feitos=i, total=len(numeros), sem_linha=bool(i % 100 and i != len(numeros)),
                             contadores={"documentos": documentos, "sem acesso": sem_acesso,
                                         "processos que mudaram": len(mudancas.processos)})
    return feitas, documentos, arq, mudancas


def rodar(origem: str, caixa: str, limite: int = 0, paralelo: int = 8, pasta: str | None = None,
          sem_baixar: bool = False, atualizar: bool = False) -> int:
    abertura(Console())
    print(f"CAIXA EM USO (navegação): {caixa}" + ("" if caixa == omnius.CAIXA else f"   (fora da padrão, que é {omnius.CAIXA})"))
    print(f"LISTA DE ORIGEM:          caixa {origem}\n")
    config.escolher_dados(pasta, seletor=True)
    arq_lista, numeros = numeros_da_caixa(origem)
    if limite:
        numeros = numeros[:limite]
    ESTADO.mkdir(parents=True, exist_ok=True)
    pedidos = ESTADO / f"arvores-{_pasta(origem)}.txt"
    pedidos.write_text("\n".join(numeros) + "\n", encoding="utf-8")

    diario = Diario("agamemnon", LOGS, tarefa=f"Árvores de {_milhar(len(numeros))} processos da caixa {origem}",
                    caixa=caixa, caixa_padrao=omnius.CAIXA, unidade="processos", etapas=ETAPAS,
                    destino=str(config.EXTRACAO), sem_sinal_apos=300)
    print(f"\nSALVANDO EM: {config.EXTRACAO}")
    print("AO VIVO:     http://127.0.0.1:8765  (painel Corrin, se estiver ligado)\n")
    try:
        if sem_baixar:
            diario.inicio(f"reexportando as árvores já baixadas de {_milhar(len(numeros))} processos, sem ir ao SEI", etapa=1)
            r = subprocess.CompletedProcess([], 0)
        else:
            diario.inicio(f"pedindo ao Omnius as árvores de {_milhar(len(numeros))} processos ({arq_lista.name}), "
                          f"{paralelo} sessões do SEI" + (", baixando tudo de novo" if atualizar else ""), etapa=0)
            # A saída do Omnius fica na janela: a caixa em uso, o login se precisar e a linha de andamento.
            r = subprocess.run(omnius.comando(caixa, "arvore", "--lista", str(pedidos), "--paralelo", str(paralelo),
                                              "--resumido", *(["--refazer", "ok"] if atualizar else [])),
                               cwd=omnius.OMNIUS_DIR, env=omnius.ambiente(diario))
        if r.returncode:
            diario.diga(f"o Omnius parou antes do fim (código {r.returncode}); exportando o que já veio", nivel="aviso")
        feitas, documentos, arq, mudancas = exportar_todas(numeros, origem, diario)
        arq_mudancas = mudancas.gravar(arq.parent, "arvores")
    except BaseException as e:   # inclusive Ctrl+C: a rodada não fica "rodando" para sempre no painel
        diario.fim(f"interrompido: {type(e).__name__}", ok=False)
        raise
    faltam = len(numeros) - feitas
    diario.diga(f"{_milhar(documentos)} documentos de {_milhar(feitas)} processos em {arq}", etapa=2,
                contadores={"documentos": documentos, "sem árvore": faltam, "processos que mudaram": len(mudancas.processos)})
    diario.diga("O QUE MUDOU: " + mudancas.resumo() + (f" · detalhe em {arq_mudancas}" if arq_mudancas else ""),
                nivel="aviso" if arq_mudancas else "info", etapa=2)
    diario.fim(f"{'CONCLUÍDO' if not r.returncode else 'PAROU'}: {_milhar(feitas)} de {_milhar(len(numeros))} árvores"
               + (f"; {_milhar(faltam)} sem árvore (não encontrados ou com erro)" if faltam else ""),
               ok=not r.returncode, etapa=2, feitos=feitas, total=len(numeros))
    return 1 if r.returncode else 0


def main(args: list[str]) -> int:
    if not args or "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    sem_baixar, atualizar = "--sem-baixar" in args, "--atualizar" in args
    args = [a for a in args if a not in ("--sem-baixar", "--atualizar")]
    opcoes = {"--limite": "0", "--paralelo": "8", "--caixa": omnius.CAIXA, "--pasta": None}
    for nome in opcoes:
        if nome in args:
            i = args.index(nome)
            opcoes[nome], args = args[i + 1], args[:i] + args[i + 2:]
    return rodar(args[0], opcoes["--caixa"], int(opcoes["--limite"]), int(opcoes["--paralelo"]), opcoes["--pasta"],
                 sem_baixar, atualizar)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
