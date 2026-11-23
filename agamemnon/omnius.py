"""Chamada do Omnius, que é quem navega no SEI.

Regra dura do Agamemnon: toda navegação informa a caixa (unidade do SEI) ao Omnius e a
mostra na tela. A caixa padrão é a "Auto de Infração" (`config.CAIXA`); outra só quando
quem roda pede, e aí o Omnius avisa do risco.
"""
from __future__ import annotations

import os

from .config import CAIXA, OMNIUS_DIR

__all__ = ["CAIXA", "OMNIUS_DIR", "ambiente", "comando"]


def comando(caixa: str, *args: str) -> list[str]:
    """`uv run omnius --unidade <caixa> ...`, para rodar com `cwd=OMNIUS_DIR`."""
    return ["uv", "run", "omnius", "--unidade", caixa, *args]


def ambiente() -> dict[str, str]:
    """O Omnius usa o próprio .venv e escreve em UTF-8, mesmo com a saída capturada."""
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env["PYTHONUTF8"] = "1"
    return env
