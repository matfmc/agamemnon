"""Página local dos processos. Dados fictícios."""
import json

from agamemnon import respostas, tabela, visualizador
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
    assert dados["respostas"] == "" and "respostas" not in proc   # sem respostas-*.csv, a página sai como antes


def test_junta_as_respostas_quando_ha(tmp_path):
    linha = tabela.linha(NUMERO, MASCARA, "Caixa Fictícia", [arv(0, "1000001", "Auto de Infração 12345-B (1000001)")], HIST, [])
    arq = tmp_path / "tabela.csv"
    tabela.gravar([linha], arq)
    arq_resp = tmp_path / "respostas-2026-01-01-1000.csv"
    respostas.gravar([respostas.responder({**linha, "documentos": linha["documentos"], "andamentos": linha["andamentos"]}, [])],
                     arq_resp)
    destino = tmp_path / "visualizador"

    visualizador.gerar(visualizador.ler_tabela(arq), destino, "Caixa Fictícia", arq.name,
                       resp=visualizador.ler_respostas(arq_resp), arquivo_respostas=arq_resp.name)

    resumo = (destino / "processos.js").read_text(encoding="utf-8")
    dados = json.loads(resumo.removeprefix("window.AGAMEMNON=").rstrip().removesuffix(";"))
    assert dados["respostas"] == arq_resp.name and dados["perguntas"][0]["n"] == "01"
    assert dados["processos"][0]["p02_numero_ai"] == "12345-B" and dados["processos"][0]["p01_e_auto"] == "sim"
    # a lista ganha uma coluna por pergunta respondida, na ordem do formulário; as pendentes de modelo ficam fora
    chaves = [c["k"] for c in dados["colunas_respostas"]]
    assert chaves[:2] == ["p01_e_auto", "p02_numero_ai"] and chaves == sorted(chaves)
    assert "p08_assunto_ultimo_documento" not in chaves and "p08_assunto_ultimo_documento" not in dados["processos"][0]
    um = (destino / "p" / f"{NUMERO}.js").read_text(encoding="utf-8")
    proc = json.loads(um.removeprefix("AGAMEMNON_PROCESSO(").rstrip().removesuffix(");"))
    assert proc["respostas"]["p02_fonte"] == "titulo" and proc["respostas"]["p08_fonte"] == "pendente: modelo"


def test_lista_marca_a_divergencia():
    resp = {"1": {"p02_numero_ai": "12345-B", "p02_diverge": "sim"}, "2": {"p02_numero_ai": "67890-B", "p02_diverge": ""}}
    colunas = visualizador.colunas_da_lista(resp)
    assert [c["k"] for c in colunas] == ["p02_numero_ai"]
    assert visualizador._na_lista(colunas, resp["1"]) == {"p02_numero_ai": "12345-B", "p02_numero_ai_dv": 1}
    assert visualizador._na_lista(colunas, resp["2"]) == {"p02_numero_ai": "67890-B"}


def test_reloca_o_caminho_dos_documentos_para_a_pasta_atual(tmp_path):
    atual = tmp_path / "dados" / "omnius" / "documentos"
    velho = r"C:\Users\Fulano\Desktop\Agamemnon-dados\omnius\documentos\99999000001202600\001-1000001.pdf"
    assert visualizador.relocar(velho, atual) == str(atual / "99999000001202600" / "001-1000001.pdf")
    assert visualizador.relocar("", atual) == ""
    assert visualizador.relocar(r"C:\outro\lugar.pdf", atual) == r"C:\outro\lugar.pdf"   # fora do padrão, fica
    assert visualizador.relocar(velho, None) == velho

    linha = {"processo_numeros": "99999000001202600", "documentos": [{"arquivo": velho, "texto": velho[:-3] + "txt"}]}
    destino = tmp_path / "visualizador"
    visualizador.gerar([linha], destino, "Caixa Fictícia", "tabela.csv", documentos=atual)
    um = (destino / "p" / "99999000001202600.js").read_text(encoding="utf-8")
    proc = json.loads(um.removeprefix("AGAMEMNON_PROCESSO(").rstrip().removesuffix(");"))
    assert proc["documentos"][0]["texto"] == str(atual / "99999000001202600" / "001-1000001.txt")
