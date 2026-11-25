"""Autuações de flora. Dados fictícios."""
from datetime import date

from openpyxl import load_workbook

from agamemnon import flora
from tests.test_tabela import MASCARA, NUMERO

PROC = {"processo": MASCARA, "processo_numeros": NUMERO, "tipo_processo": "AUTO DE INFRAÇÃO", "ano": "2023",
        "qtd_documentos": "12", "data_ultimo_andamento": "2026-01-05", "dias_sem_andamento": "300",
        "unidade_ultimo_andamento": "UNID-A", "documentos": []}


def auto(artigo_1="ART-50", artigo_2="", **mais):
    return {"numero_ai": "12345", "serie": "B", "data_lavratura": "2023-09-10", "ano": "2023", "artigo_1": artigo_1,
            "artigo_2": artigo_2, "enq_vigente_1": artigo_1, "enq_vigente_2": artigo_2, "artigo_1_desc": "Destruir",
            "desc_ai": "Destruir 10 ha de floresta nativa", "desc_sancao": "", "nome_uc": "UC Fictícia",
            "valor_multa": "50000.00", "embargo": "True", "apreensao": "False", "prescrito": "False", **mais}


def doc(sei, titulo, texto=""):
    return {"sei": sei, "titulo": f"{titulo} ({sei})", "tipo_documento": titulo, "texto_ficticio": texto}


def ler(d):
    return d["texto_ficticio"]


def test_artigos():
    assert [flora.artigo(v) for v in ("ART-58", "ART-58-A", "58B", "", "sem número")] == ["58", "58-A", "58-B", "", ""]
    assert flora.na_flora("43") and flora.na_flora("60") and flora.na_flora("58-A")
    assert not flora.na_flora("42") and not flora.na_flora("61") and not flora.na_flora("")
    # os vigentes entram sem repetir os da lavratura
    assert flora.artigos_do_auto(auto("ART-91", "ART-93", enq_vigente_1="ART-49")) == ["91", "93", "49"]


def test_artigos_no_texto_so_contam_perto_do_decreto():
    texto = ("Infração ao art. 50 c/c art. 93 do Decreto nº 6.514/2008. " + "x" * 400 +
             " conforme o artigo 58-A do Decreto 6514, e o art. 70 da Lei 9.605. " + "x" * 400 + " art. 49 do regimento")
    assert flora.artigos_no_texto(texto) == {"50": 1, "93": 1, "58-A": 1, "70": 1}
    assert flora.artigos_no_texto("art. 113 do Decreto 6.514") == {}   # rito, não infração


def test_fogo_ignora_arma_de_fogo():
    assert flora.fogo_no_texto("Portava arma de fogo e fogos de artifício")[0] == 0
    n, trecho = flora.fogo_no_texto("A área foi atingida por incêndio florestal, com sinais de queimada recente")
    assert n == 2 and "incêndio florestal" in trecho


def test_classifica_recortes_e_niveis_de_incendio():
    c = flora.classificar(auto("ART-54", "ART-93"))
    assert (c["geral"], c["especifico"], c["fogo"]["nivel"]) == (True, False, "")
    c = flora.classificar(auto("ART-58"), {"mencoes": 9, "trecho": "x", "sei": "1", "documento": "Relatório"})
    assert (c["especifico"], c["fogo"]["nivel"]) == (True, flora.NIVEIS[0])   # o artigo vale mais que o texto
    c = flora.classificar(auto("ART-79", desc_ai="Descumprir embargo, com uso de fogo na área"))
    assert (c["geral"], c["fogo"]["nivel"], c["fogo"]["mencoes"]) == (False, flora.NIVEIS[1], 1)
    c = flora.classificar(auto("ART-49"), {"mencoes": 3, "trecho": "queimada", "sei": "1000002", "documento": "Relatório"})
    assert (c["fogo"]["nivel"], c["fogo"]["sei"]) == (flora.NIVEIS[2], "1000002")


def test_fogo_no_processo_so_olha_as_pecas_da_fiscalizacao():
    docs = [doc("1000001", "Despacho", "incêndio incêndio incêndio"),
            doc("1000002", "Relatório de Fiscalização", "houve queimada"),
            doc("1000003", "Termo de Embargo", "área queimada após incêndio")]
    mencoes = flora.mencoes_do_processo(docs, ler)
    f = flora.fogo_no_processo(mencoes)
    assert (f["sei"], f["mencoes"]) == ("1000003", 2)
    assert flora.mencoes_do_processo(docs[:1], ler) == []


def test_frase_repetida_em_muitos_processos_e_texto_padrao():
    contexto = "Na região, pelo uso do fogo, estabelecem-se as áreas de pastagens."
    comum = [flora.mencoes_do_processo([doc(f"20000{i:02}", "Relatório de Fiscalização", contexto)], ler) for i in range(3)]
    proprio = flora.mencoes_do_processo([doc("1000002", "Relatório de Fiscalização",
                                             contexto + " " + "x" * 80 + " A área de 12 ha foi queimada em 2023.")], ler)
    em = flora.repeticoes([*comum, proprio])
    assert sorted(em.values()) == [1, 4]
    assert flora.fogo_no_processo(comum[0], em, limite=4) is None
    f = flora.fogo_no_processo(proprio, em, limite=4)
    assert (f["mencoes"], f["repeticao"]) == (1, 1) and "12 ha foi queimada" in f["trecho"]
    # abaixo do limite, a frase repetida vale, mas num nível mais fraco que a frase própria
    f = flora.fogo_no_processo(comum[0], em, limite=5)
    assert f["repeticao"] == 4 and flora.classificar(auto(), f)["fogo"]["nivel"] == flora.NIVEIS[3]
    assert flora.fogo_no_processo(proprio, em, limite=5)["repeticao"] == 1


def test_destruir_floresta_com_fogo_conta_e_destruir_equipamento_nao():
    assert flora.fogo_no_texto("Destruir 10 ha de floresta nativa mediante uso de fogo")[0] == 1
    assert flora.fogo_no_texto("Os bens foram destruídos no próprio local com uso de fogo")[0] == 0
    assert flora.fogo_no_texto("O trator foi queimado junto com o barraco")[0] == 0
    assert flora.fogo_no_texto("Após a derrubada, foi colocado fogo para instalação da pastagem")[0] == 1


def test_enquadramento_no_texto_prefere_auto_e_relatorio():
    relatorio = doc("1000002", "Relatório de Fiscalização", "enquadrado no art. 50 do Decreto 6.514/2008")
    despacho = doc("1000003", "Despacho", "art. 43 do Decreto 6.514; art. 43 do Decreto 6.514; art. 48 do Decreto 6.514")
    e = flora.enquadramento_no_texto([despacho, relatorio], ler)
    assert (e["artigos"], e["origem"], e["sei"]) == (["50"], "auto ou relatório de fiscalização", "1000002")
    e = flora.enquadramento_no_texto([despacho], ler)   # fora das peças, só o artigo citado mais de uma vez
    assert (e["artigos"], e["origem"]) == (["43"], "outros documentos")
    assert flora.enquadramento_no_texto([doc("1000004", "Ofício", "sem artigo")], ler) is None


def test_resumo_e_planilha(tmp_path):
    outro = {**PROC, "processo": "99999.000002/2026-00", "processo_numeros": "99999000002202600"}
    autos = [flora.linha_auto(auto("ART-50", "ART-60"), PROC, {}, {}, None),
             flora.linha_auto(auto("ART-54", numero_ai="222"), PROC, {"p05_tipo_ultimo_documento": "Despacho"}, {}, None),
             flora.linha_auto(auto("ART-58", numero_ai="333"), outro, {}, {"p01_valor": "sim"}, None),
             flora.linha_auto(auto("ART-79", numero_ai="444", desc_ai="queimada em área embargada"), outro, {}, {}, None)]
    conferir = [flora.linha_sem_gaijul({**PROC, "processo_numeros": "99999000003202600"}, {}, {},
                                       {"artigos": ["49"], "origem": "outros documentos", "sei": "1000009", "documento": "Ofício"}, None)]
    r = flora.resumo(autos, conferir, 5)
    assert r["totais"][2][1:] == [3, 2] and r["totais"][3][1:] == [2, 2]   # geral e específico: autos, processos
    assert r["totais"][4][2] == 1                                           # fora do GAIJUL, flora lida no texto
    assert r["por_artigo"] == [["50", "sim", 1, 1], ["54", "não", 1, 1], ["58", "sim", 1, 1], ["60", "sim", 1, 1]]
    assert [n[1] for n in r["niveis"]] == [1, 1, 0, 0] and r["niveis"][1][3:] == [2, 1, 1]
    assert r["por_ano"] == [[2023.0, 3, 2, 2, 2]]
    assert (autos[0]["lavratura"], autos[0]["multa"], autos[0]["embargo"]) == (date(2023, 9, 10), 50000.0, "sim")

    arq = tmp_path / "flora.xlsx"
    flora.gravar(arq, "Caixa Fictícia", autos, conferir, r, ["gaijul.csv"])
    wb = load_workbook(arq)
    assert wb.sheetnames == ["Resumo", "Recorte geral", "Recorte específico", "Incêndios", "A conferir", "Notas"]
    assert [wb[n].max_row - 1 for n in wb.sheetnames[1:5]] == [3, 2, 2, 1]
    geral = wb["Recorte geral"]
    assert [c.value for c in geral[1]][:5] == ["Processo", "Nº do auto", "Lavratura", "Ano", "Artigos"]
    assert geral["A2"].value == MASCARA and geral["E2"].value == "50, 60"
