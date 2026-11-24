"""Tabela de uma linha por processo. Dados fictícios."""
import csv
import json

from agamemnon import tabela

NUMERO, MASCARA = "99999000001202600", "99999.000001/2026-00"


def arv(ordem, sei, titulo, formato="documento_interno", unidade="UNID-A"):
    return {"processo_numeros": NUMERO, "tipo_processo": "AUTO DE INFRAÇÃO", "ordem": str(ordem), "protocolo": sei,
            "id": f"id{sei}", "tipo": "DOCUMENTO", "pasta": "PASTA1", "titulo": titulo, "formato": formato,
            "unidade_sigla": unidade, "assinaturas": "Fulano, Cargo, UNID-A", "coletado_em": "2026-11-23T19:00:00"}


def cat(ordem, sei, titulo, situacao="baixado", formato="documento_interno", **mais):
    return {"ordem": str(ordem), "id_documento": f"id{sei}", "sei": sei, "titulo": titulo, "formato_sei": formato,
            "situacao": situacao, "tipo_arquivo": "documento do SEI", "extensao": ".html", "tamanho_kb": "512.0",
            "paginas": "", "caracteres": "100", "tem_texto": "sim", "ocr": "não precisa", "arquivo": "", "texto": "",
            **mais}


def andamento(ordem, data_hora, descricao, unidade="UNID-A", cpf="00000000000"):
    return {"ordem": str(ordem), "data_hora": data_hora, "unidade": unidade, "usuario_cpf": cpf,
            "usuario_nome": "Fulano", "descricao": descricao, "coletado_em": "2026-11-23T19:20:00"}


HIST = [andamento(0, "05/01/2026 10:00", "Processo público gerado"),
        andamento(1, "05/01/2026 10:05", "Gerado documento público 1000001 (Ofício)"),
        andamento(2, "09/03/2026 15:30", "Registro de documento externo público 1000002 (Anexo)", "UNID-B", "11111111111"),
        andamento(3, "10/03/2026 08:00", "Assinado Documento 1000001 (Ofício) por Fulano")]


def test_linha_junta_arvore_catalogo_e_historico():
    l = tabela.linha(NUMERO, MASCARA, "Caixa Fictícia",
                     [arv(0, "1000001", "Ofício 12 (1000001)"), arv(1, "1000002", "Anexo (1000002)", "documento_pdf", "UNID-B")],
                     HIST,
                     [cat(0, "1000001", "Ofício 12 (1000001)"),
                      cat(1, "1000002", "Anexo (1000002)", "NÃO OBTEVE ACESSO", "documento_pdf", tamanho_kb="", caracteres="",
                          tem_texto="", ocr="", tipo_arquivo="", extensao=""),
                      cat(2, "1000003", "Despacho (1000003)")])
    assert (l["ano"], l["prefixo_protocolo"], l["tipo_processo"]) == ("2026", "99999", "AUTO DE INFRAÇÃO")
    # a data do documento é a do primeiro andamento que o cita, e não a da assinatura
    assert [d["data"] for d in l["documentos"]] == ["2026-01-05 10:05", "2026-03-09 15:30", ""]
    assert (l["data_primeiro_documento"], l["data_ultimo_documento"], l["documentos_sem_data"]) == (
        "2026-01-05 10:05", "2026-03-09 15:30", 1)
    # o terceiro só existe no catálogo, e entra mesmo assim
    assert (l["qtd_documentos"], l["baixados"], l["inacessiveis"], l["inacessiveis_pct"]) == (3, 2, 1, 33.3)
    assert l["situacoes"] == {"baixado": 2, "inacessível: sem acesso pela caixa": 1}
    assert l["tamanho_mb"] == 1.0 and l["formatos"] == {"documento_interno": 2, "documento_pdf": 1}
    assert (l["qtd_andamentos"], l["qtd_unidades"], l["qtd_usuarios"]) == (4, 2, 2)
    assert (l["data_primeiro_andamento"], l["data_ultimo_andamento"]) == ("2026-01-05 10:00", "2026-03-10 08:00")
    assert (l["dias_de_vida"], l["dias_sem_andamento"]) == (64, 258)


def test_processo_sem_nada_e_gravacao_com_json_na_celula(tmp_path):
    vazio = tabela.linha(NUMERO, MASCARA, "Caixa Fictícia", [], [], [])
    assert vazio["qtd_documentos"] == 0 and vazio["documentos"] == [] and vazio["data_primeiro_documento"] == ""
    cheio = tabela.linha(NUMERO, MASCARA, "Caixa Fictícia", [arv(0, "1000001", "Ofício; com \"aspas\"")], HIST, [])
    assert cheio["documentos"][0]["situacao"] == "fora do catálogo"
    arq = tmp_path / "tabela.csv"
    tabela.gravar([vazio, cheio], arq)
    with arq.open(encoding="utf-8-sig", newline="") as f:
        lidas = list(csv.DictReader(f, delimiter=";"))
    assert list(lidas[0]) == tabela.COLUNAS and len(lidas) == 2
    assert json.loads(lidas[1]["documentos"])[0]["titulo"] == "Ofício; com \"aspas\""
    assert len(json.loads(lidas[1]["andamentos"])) == 4
