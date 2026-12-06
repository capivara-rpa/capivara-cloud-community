from __future__ import annotations

import pytest

from app import connectors, db, modelos_prontos
from app.connectors import executar, numero_whatsapp
from app.engine import executar_workflow
from app.modelos_fichas import FICHAS


class RespostaFalsa:
    def __init__(self, dados, status_code=200):
        self.dados = dados
        self.status_code = status_code
        self.text = str(dados)

    def json(self):
        return self.dados


@pytest.fixture
def whatsapp(monkeypatch):
    if not db.obter_credencial("wa_teste"):
        db.criar_credencial("wa_teste", "whatsapp", {"token": "EAAG-x", "phone_number_id": "555"})
    enviados = []

    def post(url, headers=None, json=None, timeout=None):
        enviados.append({"url": url, "headers": headers, "json": json})
        return RespostaFalsa({"messages": [{"id": "wamid.1", "message_status": "accepted"}]})

    monkeypatch.setattr(connectors.httpx, "post", post)
    return enviados


# --------------------------------------------------------------------------- WhatsApp oficial


def test_numero_whatsapp_normaliza_brasileiro():
    assert numero_whatsapp("(11) 98888-7777") == "5511988887777"
    assert numero_whatsapp("+55 21 3333-4444") == "552133334444"
    assert numero_whatsapp("+1 415 555 0100", normalizar_br=False) == "14155550100"
    with pytest.raises(ValueError):
        numero_whatsapp("123")


def test_whatsapp_envia_template_aprovado_pela_cloud_api(whatsapp):
    saida = executar(
        "whatsapp",
        {
            "credencial": "wa_teste",
            "acao": "template",
            "para": "{{ entrada.telefone }}",
            "template": "confirmacao_pedido",
            "idioma": "pt_BR",
            "parametros": "{{ entrada.nome }}\n{{ entrada.id }}\n",
        },
        {"entrada": {"telefone": "(11) 98888-7777", "nome": "Ana", "id": 42}},
    )
    assert saida.pop("envio_id") and saida == {
        "enviado": True,
        "id": "wamid.1",
        "status": "accepted",
        "para": "5511988887777",
        "tipo": "template",
    }
    pedido = whatsapp[0]
    assert pedido["url"] == "https://graph.facebook.com/v23.0/555/messages"
    assert pedido["headers"] == {"Authorization": "Bearer EAAG-x"}
    assert pedido["json"] == {
        "messaging_product": "whatsapp",
        "to": "5511988887777",
        "type": "template",
        "template": {
            "name": "confirmacao_pedido",
            "language": {"code": "pt_BR"},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": "Ana"},
                        {"type": "text", "text": "42"},
                    ],
                }
            ],
        },
    }


def test_whatsapp_sem_acao_continua_mandando_texto(whatsapp):
    executar("whatsapp", {"credencial": "wa_teste", "para": "5511988887777", "texto": "Oi"}, {})
    assert whatsapp[0]["json"]["type"] == "text"
    assert whatsapp[0]["json"]["text"] == {"body": "Oi"}


def test_whatsapp_explica_erro_da_janela_de_24h(monkeypatch):
    if not db.obter_credencial("wa_teste"):
        db.criar_credencial("wa_teste", "whatsapp", {"token": "EAAG-x", "phone_number_id": "555"})
    erro = {"error": {"code": 131047, "message": "Re-engagement message"}}
    monkeypatch.setattr(connectors.httpx, "post", lambda *a, **k: RespostaFalsa(erro, 400))
    with pytest.raises(ValueError, match="24h"):
        executar(
            "whatsapp",
            {"credencial": "wa_teste", "acao": "texto", "para": "11988887777", "texto": "Oi"},
            {},
        )


# --------------------------------------------------------------------------- modelos


def test_modelos_originais_continuam_no_catalogo():
    ids = {modelo["id"] for modelo in modelos_prontos.MODELOS}
    situacoes = [
        "novo-cliente",
        "nova-compra",
        "pedido-nao-pago",
        "sem-comprar",
        "atualizacao-pedido",
        "avaliacao-pos-entrega",
        "cobranca-pix",
        "conta-a-vencer",
        "inadimplencia",
        "chamado-aberto",
        "lembrete-horario",
    ]
    unicos = {"admissao", "planilha-para-banco", "banco-para-planilha"}
    assert {f"{s}-{c}" for s in situacoes for c in ("email", "whatsapp")} | unicos <= ids
    areas = [modelo["area"] for modelo in modelos_prontos.MODELOS]
    assert areas == sorted(areas, key=modelos_prontos.AREAS.index)
    assert set(areas) == set(modelos_prontos.AREAS)
    for modelo in modelos_prontos.MODELOS:
        if modelo["canal"] == "whatsapp":
            assert modelo["whatsapp_template"]["nome"]
            assert "{{1}}" in modelo["whatsapp_template"]["corpo"]


def test_parametros_validos_exige_obrigatorios_e_colunas_seguras():
    modelo = modelos_prontos.MODELOS_POR_ID["novo-cliente-email"]
    with pytest.raises(ValueError, match="Conexão do banco"):
        modelos_prontos.parametros_validos(modelo, {})
    with pytest.raises(ValueError, match="letras"):
        modelos_prontos.parametros_validos(
            modelo,
            {"credencial_banco": "b", "credencial_email": "e", "coluna_email": "email }} x"},
        )


def test_mensagem_padrao_acompanha_as_colunas_escolhidas():
    grafo = modelos_prontos.montar(
        "nova-compra-email",
        {
            "credencial_banco": "b",
            "credencial_email": "e",
            "coluna_nome": "nome_completo",
            "coluna_id_pedido": "numero",
            "coluna_email": "e_mail",
        },
    )
    nos = grafo["drawflow"]["Home"]["data"]
    assert [nos[i]["data"]["tipo"] for i in ("1", "2", "3")] == [
        "gatilho_banco",
        "banco_dados",
        "email",
    ]
    email = nos["3"]["data"]["config"]
    assert email["para"] == "{{ passos.2.registro.e_mail }}"
    assert "{{ entrada.numero }}" in email["assunto"]
    assert "{{ passos.2.registro.nome_completo }}" in email["corpo"]
    assert nos["2"]["data"]["config"]["parar_se_vazio"] == "e_mail"


def test_modelos_funcionam_ponta_a_ponta_no_banco_de_exemplo(whatsapp, monkeypatch):
    modelos_prontos.criar_banco_exemplo()
    for nome, tipo in [("smtp_teste", "smtp"), ("pp_teste", "pushinpay"), ("g_teste", "google")]:
        if not db.obter_credencial(nome):
            db.criar_credencial(nome, tipo, {"x": "y"})
    enviados = []
    monkeypatch.setattr(
        connectors, "_email_enviar", lambda c, *_resto: enviados.append(("email", c)) or {"ok": 1}
    )
    monkeypatch.setattr(connectors, "_teams", lambda c: enviados.append(("teams", c)) or {"ok": 1})
    monkeypatch.setattr(
        connectors,
        "executar_pushinpay",
        lambda c: enviados.append(("pix", c)) or {"json": {"id": "tx", "qr_code": "PIXCOPIA"}},
    )
    planilha = [
        ["Nome", "E-mail", "Cargo", "Início", "Telefone"],
        ["Gabi Melo", "gabi@ex.com", "Analista", "10/12/2026", "11999990000"],
    ]

    def sheets(config):
        if config.get("acao") == "read":
            return {"valores": planilha}
        enviados.append(("sheets", config))
        return {"ok": 1}

    monkeypatch.setattr(connectors, "_google_sheets", sheets)
    from tests.apoio_imap import NFE_XML, CaixaIMAP, mensagem

    caixa = CaixaIMAP([mensagem(anexos=[("nota.xml", NFE_XML.encode())])])
    monkeypatch.setattr(connectors, "_imap_conectar", caixa.conectar)
    valores = {
        "credencial_banco": modelos_prontos.CREDENCIAL_EXEMPLO,
        "credencial_email": "smtp_teste",
        "credencial_whatsapp": "wa_teste",
        "credencial_pushinpay": "pp_teste",
        "credencial_google": "g_teste",
        "spreadsheet_id": "abc",
        "webhook_teams": "https://exemplo.webhook.office.com/x",
    }
    do_catalogo = {ficha.id for ficha in FICHAS}  # testados em test_modelos_catalogo.py
    for modelo in modelos_prontos.MODELOS:
        if modelo["situacao"] in do_catalogo | {"regua-cobranca"}:
            continue  # a régua pausa nas esperas: testada em test_regua_cobranca.py
        workflow = modelos_prontos.usar(modelo["id"], valores)
        assert workflow["ativo"] is False
        execucao = executar_workflow(workflow, {}, "manual")
        assert execucao["status"] == "concluido", (modelo["id"], execucao["erro"])

    emails = [c for tipo, c in enviados if tipo == "email"]
    assert len(emails) == 12 and len(whatsapp) == 11
    assert all("@" in config["para"] for config in emails)
    assert all(pedido["json"]["to"].startswith("55") for pedido in whatsapp)

    def variaveis(nome):
        pedido = next(p for p in whatsapp if p["json"]["template"]["name"] == nome)
        return [v["text"] for v in pedido["json"]["template"]["components"][0]["parameters"]]

    assert variaveis("sentimos_sua_falta") == ["Bruno Lima", "Minha Loja", "VOLTEI10"]
    assert variaveis("pix_pedido") == ["Carla Dias", "5", "120.0", "PIXCOPIA"]
    assert variaveis("aviso_atraso")[0] == "Bruno Lima"
    assert variaveis("lembrete_horario")[0] == "Fábio Nunes"
    pix = [c for tipo, c in enviados if tipo == "pix"]
    assert pix[0]["valor"] == 120.0 and pix[0]["descricao"] == "Pedido 5"
    teams = next(c for tipo, c in enviados if tipo == "teams")
    assert "Gabi Melo (Analista)" in teams["texto"]
    planilhas = [c["valores"][0] for tipo, c in enviados if tipo == "sheets"]
    assert [5, 3, 120.0, "aguardando_pagamento"] in planilhas
    nota = next(linha for linha in planilhas if "NF-e" in linha)
    assert nota[:5] == [
        "2026-11-03T10:15:00",
        "NF-e",
        "1234",
        "Fornecedor Capivara Ltda",
        "11222333000181",
    ]
    assert nota[6] == 50.0 and nota[-2:] == ["nfe@fornecedor.com.br", "nota.xml"]


def test_planilha_para_banco_monta_insert_seguro():
    base = {"credencial_banco": "b", "credencial_google": "g", "spreadsheet_id": "x"}
    grafo = modelos_prontos.montar(
        "planilha-para-banco",
        {**base, "tabela_destino": "leads", "mapeamento": "nome = Nome completo\n\nemail = E-mail"},
    )
    gravar = grafo["drawflow"]["Home"]["data"]["2"]["data"]["config"]
    assert gravar["sql"] == "INSERT INTO leads (nome, email) VALUES (?, ?)"
    assert gravar["parametros"] == ["{{ entrada.Nome completo }}", "{{ entrada.E-mail }}"]
    for ruim in ("nome; DROP TABLE x = Nome", "nome = Nome}}", "sem_igual"):
        with pytest.raises(ValueError):
            modelos_prontos.montar("planilha-para-banco", {**base, "mapeamento": ruim})


# --------------------------------------------------------------------------- API


def test_api_de_modelos_gatilhos_e_bancos(cliente):
    modelos = cliente.get("/api/modelos")
    assert modelos.status_code == 200 and len(modelos.json()) == 142

    exemplo = cliente.post("/api/modelos/banco-exemplo")
    assert exemplo.status_code == 201, exemplo.text
    credencial = exemplo.json()["credencial"]

    tabelas = cliente.post("/api/bancos/tabelas", json={"credencial": credencial})
    assert tabelas.status_code == 200 and {"clientes", "pedidos"} <= set(tabelas.json()["tabelas"])
    colunas = cliente.post(
        "/api/bancos/colunas", json={"credencial": credencial, "tabela": "pedidos"}
    )
    assert "status" in [c["nome"] for c in colunas.json()["colunas"]]

    faltando = cliente.post("/api/modelos/novo-cliente-email/usar", json={"parametros": {}})
    assert faltando.status_code == 400
    criado = cliente.post(
        "/api/modelos/novo-cliente-email/usar",
        json={
            "nome": "Boas-vindas da loja",
            "parametros": {"credencial_banco": credencial, "credencial_email": "smtp_x"},
        },
    )
    assert criado.status_code == 201, criado.text
    workflow = criado.json()
    assert workflow["nome"] == "Boas-vindas da loja" and workflow["ativo"] is False

    lista = {item["workflow_id"]: item for item in cliente.get("/api/gatilhos").json()}
    assert lista[workflow["id"]]["resumo"] == "novo registro em clientes"
    verificado = cliente.post(f"/api/gatilhos/{workflow['id']}/verificar")
    assert verificado.status_code == 200 and verificado.json()["disparos"] == 0
    assert cliente.post(f"/api/gatilhos/{workflow['id']}/reiniciar").status_code == 200
    assert cliente.post("/api/modelos/nao-existe/usar", json={}).status_code == 404


def test_api_de_bancos_recusa_credencial_de_outro_tipo(cliente):
    if not db.obter_credencial("smtp_tipo"):
        db.criar_credencial("smtp_tipo", "smtp", {"host": "x"})
    resposta = cliente.post("/api/bancos/tabelas", json={"credencial": "smtp_tipo"})
    assert resposta.status_code == 400
