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


def _modelo_csv(arquivo, linhas):
    """Um modelo-respostas-*.csv fictício no formato do lote (`;`, tudo entre aspas, BOM)."""
    import csv
    cols = ["processo", "processo_numeros", "ano", "rodada"] + [f"p{n}_{c}" for n, *_ in respostas.PERGUNTAS
                                                                 for c in visualizador.CAMPOS_MODELO]
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with arquivo.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, cols, delimiter=";", quoting=csv.QUOTE_ALL, restval="")
        w.writeheader()
        w.writerows(linhas)


def test_acha_o_modelo_mais_recente_com_caixa_antes_de_piloto(tmp_path):
    import os
    assert visualizador.achar_modelo(tmp_path) is None
    piloto = tmp_path / "modelo" / "piloto-2026-01-02-0000" / "modelo-respostas-piloto-2026-01-02-0000.csv"
    caixa_velha = tmp_path / "modelo" / "caixa-2026-01-01-0000" / "modelo-respostas-caixa-2026-01-01-0000.csv"
    caixa_nova = tmp_path / "modelo" / "caixa-2026-01-01-0900" / "modelo-respostas-caixa-2026-01-01-0900.csv"
    for i, a in enumerate([caixa_velha, caixa_nova, piloto]):
        _modelo_csv(a, [])
        os.utime(a, (1_000_000 + i, 1_000_000 + i))   # o piloto é o mais novo, mas perde para a caixa
    assert visualizador.achar_modelo(tmp_path) == caixa_nova
    os.utime(caixa_velha, (2_000_000, 2_000_000))
    assert visualizador.achar_modelo(tmp_path) == caixa_velha


def test_junta_as_rodadas_da_caixa_e_a_mais_nova_vale(tmp_path):
    import os
    assert visualizador.achar_modelos(tmp_path) == []
    piloto = tmp_path / "modelo" / "piloto-2026-01-02-0000" / "modelo-respostas-piloto-2026-01-02-0000.csv"
    _modelo_csv(piloto, [])
    assert visualizador.achar_modelos(tmp_path) == [piloto]                 # sem caixa: o piloto
    recentes = tmp_path / "modelo" / "caixa-2026-01-01-0000" / "modelo-respostas-caixa-2026-01-01-0000.csv"
    antigos = tmp_path / "modelo" / "caixa-2026-01-03-0000" / "modelo-respostas-caixa-2026-01-03-0000.csv"
    for i, a in enumerate([recentes, antigos]):
        a.parent.mkdir(parents=True, exist_ok=True)
        with a.open("w", encoding="utf-8-sig", newline="") as f:
            f.write('"processo_numeros";"rodada"\n')
            f.write(f'"111";"{a.parent.name}"\n"{222 + i * 111}";"{a.parent.name}"\n')
        os.utime(a, (1_000_000 + i, 1_000_000 + i))
    assert visualizador.achar_modelos(tmp_path) == [recentes, antigos]       # o piloto sai
    junto = visualizador.ler_modelos(visualizador.achar_modelos(tmp_path))
    assert set(junto) == {"111", "222", "333"}
    assert junto["111"]["rodada"] == "caixa-2026-01-03-0000"                  # a mais nova vale


def test_junta_as_respostas_do_modelo(tmp_path):
    linha = tabela.linha(NUMERO, MASCARA, "Caixa Fictícia", [arv(0, "1000001", "Auto de Infração 12345-B (1000001)")], HIST,
                         [cat(0, "1000001", "Auto de Infração 12345-B (1000001)")])
    outro = {**linha, "processo": "99999.000002/2026-00", "processo_numeros": "99999000002202600"}
    arq = tmp_path / "tabela.csv"
    tabela.gravar([linha, outro], arq)
    arq_resp = tmp_path / "respostas-2026-01-01-1000.csv"
    respostas.gravar([respostas.responder({**l, "documentos": l["documentos"], "andamentos": l["andamentos"]}, [])
                      for l in (linha, outro)], arq_resp)
    arq_mod = tmp_path / "modelo" / "caixa-2026-01-01-0000" / "modelo-respostas-caixa-2026-01-01-0000.csv"
    _modelo_csv(arq_mod, [{"processo": "99999.000001/2026-00", "processo_numeros": NUMERO, "ano": "2026",
                           "rodada": "caixa-2026-01-01-0000",
                           "p02_valor": "12345-B", "p02_fonte": "leituras A e B", "p02_concorda_referencia": "sim",
                           "p08_valor": "Notificação fictícia", "p08_sei": "01000001", "p08_evidencia": "trecho fictício",
                           "p11_valor": "homologado", "p11_concorda_referencia": "não", "p11_revisao": "corrige_gaijul",
                           "p11_motivo": "motivo fictício"}])
    destino = tmp_path / "visualizador"

    visualizador.gerar(visualizador.ler_tabela(arq), destino, "Caixa Fictícia", arq.name,
                       resp=visualizador.ler_respostas(arq_resp), arquivo_respostas=arq_resp.name,
                       modelo=visualizador.ler_modelo(arq_mod), arquivo_modelo="caixa-2026-01-01-0000/" + arq_mod.name)

    resumo = (destino / "processos.js").read_text(encoding="utf-8")
    dados = json.loads(resumo.removeprefix("window.AGAMEMNON=").rstrip().removesuffix(";"))
    assert dados["modelo"].endswith(arq_mod.name)
    lido, nao_lido = dados["processos"]
    # a pergunta só do modelo (p08) entra na lista; o processo lido mostra o valor do modelo, com as marcas
    assert "p08_assunto_ultimo_documento" in [c["k"] for c in dados["colunas_respostas"]]
    assert lido["modelo"] == 1 and lido["p08_assunto_ultimo_documento"] == "Notificação fictícia"
    assert lido["p11_decisao_1a"] == "homologado" and lido["p11_decisao_1a_nc"] == 1 and lido["p11_decisao_1a_cg"] == 1
    assert lido["modelo_nc"] == 1 and lido["modelo_cg"] == 1 and "p02_numero_ai_nc" not in lido
    # o que o modelo ainda não leu fica com a resposta sem modelo
    assert "modelo" not in nao_lido and nao_lido["p02_numero_ai"] == "12345-B"
    assert nao_lido["p08_assunto_ultimo_documento"] == ""   # sem modelo, p08 ainda não tem valor
    um = (destino / "p" / f"{NUMERO}.js").read_text(encoding="utf-8")
    proc = json.loads(um.removeprefix("AGAMEMNON_PROCESSO(").rstrip().removesuffix(");"))
    assert proc["modelo"]["08"]["sei"] == "01000001" and proc["modelo"]["11"]["motivo"] == "motivo fictício"
    assert "01" not in proc["modelo"] and proc["respostas"]["p02_fonte"] == "titulo"
    dois = (destino / "p" / "99999000002202600.js").read_text(encoding="utf-8")
    assert '"modelo"' not in dois


def test_sinais_de_confianca_origem_e_nota():
    m = {"p01_valor": "sim", "p01_confianca": "alta", "p01_fonte": "leituras A e B", "p01_evidencia": "trecho",
         "p02_valor": "12345-B", "p02_confianca": "media", "p02_fonte": "revisão (Sonnet)", "p02_evidencia": "trecho",
         "p02_concorda_referencia": "não", "p02_referencia_fonte": "GAIJUL", "p02_revisao": "corrige_gaijul",
         "p03_valor": "não", "p03_confianca": "sem_evidencia", "p03_fonte": "leitura A",
         "p04_valor": "não", "p04_confianca": "alta", "p04_fonte": "revisão reforçada (Opus)", "p04_evidencia": "trecho",
         "p04_revisao": "indeterminado", "p04_concorda_referencia": "não", "p04_referencia_fonte": "cruzamento"}
    assert [visualizador.nivel(m, f"p0{i}_") for i in range(1, 5)] == ["ok", "media", "baixa", "grave"]
    assert [visualizador.origem(m[f"p0{i}_fonte"]) for i in range(1, 5)] == ["ab", "sonnet", "uma", "opus"]
    # nota: (1 + 0,6 × 0,5 + 0,25 + 0 × 0,5) / 4 = 0,3875
    r = visualizador._resumo_modelo(m)
    assert r["conf"] == 39 and r["conf_n"] == [1, 1, 1, 1]
    assert (r["modelo_nc"], r["modelo_cg"], r["m_rev"], r["m_ind"], r["m_baixa"]) == (2, 1, 2, 1, 2)
    assert (r["m_nc_gaijul"], r["m_nc_cruz"]) == (1, 1)
    colunas = visualizador.colunas_da_lista({}, {"1": m})
    lista = visualizador._na_lista(colunas, {}, m)
    assert lista["p02_numero_ai_nv"] == "media" and lista["p02_numero_ai_o"] == "sonnet" and lista["p02_numero_ai_cg"] == 1
    assert lista["p03_embargo_se"] == 1 and "p01_e_auto_se" not in lista and lista["p04_apreensao_nv"] == "grave"
    # sem modelo, a lista leva a fonte do valor
    sem = visualizador._na_lista(colunas, {"p02_numero_ai": "12345-B", "p02_fonte": "gaijul"})
    assert sem["p02_numero_ai_f"] == "gaijul" and "modelo" not in sem and "conf" not in sem


def test_pagina_sem_conferencia_humana_e_com_confiabilidade(tmp_path):
    # as respostas valem como estão: nada de conferido, observação, correção ou gravação em revisao/
    linha = {"processo": "99999.000001/2026-00", "processo_numeros": "99999000001202600"}
    destino = tmp_path / "visualizador"
    visualizador.gerar([linha], destino, "Caixa Fictícia", "tabela.csv")
    dados = json.loads((destino / "processos.js").read_text(encoding="utf-8").removeprefix("window.AGAMEMNON=").rstrip().removesuffix(";"))
    assert "revisao" not in dados and "pasta_revisao" not in dados
    assert not (tmp_path / "revisao").exists()
    pagina = (destino / "index.html").read_text(encoding="utf-8")
    for resto in ("showDirectoryPicker", 'id="b-rev"', "revisao.json", "editarCelula", "ondblclick", "conferido"):
        assert resto not in pagina, resto
    assert "Confiab." in pagina and "Faixa de confiabilidade" in pagina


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
