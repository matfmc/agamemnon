"""Decisão de Julgamento de 1ª instância: do rascunho que a equipe escreve para a minuta
marcada que o Omnius grava no SEI.

    uv run python -m agamemnon.decisao "C:\\pasta\\rascunhos"            # grava em rascunhos\\marcadas
    uv run python -m agamemnon.decisao "C:\\pasta\\rascunhos" --saida "C:\\pasta\\minutas"

Não vai ao SEI. As regras de conteúdo e de formatação da decisão moram aqui; o Omnius só
executa o que a minuta marca (`**negrito**`, `*itálico*`, a tabela) e confere que o SEI
gravou exatamente isso. O formato da minuta marcada está em `src/omnius/minuta.py` do Omnius.

Rascunho (UTF-8, um arquivo por processo, nomeado pelos 17 dígitos), sem marcação:

    PROCESSO 99999.000001/2026-00
    INTERESSADO: AUTOR NÃO IDENTIFICADO
    TERMO DE EMBARGO: ABCD1234
    UNIDADE DE CONSERVAÇÃO: PARQUE NACIONAL X

    Trata-se de processo [...] a partir do Termo de Embargo ABCD1234 [...]:

    “Descrição copiada do termo.”

    [...] da Equipe de Julgamento Unificada de Primeira Instância – EJUNI [...]

    Equipe de Julgamento Unificada de Primeira Instância
    EJUNI/CGPRO/ICMBio

Regras (as do piloto de 2026, decisão 2/2026, e da validação no SEI, decisão 7/2026):

- Tabela: sem CPF, vai `-------`. As linhas que começam com TERMO (TERMO DE EMBARGO, TERMOS
  DE APREENSÃO...) vão juntas para a linha AUTO DE INFRAÇÃO do modelo do SEI, com o rótulo
  trocado e uma linha por termo dentro da célula.
- Itálico: o parágrafo que começa com aspas (a descrição citada do termo).
- Negrito: a assinatura (linhas que começam com "Equipe de Julgamento" ou "EJUNI/"); cada
  menção "Termo de <tipo> <código>" aos termos da tabela; e o nome da Equipe de Julgamento
  Unificada de Primeira Instância onde aparecer.

Conferência de conteúdo, antes de ir ao SEI: o rascunho é do processo do nome do arquivo,
tem interessado, unidade de conservação e pelo menos um termo, cada termo da tabela é citado
no corpo e há a descrição citada entre aspas.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from . import config
from .diario import Diario
from .omnius import mascara

CPF_PADRAO = "-------"
LINHA_TERMOS_MODELO = "AUTO DE INFRAÇÃO"
ABRE_CITACAO = ("“", '"')
ABRE_ASSINATURA = ("Equipe de Julgamento", "EJUNI/")
EQUIPE = "Equipe de Julgamento Unificada de Primeira Instância"
OBRIGATORIOS = ("INTERESSADO", "UNIDADE DE CONSERVAÇÃO")


class RascunhoInvalido(ValueError):
    pass


@dataclass
class Rascunho:
    processo: str                       # com máscara
    campos: list[tuple[str, str]]       # tabela, na ordem do rascunho
    paragrafos: list[list[str]]         # cada parágrafo: suas linhas

    @property
    def termos(self) -> list[tuple[str, str]]:
        return [(r, v) for r, v in self.campos if r.startswith("TERMO")]


def ler(texto: str, numero: str) -> Rascunho:
    blocos = [b for b in re.split(r"\n\s*\n", texto.replace("\r\n", "\n").strip()) if b.strip()]
    if not blocos:
        raise RascunhoInvalido("rascunho vazio")
    if "*" in texto:
        raise RascunhoInvalido("o rascunho não leva marcação (*): a formatação sai das regras")
    cabecalho = [l.strip() for l in blocos[0].splitlines() if l.strip()]
    m = re.fullmatch(r"PROCESSO:?\s*([\d./-]+)", cabecalho[0], re.I)
    if not m:
        raise RascunhoInvalido("a primeira linha tem de ser PROCESSO <número>")
    if mascara(m[1]) != mascara(numero):
        raise RascunhoInvalido(f"o rascunho é do processo {m[1]}, e o arquivo, de {mascara(numero)}")
    campos = []
    for linha in cabecalho[1:]:
        rotulo, sep, valor = linha.partition(":")
        if not sep or not valor.strip() or "|" in linha or "=>" in linha:
            raise RascunhoInvalido(f"linha da tabela fora do formato 'RÓTULO: valor': {linha}")
        campos.append((rotulo.strip().upper(), valor.strip()))
    paragrafos = [[l.strip() for l in b.splitlines() if l.strip()] for b in blocos[1:]]
    if not paragrafos:
        raise RascunhoInvalido("falta o corpo depois da tabela")
    return Rascunho(mascara(numero), campos, paragrafos)


def _tipo_do_termo(rotulo: str) -> str:
    """'TERMOS DE APREENSÃO' -> 'Termo de Apreensão' (como o texto corrido cita)."""
    return " ".join(["Termo", *(p.casefold() if p.casefold() in ("de", "da", "do")
                                else "/".join(s.capitalize() for s in p.split("/")) for p in rotulo.split()[1:])])


def mencoes(r: Rascunho) -> list[str]:
    """Trechos que vão em negrito no meio do texto, como o corpo os escreve."""
    corpo = "\n".join(" ".join(p) for p in r.paragrafos)
    trechos = [EQUIPE] if EQUIPE in corpo else []
    for rotulo, valor in r.termos:
        for codigo in re.split(r"\s*[;,]\s*", valor):
            mencao = f"{_tipo_do_termo(rotulo)} {codigo}"
            i = corpo.casefold().find(mencao.casefold())
            if codigo and i >= 0:
                trechos.append(corpo[i:i + len(mencao)])
    return list(dict.fromkeys(trechos))


def conferir(r: Rascunho) -> list[str]:
    """Problemas de conteúdo que impedem gerar a minuta."""
    problemas = []
    dados = dict(r.campos)
    for rotulo in OBRIGATORIOS:
        if not dados.get(rotulo):
            problemas.append(f"falta {rotulo} na tabela")
    if not r.termos:
        problemas.append("a tabela não tem termo (TERMO DE ...)")
    corpo = " ".join(" ".join(p) for p in r.paragrafos)
    for _, valor in r.termos:
        for codigo in re.split(r"\s*[;,]\s*", valor):
            if codigo and codigo not in corpo:
                problemas.append(f"o termo {codigo} da tabela não é citado no corpo")
    if not any(p[0].startswith(ABRE_CITACAO) for p in r.paragrafos):
        problemas.append("falta a descrição do termo citada entre aspas")
    return problemas


def _negritar(linha: str, trechos: list[str]) -> str:
    if not trechos:
        return linha
    padrao = "|".join(re.escape(t) for t in sorted(trechos, key=len, reverse=True))
    return re.sub(padrao, lambda m: f"**{m[0]}**", linha)


def marcar(r: Rascunho) -> str:
    """A minuta marcada que o Omnius grava."""
    dados = dict(r.campos)
    tabela = [f"PROCESSO {r.processo}",
              f"INTERESSADO: {dados['INTERESSADO']}",
              f"CPF: {dados.get('CPF') or CPF_PADRAO}"]
    if r.termos:
        tabela.append(f"{LINHA_TERMOS_MODELO} => {' | '.join(t for t, _ in r.termos)}: "
                      f"{' | '.join(v for _, v in r.termos)}")
    tabela += [f"{rot}: {val}" for rot, val in r.campos
               if rot not in ("INTERESSADO", "CPF") and not rot.startswith("TERMO")]
    trechos = mencoes(r)
    blocos = ["\n".join(tabela)]
    for p in r.paragrafos:
        if p[0].startswith(ABRE_CITACAO):
            linhas = [f"*{l}*" for l in p]
        else:
            linhas = [f"**{l}**" if l.startswith(ABRE_ASSINATURA) else _negritar(l, trechos) for l in p]
        blocos.append("\n".join(linhas))
    return "\n\n".join(blocos) + "\n"


def preparar(pasta: Path, saida: Path) -> tuple[list[Path], dict[str, list[str]]]:
    """Gera a minuta marcada de cada rascunho da pasta. Devolve as gravadas e os problemas
    por arquivo (o rascunho com problema não gera minuta)."""
    saida.mkdir(parents=True, exist_ok=True)
    gravadas, problemas = [], {}
    for arq in sorted(pasta.glob("*.txt")):
        if not re.fullmatch(r"\d{17}", arq.stem):
            continue
        try:
            r = ler(arq.read_text(encoding="utf-8-sig"), arq.stem)
            erros = conferir(r)
        except RascunhoInvalido as e:
            erros = [str(e)]
        if erros:
            problemas[arq.name] = erros
            continue
        destino = saida / arq.name
        destino.write_text(marcar(r), encoding="utf-8")
        gravadas.append(destino)
    return gravadas, problemas


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    pasta = Path(argv[0])
    saida = Path(argv[argv.index("--saida") + 1]) if "--saida" in argv else pasta / "marcadas"
    diario = Diario("agamemnon", config.LOGS, tarefa="Minutas de decisão de 1ª instância", unidade="minutas",
                    destino=str(saida))
    diario.inicio(f"rascunhos em {pasta}")
    gravadas, problemas = preparar(pasta, saida)
    for nome, erros in problemas.items():
        diario.diga(f"{nome}: " + "; ".join(erros), nivel="erro")
    diario.fim(f"{len(gravadas)} minutas em {saida}; {len(problemas)} rascunhos com problema",
               ok=not problemas, feitos=len(gravadas), total=len(gravadas) + len(problemas), erros=len(problemas))
    return 1 if problemas else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
