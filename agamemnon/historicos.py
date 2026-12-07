"""Histórico (andamentos) de todos os processos de uma caixa, a partir da lista já gravada.

    uv run python -m agamemnon.historicos "EI CT Itaituba"                todos os processos da lista
    uv run python -m agamemnon.historicos "EI CT Itaituba" --limite 20    só os 20 primeiros (piloto)
    uv run python -m agamemnon.historicos "EI CT Itaituba" --sem-baixar   só reexporta, sem ir ao SEI
    uv run python -m agamemnon.historicos "EI CT Itaituba" --atualizar    baixa tudo de novo e diz o que mudou

Funciona como `agamemnon.arvores`: o primeiro argumento é a caixa de ORIGEM da lista, e a
navegação é pela caixa padrão do Agamemnon ("Auto de Infração"), a não ser que `--caixa` peça
outra. O Omnius abre cada processo e guarda o histórico completo ("Consultar Andamento"); a
rodada é retomável. Depois o Agamemnon grava `<pasta>/agamemnon/<processo>/historico.csv` e
junta tudo em `<pasta>/agamemnon/caixas/<origem>/historico-<data>.csv`. A coluna `coletado_em`
diz quando o histórico veio do SEI.

Sem `--atualizar`, só os processos que ainda não têm histórico vão ao SEI. Com ele, todos são
baixados de novo. Nos dois casos a rodada compara cada histórico com a exportação anterior do
processo e grava `mudancas-historicos-<data-hora>.csv` com os andamentos novos.

O histórico tem dado pessoal: o CPF e o nome do servidor de cada andamento, e nomes e e-mails
de pessoas de fora nas descrições. Tudo é guardado, e por isso fica só na pasta de salvamento.
"""
from __future__ import annotations

import csv
import gzip
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from rich.console import Console

from . import config, omnius
from .arvores import numeros_da_caixa
from .caixa import _milhar, _pasta
from .config import ESTADO, LOGS
from .diario import Diario
from .mudancas import Mudancas, ler_csv
from .painel import abertura
from .omnius import mascara

ETAPAS = ["Baixar os históricos pelo Omnius", "Exportar cada histórico", "Juntar os andamentos num CSV"]
COLUNAS = ["ordem", "data_hora", "unidade", "unidade_nome", "usuario_cpf", "usuario_nome", "descricao",
           "coletado_em"]


def _linhas(dados: dict) -> list[dict]:
    # O SEI lista do mais novo para o mais antigo; a ordem 0 é o primeiro andamento do processo.
    andamentos = list(reversed(dados["andamentos"]))
    return [{"ordem": i, "data_hora": a["data_hora"], "unidade": a["unidade"], "unidade_nome": a["unidade_nome"],
             "usuario_cpf": a["usuario"], "usuario_nome": a["usuario_nome"], "descricao": a["descricao"],
             "coletado_em": dados.get("coletado_em")}
            for i, a in enumerate(andamentos)]


def exportar_todos(numeros: list[str], origem: str, diario: Diario) -> tuple[int, int, Path, Mudancas]:
    brutos = config.OMNIUS_DADOS / "brutos" / "historico"
    arq = config.CAIXAS / _pasta(origem) / f"historico-{datetime.now():%Y-%m-%d}.csv"
    arq.parent.mkdir(parents=True, exist_ok=True)
    feitos = total = 0
    mudancas = Mudancas()
    with arq.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["processo", "processo_numeros", *COLUNAS], delimiter=";", quoting=csv.QUOTE_ALL)
        w.writeheader()
        for i, numero in enumerate(numeros, 1):
            bruto = brutos / f"{numero}.json.gz"
            if not bruto.exists():
                continue
            try:
                with gzip.open(bruto, "rt", encoding="utf-8") as g:
                    linhas = _linhas(json.load(g))
            except Exception as e:   # um histórico estranho não derruba os outros
                diario.diga(f"{numero}: não consegui exportar o histórico ({type(e).__name__}: {e})", nivel="erro")
                continue
            pasta = config.EXTRACAO / numero
            pasta.mkdir(parents=True, exist_ok=True)
            antes = ler_csv(pasta / "historico.csv")   # antes de regravar
            mudancas.andamentos(mascara(numero), numero, antes, linhas, linhas[0]["coletado_em"] if linhas else "")
            with (pasta / "historico.csv").open("w", encoding="utf-8-sig", newline="") as h:
                wp = csv.DictWriter(h, fieldnames=COLUNAS, delimiter=";", quoting=csv.QUOTE_ALL)
                wp.writeheader()
                wp.writerows(linhas)
            w.writerows({"processo": mascara(numero), "processo_numeros": numero, **l} for l in linhas)
            feitos += 1
            total += len(linhas)
            diario.andamento(f"exportando {mascara(numero)} · {len(linhas)} andamentos", etapa=1, feitos=i,
                             total=len(numeros), sem_linha=bool(i % 100 and i != len(numeros)),
                             contadores={"andamentos": total, "processos que mudaram": len(mudancas.processos)})
    return feitos, total, arq, mudancas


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
    pedidos = ESTADO / f"historicos-{_pasta(origem)}.txt"
    pedidos.write_text("\n".join(numeros) + "\n", encoding="utf-8")

    diario = Diario("agamemnon", LOGS, tarefa=f"Histórico de {_milhar(len(numeros))} processos da caixa {origem}",
                    caixa=caixa, caixa_padrao=omnius.CAIXA, unidade="processos", etapas=ETAPAS,
                    destino=str(config.EXTRACAO), sem_sinal_apos=300)
    print(f"\nSALVANDO EM: {config.EXTRACAO}")
    print("AO VIVO:     http://127.0.0.1:8765  (painel Corrin, se estiver ligado)\n")
    try:
        if sem_baixar:
            diario.inicio(f"reexportando os históricos já baixados de {_milhar(len(numeros))} processos, sem ir ao SEI", etapa=1)
            codigo = 0
        else:
            diario.inicio(f"pedindo ao Omnius o histórico de {_milhar(len(numeros))} processos ({arq_lista.name}), "
                          f"{paralelo} sessões do SEI" + (", baixando tudo de novo" if atualizar else ""), etapa=0)
            codigo = subprocess.run(omnius.comando(caixa, "historico", "--lista", str(pedidos), "--paralelo", str(paralelo),
                                                   *(["--refazer"] if atualizar else [])),
                                    cwd=omnius.OMNIUS_DIR, env=omnius.ambiente(diario)).returncode
        if codigo:
            diario.diga(f"o Omnius parou antes do fim (código {codigo}); exportando o que já veio", nivel="aviso")
        feitos, total, arq, mudancas = exportar_todos(numeros, origem, diario)
        arq_mudancas = mudancas.gravar(arq.parent, "historicos")
    except BaseException as e:
        diario.fim(f"interrompido: {type(e).__name__}", ok=False)
        raise
    faltam = len(numeros) - feitos
    diario.diga(f"{_milhar(total)} andamentos de {_milhar(feitos)} processos em {arq}", etapa=2,
                contadores={"andamentos": total, "sem histórico": faltam, "processos que mudaram": len(mudancas.processos)})
    diario.diga("O QUE MUDOU: " + mudancas.resumo() + (f" · detalhe em {arq_mudancas}" if arq_mudancas else ""),
                nivel="aviso" if arq_mudancas else "info", etapa=2)
    diario.fim(f"{'CONCLUÍDO' if not codigo else 'PAROU'}: {_milhar(feitos)} de {_milhar(len(numeros))} históricos"
               + (f"; {_milhar(faltam)} sem histórico (não encontrados ou com erro)" if faltam else ""),
               ok=not codigo, etapa=2, feitos=feitos, total=len(numeros))
    return 1 if codigo else 0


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
