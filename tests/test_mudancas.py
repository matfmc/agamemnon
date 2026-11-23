"""O que mudou entre duas coletas. Dados fictícios."""
import csv

from agamemnon.mudancas import Mudancas, ler_csv

ARV = {"protocolo": "99999.000001/2026-00", "numero": "99999000001202600", "coletado_em": "2026-11-24T09:00:00"}


def doc(i, titulo, formato="documento_pdf", acesso="sim"):
    return {"id": i, "titulo": titulo, "formato": formato, "acesso": acesso}


def test_documentos_novos_que_sairam_e_que_mudaram():
    antes = [{"id": "1", "titulo": "Ofício 1", "formato": "documento_interno", "acesso": "sim", "coletado_em": "2026-11-23T18:00:00"},
             {"id": "2", "titulo": "Despacho 2", "formato": "documento_interno", "acesso": "sim"},
             {"id": "3", "titulo": "Sem a coluna acesso", "formato": "documento_pdf"}]
    m = Mudancas()
    m.documentos(ARV, antes, [doc(1, "Ofício 1", "documento_cancelado", "NÃO OBTEVE ACESSO"), doc(3, "Sem a coluna acesso"),
                              doc(4, "Relatório 4")])
    assert sorted((l["mudanca"], l["identificador"]) for l in m.linhas) == [
        ("documento mudou (acesso)", "1"), ("documento mudou (formato)", "1"), ("documento novo", "4"),
        ("documento saiu da árvore", "2")]
    assert m.linhas[0]["coleta_anterior"] == "2026-11-23T18:00:00" and m.linhas[0]["coleta_atual"] == "2026-11-24T09:00:00"
    assert m.resumo().startswith("1 processo mudou")


def test_andamentos_novos_e_processo_novo(tmp_path):
    linha = lambda i: {"data_hora": f"0{i}/01/2026 10:00", "unidade": "UNID", "usuario_nome": "Fulano", "descricao": f"passo {i}"}
    m = Mudancas()
    m.andamentos("99999.000001/2026-00", "99999000001202600", [linha(1)], [linha(1), linha(2), linha(3)], "agora")
    m.andamentos("99999.000002/2026-00", "99999000002202600", None, [linha(1)], "agora")
    m.andamentos("99999.000003/2026-00", "99999000003202600", [linha(1)], [linha(1)], "agora")
    assert [(l["processo_numeros"][-9:-6], l["mudanca"], l["identificador"]) for l in m.linhas] == [
        ("001", "andamento novo", "02/01/2026 10:00"), ("001", "andamento novo", "03/01/2026 10:00"), ("002", "processo novo", "")]
    arq = m.gravar(tmp_path, "historicos")
    assert len(ler_csv(arq)) == 3 and ler_csv(tmp_path / "nao-existe.csv") is None
    assert Mudancas().gravar(tmp_path, "x") is None and Mudancas().resumo() == "nada mudou desde a coleta anterior"
