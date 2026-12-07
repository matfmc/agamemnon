"""Lista dos processos abertos numa caixa do SEI, em CSV. Não abre processo nenhum.

    uv run python -m agamemnon.caixa "EI CT Itaituba"                  lista a caixa
    uv run python -m agamemnon.caixa "EI CT Itaituba" --esperado 1983  e confere a contagem
    uv run python -m agamemnon.caixa                                   caixa padrão (config.CAIXA)
    uv run python -m agamemnon.caixa "EI CT Itaituba" --pasta D:/dados  sem perguntar a pasta

No começo o programa pede a pasta de salvamento (Enter mantém a última). Ela tem de ficar
fora de repositório git, porque guarda dado pessoal do SEI.

Quem vai ao SEI é o Omnius (`omnius --unidade <caixa> caixa --eventos`): ele entra, troca
para a caixa e percorre as páginas da tela de Controle de Processos, com a sessão travada
nessa tela. O Agamemnon conta o andamento numa linha só, que se atualiza no lugar, confere
o total com o que o SEI declara e grava `<pasta>/agamemnon/caixas/<caixa>/processos-<data>.csv`, com duas colunas:
o número com a máscara e só os dígitos, as duas como texto (aspas em todos os campos). Se já
havia uma lista da caixa, a rodada diz quantos processos entraram e quantos saíram.

A janela fica curta: a abertura, a caixa, a linha de andamento e o resultado. O detalhe,
página por página, vai para o diário (`logs/eventos-<data>.jsonl`), que o painel web (Corrin)
lê para mostrar a rodada ao vivo. Para rodar numa janela própria: `scripts/listar-caixa.ps1`.
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from rich.console import Console

from . import config, omnius
from .config import LOGS
from .diario import Diario
from .painel import abertura

ETAPAS = ["Entrar no SEI", "Abrir a caixa", "Ler a lista de processos", "Conferir o total com o SEI",
          "Gravar o CSV"]


def _pasta(caixa: str) -> str:
    return "".join("_" if c in '<>:"/\\|?*' else c for c in caixa).strip()


def _milhar(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def gravar_csv(processos: list[dict], arquivo: Path, coletado_em: str = "") -> None:
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with arquivo.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";", quoting=csv.QUOTE_ALL)
        w.writerow(["processo", "processo_numeros", "coletado_em"])
        w.writerows([p["numero"], "".join(c for c in p["numero"] if c.isdigit()), coletado_em] for p in processos)


def anterior(destino: Path) -> tuple[Path, set[str]] | None:
    """A lista mais recente já gravada para a caixa (pode ser a de hoje, que será regravada)."""
    arquivos = sorted(destino.glob("processos-*.csv"))
    if not arquivos:
        return None
    with arquivos[-1].open(encoding="utf-8-sig", newline="") as f:
        return arquivos[-1], {l[0] for l in list(csv.reader(f, delimiter=";"))[1:]}


def acompanhar(linhas: Iterable[str], diario: Diario) -> dict | None:
    """Lê os eventos que o Omnius emite (um JSON por linha) e conta cada um no diário.
    O que se repete (entrar, abrir, cada página) ocupa uma linha só na janela.
    Devolve o evento final, com o caminho da lista, ou None se o Omnius não chegou ao fim."""
    fim = None
    for linha in linhas:
        try:
            ev = json.loads(linha)
        except ValueError:
            if linha.strip():
                diario.diga(f"omnius: {linha.strip()}", nivel="aviso")
            continue
        tipo = ev.get("evento")
        if tipo == "login":
            diario.andamento(f"entrando no SEI ({ev.get('url')})", etapa=0, eco_do_motor=True)
        elif tipo == "sessao_ok":
            diario.andamento(f"sessão aberta na caixa {ev.get('unidade')}; só a lista será lida", etapa=1,
                             eco_do_motor=True)
        elif tipo == "pagina":
            diario.andamento(f"página {ev['pagina']} de {ev['paginas']} · {_milhar(ev['lidos'])} de "
                             f"{_milhar(ev['total'])} processos", etapa=2, feitos=ev["lidos"], total=ev["total"],
                             eco_do_motor=True)
        elif tipo == "erro":
            diario.diga(f"o Omnius parou: {ev.get('mensagem') or 'erro sem mensagem'}", nivel="erro")
        elif tipo == "fim":
            fim = ev
    return fim


def concluir(fim: dict | None, codigo: int, diario: Diario, arq_csv: Path, esperado: int | None = None) -> int:
    """Confere o total, grava o CSV e fecha a rodada no diário. Devolve o código de saída."""
    if fim is None or codigo not in (0, 2):
        diario.fim(f"o Omnius terminou sem a lista (código {codigo}); nada foi gravado", ok=False)
        return 1
    if not fim["confere"]:
        diario.fim(f"NÃO CONFERE: o SEI declara {_milhar(fim['total'])} e a leitura achou {_milhar(fim['lidos'])}. "
                   f"A caixa pode ter mudado durante a leitura; rode de novo. Nada foi gravado", ok=False, etapa=3)
        return 1
    if esperado is not None and fim["lidos"] != esperado:
        diario.fim(f"a caixa tem {_milhar(fim['lidos'])} processos, e o esperado era {_milhar(esperado)}. "
                   f"Nada foi gravado", ok=False, etapa=3)
        return 1
    diario.diga(f"total confere com o SEI: {_milhar(fim['lidos'])} processos", nivel="ok", etapa=3)
    lista = json.loads(Path(fim["lista"]).read_text(encoding="utf-8"))
    antes = anterior(arq_csv.parent)
    gravar_csv(lista["processos"], arq_csv, lista.get("coletado_em", ""))
    contadores = None
    if antes:
        agora = {p["numero"] for p in lista["processos"]}
        contadores = {"entraram": len(agora - antes[1]), "saíram": len(antes[1] - agora)}
        diario.diga(f"desde {antes[0].name}: {contadores['entraram']} entraram, {contadores['saíram']} saíram",
                    etapa=4, contadores=contadores)
    diario.fim(f"CONCLUÍDO: {_milhar(len(lista['processos']))} processos em {arq_csv}", etapa=4,
               feitos=fim["lidos"], total=fim["total"], contadores=contadores)
    return 0


def listar(caixa: str, esperado: int | None = None, pasta: str | None = None) -> int:
    abertura(Console())
    print(f"CAIXA EM USO: {caixa}" + ("" if caixa == omnius.CAIXA else f"   (fora da padrão, que é {omnius.CAIXA})"))
    print()
    config.escolher_dados(pasta, seletor=True)
    destino = config.CAIXAS / _pasta(caixa)
    arq_csv = destino / f"processos-{datetime.now():%Y-%m-%d}.csv"
    diario = Diario("agamemnon", LOGS, tarefa=f"Lista da caixa {caixa}", caixa=caixa, caixa_padrao=omnius.CAIXA,
                    unidade="processos", etapas=ETAPAS, destino=str(destino))
    print(f"\nSALVANDO EM: {destino}")
    print("AO VIVO:     http://127.0.0.1:8765  (painel Corrin, se estiver ligado)\n")
    diario.inicio(f"pedindo ao Omnius a lista da caixa {caixa}", etapa=0)
    # A saída de erro do Omnius fica na janela: é onde ele mostra a caixa em uso e pede o
    # login a quem supervisiona, quando o .env dele não tem usuário e senha.
    proc = subprocess.Popen(omnius.comando(caixa, "caixa", "--eventos"), cwd=omnius.OMNIUS_DIR,
                            env=omnius.ambiente(diario), stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        fim = acompanhar(proc.stdout, diario)
        return concluir(fim, proc.wait(), diario, arq_csv, esperado)
    except BaseException as e:   # inclusive Ctrl+C: a rodada não fica "rodando" para sempre no painel
        diario.fim(f"interrompido: {type(e).__name__}", ok=False)
        raise


def main(args: list[str]) -> int:
    if "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    esperado = pasta = None
    if "--esperado" in args:
        i = args.index("--esperado")
        esperado = int(args[i + 1])
        args = args[:i] + args[i + 2:]
    if "--pasta" in args:
        i = args.index("--pasta")
        pasta, args = args[i + 1], args[:i] + args[i + 2:]
    caixa = args[0] if args else omnius.CAIXA
    return listar(caixa, esperado, pasta)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
