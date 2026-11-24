"""Página local dos processos. Dados fictícios."""
import json

from agamemnon import tabela, visualizador
from tests.test_tabela import HIST, MASCARA, NUMERO, arv, cat


def test_gera_pagina_resumo_e_um_arquivo_por_processo(tmp_path):
    linha = tabela.linha(NUMERO, MASCARA, "Caixa Fictícia", [arv(0, "1000001", "Ofício </script> 12")], HIST,
                         [cat(0, "1000001", "Ofício </script> 12")])
    arq = tmp_path / "tabela.csv"
    tabela.gravar([linha], arq)
    destino = tmp_path / "visualizador"
    (destino / "p").mkdir(parents=True)
    (destino / "p" / "99999000009202600.js").write_text("velho", encoding="utf-8")   # saiu da caixa

    pagina = visualizador.gerar(visualizador.ler_tabela(arq), destino, "Caixa Fictícia", arq.name)

    assert pagina.read_text(encoding="utf-8") == visualizador.PAGINA.read_text(encoding="utf-8")
    resumo = (destino / "processos.js").read_text(encoding="utf-8")
    dados = json.loads(resumo.removeprefix("window.AGAMEMNON=").rstrip().removesuffix(";"))
    assert dados["caixa"] == "Caixa Fictícia" and dados["processos"][0]["qtd_documentos"] == "1"
    assert "documentos" not in dados["processos"][0] and "andamentos" not in dados["processos"][0]
    assert [p.name for p in (destino / "p").iterdir()] == [f"{NUMERO}.js"]
    um = (destino / "p" / f"{NUMERO}.js").read_text(encoding="utf-8")
    proc = json.loads(um.removeprefix("AGAMEMNON_PROCESSO(").rstrip().removesuffix(");"))
    assert proc["documentos"][0]["titulo"] == "Ofício </script> 12" and len(proc["andamentos"]) == 4
