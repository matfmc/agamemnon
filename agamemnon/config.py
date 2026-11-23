"""Configuração do Agamemnon, lida do `.env` na raiz do repositório (ver `.env.example`)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
AGENTE = RAIZ / "agente"

load_dotenv(RAIZ / ".env")


def _caminho(nome: str, padrao: str | Path) -> Path:
    return Path(os.getenv(nome) or padrao)


DESKTOP = Path.home() / "Desktop"
# Regra dura: a caixa (unidade do SEI) em que o Omnius navega para o Agamemnon. Outra
# caixa só por pedido explícito de quem roda, e sempre mostrada na tela.
CAIXA = os.getenv("AGAMEMNON_CAIXA") or "Auto de Infração"
# Repositório e dados do Omnius (só leitura).
OMNIUS_DIR = _caminho("OMNIUS_DIR", DESKTOP / "omnius")
OMNIUS_DADOS = _caminho("OMNIUS_DADOS", OMNIUS_DIR / "dados")
# Pacotes, fila e registros verificados (saída da extração).
EXTRACAO = _caminho("AGAMEMNON_EXTRACAO", OMNIUS_DADOS / "extracao" / "agamemnon")
PACOTES = EXTRACAO / "pacotes"
# Listas de processos por caixa (agamemnon.caixa).
CAIXAS = EXTRACAO / "caixas"
VERIFICADO = EXTRACAO / "verificado"
# Estado do loop e logs, fora do git.
ESTADO = _caminho("AGAMEMNON_ESTADO", RAIZ / "estado")
LOGS = _caminho("AGAMEMNON_LOGS", RAIZ / "logs")


def claude_exe() -> str:
    """claude.exe: CLAUDE_EXE ou o mais recente instalado pelo app desktop."""
    if os.getenv("CLAUDE_EXE"):
        return os.environ["CLAUDE_EXE"]
    bases = [Path(os.environ.get("APPDATA", "")) / "Claude/claude-code",
             *Path(os.environ.get("LOCALAPPDATA", "")).glob("Packages/Claude_*/LocalCache/Roaming/Claude/claude-code")]
    achados = [p for base in bases for p in Path(base).glob("*/*/claude.exe")]
    return str(max(achados, key=lambda p: p.stat().st_mtime)) if achados else "claude"


if __name__ == "__main__":
    for nome in ("RAIZ", "OMNIUS_DIR", "OMNIUS_DADOS", "EXTRACAO", "ESTADO", "LOGS"):
        valor = globals()[nome]
        print(f"{nome:13} {valor}  {'ok' if valor.exists() else '(não existe)'}")
    print(f"{'CAIXA':13} {CAIXA}")
    print(f"{'CLAUDE_EXE':13} {claude_exe()}")
