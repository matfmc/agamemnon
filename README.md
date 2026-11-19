# Agamemnon

Agente que lê os processos do SEI do ICMBio e extrai informações com regras próprias, no mesmo
modelo do [Patroclos](https://github.com/matfmc/patroclos). A coleta e o download dos documentos
ficam com o [Omnius](https://github.com/matfmc/omnius); o Agamemnon monta os pacotes, extrai com o
Claude (`claude -p`), valida no schema e grava o resultado.

```
Omnius (coleta SEI) ──> pacotes .txt ──> Agamemnon: extração (claude -p) ──> JSON verificado ──> destino
```

As regras de extração e o destino dos dados ainda serão definidos.

## Estrutura

| Caminho | O que é |
|---|---|
| `agente/prompt.md` | Prompt de cada volta do loop |
| `agente/registro.schema.json` | Schema do registro extraído de um processo |
| `agamemnon/config.py` | Caminhos e configuração lidos do `.env` |
| `agamemnon/arvore.py` | Baixa a árvore no SEI pelo Omnius e exporta tudo dela (`arvore.json` e `documentos.csv`): unidade geradora, assinaturas, formato, acesso, pastas |
| `scripts/` | Scripts PowerShell do loop |

## Ambiente

Requer Python 3.12+, [uv](https://docs.astral.sh/uv/), o Claude Code (`claude.exe` do app desktop, logado)
e o Omnius clonado ao lado (`C:\Users\MATHEUSFERREIRAMARQU\Desktop\omnius`, com `uv sync`).

```powershell
copy .env.example .env   # ou montar-env.ps1, quando houver item no 1Password
uv sync
uv run python -m agamemnon.config   # confere os caminhos
```

Os dados de trabalho (`dados/`, `estado/`, `logs/`) ficam fora do git porque têm dado pessoal do SEI.
