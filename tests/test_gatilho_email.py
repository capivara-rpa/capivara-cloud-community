"""Gatilho 'E-mail com anexo' (IMAP) e o modelo 'Notas fiscais do e-mail para a planilha'."""

from __future__ import annotations

import base64

import pytest

from app import connectors, db, gatilhos, modelos_prontos
from tests.apoio_imap import NFE_XML, CaixaIMAP, mensagem

XML = NFE_XML.encode()


@pytest.fixture
def caixa(monkeypatch):
    caixa = CaixaIMAP()
    monkeypatch.setattr(connectors, "_imap_conectar", caixa.conectar)
    if not db.obter_credencial("imap_teste"):
        db.criar_credencial("imap_teste", "smtp", {"imap_host": "imap.x", "usuario": "u"})
    return caixa


@pytest.fixture
def disparos(monkeypatch):
    """Execuções que o gatilho dispararia (sem rodar o fluxo de verdade)."""
    feitos: list[dict] = []

    def executar(workflow, entrada=None, gatilho=None):
        feitos.append(entrada)
        return {"status": "concluido"}

    monkeypatch.setattr("app.engine.executar_workflow", executar)
    return feitos


def _fluxo(**config) -> dict:
    grafo = {
        "drawflow": {
            "Home": {
                "data": {
                    "1": {
                        "id": 1,
                        "name": "gatilho_email",
                        "data": {
                            "tipo": "gatilho_email",
                            "nome": "E-mail",
                            "config": {"credencial": "imap_teste", "extensoes": ".xml", **config},
                        },
                        "class": "wf-gatilho",
                        "html": "",
                        "typenode": False,
                        "inputs": {},
                        "outputs": {"output_1": {"connections": []}},
                        "pos_x": 100,
                        "pos_y": 100,
                    }
                }
            }
        }
    }
    return db.criar_workflow("Notas do e-mail", "", grafo, ativo=True)


def test_primeira_verificacao_marca_o_ponto_de_partida(caixa, disparos):
    caixa.chegar(mensagem(anexos=[("antiga.xml", XML)]))
    fluxo = _fluxo()
    gatilhos.verificar_gatilhos(fluxo["id"])
    assert disparos == [] and caixa.lidos() == []  # o que já estava lá não dispara

    caixa.chegar(mensagem(anexos=[("nota.xml", XML), ("danfe.pdf", b"%PDF")]))
    caixa.chegar(mensagem(assunto="Reunião", anexos=[]))  # sem XML: não dispara
    gatilhos.verificar_gatilhos(fluxo["id"])
    assert len(disparos) == 1
    entrada = disparos[0]
    assert entrada["de"] == "nfe@fornecedor.com.br" and entrada["assunto"] == "NF-e 1234"
    assert [a["nome"] for a in entrada["anexos"]] == ["nota.xml"]  # só a extensão pedida
    assert base64.b64decode(entrada["anexos"][0]["conteudo"]) == XML
    assert entrada["texto"].startswith("Segue a nota")
    assert caixa.lidos() == [2]  # só o que disparou; o e-mail da reunião segue não lido

    gatilhos.verificar_gatilhos(fluxo["id"])
    assert len(disparos) == 1  # não repete


def test_filtro_de_remetente_e_assunto(caixa, disparos):
    fluxo = _fluxo(remetente="@fornecedor.com.br", assunto_contem="nf-e")
    gatilhos.verificar_gatilhos(fluxo["id"])
    caixa.chegar(mensagem(de="golpe@outro.com", anexos=[("nota.xml", XML)]))
    caixa.chegar(mensagem(assunto="Boleto", anexos=[("nota.xml", XML)]))
    caixa.chegar(mensagem(de="Fornecedor <NFE@FORNECEDOR.COM.BR>", anexos=[("n.XML", XML)]))
    gatilhos.verificar_gatilhos(fluxo["id"])
    assert [e["uid"] for e in disparos] == [3]


def test_processar_existentes_pega_os_nao_lidos(caixa, disparos):
    caixa.chegar(mensagem(anexos=[("lida.xml", XML)]), lido=True)
    caixa.chegar(mensagem(anexos=[("pendente.xml", XML)]))
    fluxo = _fluxo(processar_existentes=True)
    gatilhos.verificar_gatilhos(fluxo["id"])
    assert [e["anexos"][0]["nome"] for e in disparos] == ["pendente.xml"]


def test_sem_marcar_lido_abre_a_pasta_so_para_leitura(caixa, disparos):
    fluxo = _fluxo(marcar_lido=False)
    gatilhos.verificar_gatilhos(fluxo["id"])
    caixa.chegar(mensagem(anexos=[("nota.xml", XML)]))
    gatilhos.verificar_gatilhos(fluxo["id"])  # STORE em pasta só leitura falharia
    assert len(disparos) == 1 and caixa.lidos() == []


def test_pasta_renumerada_recomeca_do_fim(caixa, disparos):
    fluxo = _fluxo()
    caixa.chegar(mensagem(anexos=[("a.xml", XML)]))
    gatilhos.verificar_gatilhos(fluxo["id"])
    caixa.validade = "8"  # servidor renumerou: UIDs antigos não valem mais
    caixa.chegar(mensagem(anexos=[("b.xml", XML)]))
    gatilhos.verificar_gatilhos(fluxo["id"])
    assert disparos == []
    caixa.chegar(mensagem(anexos=[("c.xml", XML)]))
    gatilhos.verificar_gatilhos(fluxo["id"])
    assert [e["anexos"][0]["nome"] for e in disparos] == ["c.xml"]


def test_anexo_grande_e_ignorado(caixa, disparos, monkeypatch):
    monkeypatch.setattr(gatilhos, "LIMITE_ANEXO", 100)
    fluxo = _fluxo()
    gatilhos.verificar_gatilhos(fluxo["id"])
    caixa.chegar(mensagem(anexos=[("enorme.xml", XML), ("ok.xml", b"<a/>")]))
    gatilhos.verificar_gatilhos(fluxo["id"])
    assert [a["nome"] for a in disparos[0]["anexos"]] == ["ok.xml"]
    assert disparos[0]["anexos_ignorados_por_tamanho"] == 1


def test_amostra_ao_rodar_a_mao_e_resumo(caixa):
    config = {"credencial": "imap_teste", "extensoes": "xml", "remetente": "@fornecedor.com.br"}
    with pytest.raises(ValueError, match="Nenhum dos últimos e-mails"):
        gatilhos.amostra("gatilho_email", config)
    caixa.chegar(mensagem(anexos=[("nota.xml", XML)]))
    caixa.chegar(mensagem(assunto="Sem anexo"))
    assert gatilhos.amostra("gatilho_email", config)["assunto"] == "NF-e 1234"
    assert caixa.lidos() == []  # amostra nunca marca como lido
    assert gatilhos.resumo("gatilho_email", config) == (
        "e-mail de @fornecedor.com.br em INBOX · .xml"
    )


def test_modelo_monta_o_fluxo_e_le_a_nota(caixa, monkeypatch):
    linhas = []
    monkeypatch.setattr(
        connectors, "_google_sheets", lambda c: linhas.append(c["valores"][0]) or {"ok": 1}
    )
    if not db.obter_credencial("g_notas"):
        db.criar_credencial("g_notas", "google", {"x": "y"})
    caixa.chegar(mensagem(anexos=[("um.xml", XML), ("dois.xml", XML)]))
    fluxo = modelos_prontos.usar(
        "notas-por-email",
        {"credencial_email": "imap_teste", "credencial_google": "g_notas", "spreadsheet_id": "x"},
    )
    nos = fluxo["grafo"]["drawflow"]["Home"]["data"]
    assert [nos[str(i)]["data"]["tipo"] for i in range(1, 5)] == [
        "gatilho_email",
        "para_cada",
        "capivara_fiscal",
        "google_sheets",
    ]
    assert list(nos["2"]["outputs"]) == ["output_1", "output_2"]
    assert nos["1"]["data"]["config"]["intervalo_minutos"] == 10

    from app.engine import executar_workflow

    execucao = executar_workflow(fluxo, {}, "manual")
    assert execucao["status"] == "concluido", execucao["erro"]
    assert [linha[-1] for linha in linhas] == ["um.xml", "dois.xml"]
    assert linhas[0][1:4] == ["NF-e", "1234", "Fornecedor Capivara Ltda"]
    assert len(linhas[0]) == len(modelos_prontos.COLUNAS_NOTAS)


def test_catalogo_tem_o_gatilho():
    item = connectors.CATALOGO_POR_TIPO["gatilho_email"]
    assert item["conjunto"] == "Gatilhos" and item["entradas"] == 0
    assert {c["nome"] for c in item["campos"]} >= {"credencial", "extensoes", "marcar_lido"}
