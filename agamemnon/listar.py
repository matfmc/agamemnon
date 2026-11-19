"""Exporta a lista de documentos (árvore do SEI) de processos já coletados pelo Omnius.

    uv run python -m agamemnon.listar 02126001683202679 [outro ...]

Lê `omnius.sqlite3` só para leitura e grava `<EXTRACAO>/<processo>/documentos.csv`.
A árvore vem antes de `uv run omnius arvore --numero <processo>`, na pasta do Omnius.
"""
from __future__ import annotations

import csv
import sqlite3
import sys

from .config import EXTRACAO, OMNIUS_DADOS

CAMPOS = ["ordem", "id_documento", "tipo", "pai", "titulo", "categoria"]


def listar(numero: str) -> list[dict]:
    numero = "".join(c for c in numero if c.isdigit())
    banco = OMNIUS_DADOS / "omnius.sqlite3"
    con = sqlite3.connect(f"file:{banco}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        linhas = con.execute(
            f"SELECT {', '.join(CAMPOS)} FROM documento WHERE numero = ? ORDER BY ordem", (numero,))
        docs = [dict(l) for l in linhas]
    finally:
        con.close()
    if not docs:
        raise SystemExit(f"{numero}: sem árvore no Omnius (rode omnius arvore --numero {numero})")
    pasta = EXTRACAO / numero
    pasta.mkdir(parents=True, exist_ok=True)
    with (pasta / "documentos.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS, delimiter=";")
        w.writeheader()
        w.writerows(docs)
    return docs


def main(args: list[str]) -> None:
    if not args:
        raise SystemExit(__doc__)
    for numero in args:
        docs = listar(numero)
        print(f"{numero}: {len(docs)} itens -> {EXTRACAO / numero / 'documentos.csv'}")
        for d in docs:
            print(f"  {d['ordem']:>3}  {d['tipo']:<10} {d['categoria'] or '':<24} {d['titulo']}")


if __name__ == "__main__":
    main(sys.argv[1:])
