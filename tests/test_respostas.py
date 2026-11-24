"""Respostas do formulário sem modelo. Dados fictícios."""
import csv
import json

from agamemnon import respostas, tabela
from tests.test_tabela import MASCARA, NUMERO


def doc(ordem, sei, titulo, unidade="UNID-A", tipo="DOCUMENTO", data="2020-01-01 10:00"):
    return {"ordem": ordem, "sei": sei, "tipo": tipo, "titulo": f"{titulo} ({sei})",
            "tipo_documento": tabela._tipo_documento(f"{titulo} ({sei})"), "unidade": unidade, "data": data}


def andamento(ordem, data_hora, descricao, unidade="UNID-A"):
    return {"ordem": ordem, "data_hora": data_hora, "unidade": unidade, "usuario_cpf": "00000000000",
            "usuario_nome": "Fulano", "descricao": descricao}


def auto(numero="12345", serie="B", **mais):
    base = {c: "" for c in respostas.CAMPOS_GAIJUL}
    base.update({"numero_ai": numero, "serie": serie, "data_lavratura": "2019-05-10", "embargo": "True",
                 "termos_emb": "TERMO01", "apreensao": "False", "julgamento_1a": "HOMOLOGADO",
                 "data_julg_1a": "2021-03-02", "prescrito": "False",
                 "avisos": "Aviso: Possível prescrição, a conferir no processo"})
    base.update(mais)
    return base


def processo(docs, ands, tipo="AUTO DE INFRAÇÃO"):
    return {"processo": MASCARA, "processo_numeros": NUMERO, "tipo_processo": tipo, "documentos": docs, "andamentos": ands}


DOCS = [doc(0, "1000001", "Auto de Infração 12345-B"),
        doc(1, "1000002", "Relatório de Fiscalização 7"),
        doc(2, "1000003", "Termo de Embargo 3"),
        doc(3, "1000004", "Aviso de Recebimento BR000BR - Ofício 4/2020"),
        doc(4, "1000005", "Certidão de Impossibilidade de Notificação 2"),
        doc(5, "1000006", "Edital de Notificação de Alegações Finais 1"),
        doc(6, "1000007", "Relatório Circunstanciado - 1ª Instância 9"),
        doc(7, "1000008", "Decisão de Julgamento 1º Instancia 4"),
        doc(8, "1000009", "Cota n. 12/2021/CAI/PFE-ICMBIO/PGF/AGU", "PFE"),
        doc(9, "1000010", "Despacho Interlocutório 88", "UNID-B", data="2025-02-01 09:00"),
        doc(10, "1000011", "Processo anexado", tipo="PROCESSO_ANEXADO")]
ANDS = [andamento(0, "2019-05-10 08:00", "Processo público gerado"),
        andamento(1, "2021-03-01 10:00", "Assinado Documento 1000008 (Decisão de Julgamento) por Fulano"),
        andamento(2, "2021-04-01 10:00", "Processo recebido na unidade", "PFE"),
        andamento(3, "2025-02-01 09:00", "Gerado documento público 1000010 (Despacho)", "UNID-B"),
        andamento(4, "2025-02-03 11:30", "Assinado Documento 1000010 (Despacho) por Fulano", "UNID-B")]


def test_padroes_de_titulo():
    assert respostas.numeros_auto("Auto de Infração 12345-B (1000001)") == [("12345", "B")]
    assert respostas.numeros_auto("Auto de Infração AI 678 A (1000001)") == [("678", "A")]
    assert respostas.numeros_auto("Auto de Infração nº 901/B") == [("901", "B")]
    assert respostas.numeros_auto("Auto de Infração (1000001)") == []   # o SEI entre parênteses não é o nº
    assert respostas.instancia("Julgamento - 2ª Instância 3") == "2"
    assert respostas.instancia("Decisão de Julgamento 1º Instancia 12") == "1"


def test_responde_com_gaijul_e_contraprova_do_sei():
    r = respostas.responder(processo(DOCS, ANDS), [auto()])
    assert (r["p01_e_auto"], r["p01_docs_faltando"], r["p01_tipo_pelo_resumo"]) == ("sim", "anexos", "")
    assert r["p01_fonte"] == "gaijul+tipo_documento+tipo_processo"
    assert (r["p02_numero_ai"], r["p02_sei_numero_ai"], r["p02_diverge"], r["p02_fonte"]) == ("12345-B", "12345-B", "não", "gaijul")
    assert (r["p03_embargo"], r["p03_termos_embargo"], r["p03_sei_termos_embargo"], r["p03_diverge"]) == ("sim", "TERMO01", 1, "não")
    assert (r["p04_apreensao"], r["p04_diverge"]) == ("não", "não")
    # último documento: maior ordem entre os de tipo DOCUMENTO; data da assinatura nos andamentos
    assert (r["p05_tipo_ultimo_documento"], r["p06_unidade_ultimo_documento"]) == ("Despacho Interlocutório", "UNID-B")
    assert (r["p07_data_ultimo_documento"], r["p07_fonte"]) == ("2025-02-03", "andamentos (assinatura)")
    assert (r["p08_fonte"], r["p09_fonte"], r["p10_fonte"]) == ("pendente: modelo",) * 3
    assert (r["p10_apoio_gaijul_prescrito"], r["p10_apoio_gaijul_aviso_possivel_prescricao"]) == ("não", "sim")
    assert (r["p11_decisao_1a"], r["p11_sei_decisoes_1a"], r["p11_diverge"]) == ("HOMOLOGADO", 1, "não")
    assert (r["p12_decisao_2a"], r["p12_diverge"]) == ("sem julgamento registrado", "não")
    assert (r["p13_data_decisao_1a"], r["p13_sei_data_decisao_1a"], r["p13_diverge"]) == ("2021-03-02", "2021-03-01", "não")
    assert r["p16_indicios"] == "Aviso de Recebimento (AR): 1 | Certidão de Impossibilidade de Notificação: 1"
    assert (r["p16_qtd_indicios"], r["p16_confirmacao"]) == (2, "pendente: modelo")
    assert (r["p17_relatorio_circunstanciado"], r["p17_qtd"]) == ("sim", 1)
    assert r["p18_indicios"] == "Edital de alegações finais: 1"
    assert (r["p19_qtd_intervalos_3anos"], r["p19_maior_intervalo_dias"]) == (1, 1401)
    longo = json.loads(r["p19_intervalos_3anos"])[0]
    assert (longo["inicio"], longo["fim"], longo["unidade"]) == ("2021-04-01 10:00", "2025-02-01 09:00", "UNID-B")
    assert (r["p20_data_lavratura"], r["p20_fonte"]) == ("2019-05-10", "gaijul")
    assert (r["p21_manifestacao_pfe"], r["p21_andamentos_pfe"], r["p21_fonte"]) == ("sim", 1, "titulo+arvore+andamentos")
    assert r["p21_documentos_pfe"] == "Cota: 1"


def test_divergencias_e_mais_de_um_auto():
    autos = [auto("222", "A", embargo="False", termos_emb="", julgamento_1a="", data_julg_1a=""),
             auto("111", "B", data_julg_1a="2023-01-01")]
    r = respostas.responder(processo(DOCS, ANDS), autos)
    assert r["gaijul_autos"] == 2 and r["p02_numero_ai"] == "111-B | 222-A"
    assert r["p02_diverge"] == "sim"   # a árvore tem o 12345-B
    assert r["p11_decisao_1a"] == "HOMOLOGADO | sem julgamento registrado"
    assert r["p03_termos_embargo"] == "TERMO01 | -"
    assert r["p13_diverge"] == "sim"   # 2023-01-01 longe da assinatura de 2021-03-01


def test_auto_com_codigo_alfanumerico():
    docs = [doc(0, "1000001", "Auto de Infração AB12CD34")]
    r = respostas.responder(processo(docs, ANDS), [auto("AB12CD34", "")])
    assert (r["p02_numero_ai"], r["p02_sei_numero_ai"], r["p02_diverge"]) == ("AB12CD34", "AB12CD34", "não")
    r = respostas.responder(processo([doc(0, "1000001", "Auto de Infração 555-A")], ANDS), [auto("ZZ99ZZ99", "")])
    assert r["p02_diverge"] == "sim"


def test_sem_gaijul_responde_pelo_sei_e_sem_nada_fica_vazio():
    r = respostas.responder(processo(DOCS, ANDS, "PROTOCOLO"), [])
    assert (r["p02_numero_ai"], r["p02_fonte"], r["p02_diverge"]) == ("12345-B", "titulo", "")
    assert (r["p03_embargo"], r["p03_fonte"]) == ("sim", "tipo_documento")
    assert r["p11_decisao_1a"] == "há decisão na árvore (1)" and r["p13_fonte"] == "andamentos"
    assert r["p20_data_lavratura"] == "" and r["p20_fonte"] == ""
    vazio = respostas.responder(processo([], [], "INFORMAÇÃO"), [])
    assert (vazio["p01_e_auto"], vazio["p01_tipo_pelo_resumo"]) == ("não", "pendente: modelo")
    assert vazio["p03_embargo"] == "" and vazio["p17_relatorio_circunstanciado"] == "" and vazio["p19_fonte"] == ""
    assert list(vazio) == respostas.COLUNAS


def test_grava_e_conta_cobertura(tmp_path):
    linhas = [respostas.responder(processo(DOCS, ANDS), [auto()]), respostas.responder(processo([], [], "INFORMAÇÃO"), [])]
    arq = tmp_path / "respostas.csv"
    respostas.gravar(linhas, arq)
    with arq.open(encoding="utf-8-sig", newline="") as f:
        lidas = list(csv.DictReader(f, delimiter=";"))
    assert list(lidas[0]) == respostas.COLUNAS and len(lidas) == 2
    cob = {c["pergunta"]: c for c in respostas.cobertura(linhas)}
    assert cob["01"]["respondidos"] == 2 and cob["02"]["fontes"] == {"gaijul": 1}
    assert cob["02"]["divergencias"] == 0 and cob["08"]["respondidos"] == 0 and cob["08"]["pendentes"] == 2
