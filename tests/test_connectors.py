from __future__ import annotations

import base64
import json

import pytest

from app import connectors
from app.connectors import executar


class RespostaSapFalsa:
    def __init__(self, dados, status_code=200):
        self.dados = dados
        self.status_code = status_code
        self.text = json.dumps(dados)
        self.headers = {"content-type": "application/json"}

    def json(self):
        return self.dados


def test_log_retorna_mensagem():
    saida = executar("log", {"mensagem": "Olá, Capivara!"}, {})
    assert saida["mensagem"] == "Olá, Capivara!"


def test_condicao_verdadeira_e_falsa():
    assert executar("condicao", {"campo": "a", "operador": "==", "valor": "a"}, {})[
        "resultado"
    ] is True
    assert executar("condicao", {"campo": "a", "operador": "!=", "valor": "a"}, {})[
        "resultado"
    ] is False


def test_json_faz_parse_e_extrai_caminho():
    lido = executar("json", {"acao": "parse", "texto": '{"a": 1, "b": 2}'}, {})
    assert lido["resultado"] == {"a": 1, "b": 2}

    extraido = executar(
        "json",
        {"acao": "extrair", "texto": '{"cliente": {"nome": "Arthur"}}', "caminho": "cliente.nome"},
        {},
    )
    assert extraido["resultado"] == "Arthur"


def test_http_bloqueia_localhost_por_padrao():
    with pytest.raises(ValueError, match="local|privad|permitid"):
        executar("http", {"url": "http://127.0.0.1:8787/api/health"}, {})


def test_variavel_define_consulta_remove_e_lista():
    contexto = {}
    definido = executar(
        "variavel",
        {"acao": "definir", "nome": "cliente", "valor": "Ana"},
        contexto,
    )
    assert definido["valor"] == "Ana"
    assert contexto["vars"]["cliente"] == "Ana"

    obtido = executar("variavel", {"acao": "obter", "nome": "cliente"}, contexto)
    assert obtido["valor"] == "Ana"

    listado = executar("variavel", {"acao": "listar"}, contexto)
    assert listado["variaveis"] == {"cliente": "Ana"}

    removido = executar("variavel", {"acao": "remover", "nome": "cliente"}, contexto)
    assert removido["removido"] is True
    assert contexto["vars"] == {}


def test_transformar_texto_lista_data_numero_json_base64_e_hash():
    assert executar("transformar", {"acao": "texto_slug", "entrada": "São Paulo!"}, {})[
        "resultado"
    ] == "sao-paulo"
    assert executar(
        "transformar",
        {"acao": "texto_substituir", "entrada": "Oi mundo", "valor": "mundo", "valor2": "Capivara"},
        {},
    )["resultado"] == "Oi Capivara"

    filtrados = executar(
        "transformar",
        {
            "acao": "lista_filtrar",
            "entrada": [{"uf": "SP"}, {"uf": "RJ"}],
            "caminho": "uf",
            "operador": "==",
            "valor": "SP",
        },
        {},
    )
    assert filtrados["resultado"] == [{"uf": "SP"}]

    assert executar(
        "transformar",
        {"acao": "lista_somar", "entrada": [1, 2, 3.5]},
        {},
    )["resultado"] == 6.5
    assert executar(
        "transformar",
        {"acao": "lista_contar", "entrada": "[1, 2, 3]"},
        {},
    )["resultado"] == 3
    assert executar(
        "transformar",
        {"acao": "data_formatar", "entrada": "2026-11-17", "formato": "%d/%m/%Y"},
        {},
    )["resultado"] == "17/11/2026"
    assert executar(
        "transformar",
        {"acao": "numero_formatar", "entrada": 1234.5, "quantidade": 2},
        {},
    )["resultado"] == "1.234,50"
    assert executar(
        "transformar",
        {"acao": "json_parse", "entrada": '{"a": 1}'},
        {},
    )["resultado"] == {"a": 1}
    assert executar(
        "transformar",
        {
            "acao": "json_extrair",
            "entrada": '{"cliente": {"nome": "Ana"}}',
            "caminho": "cliente.nome",
        },
        {},
    )["resultado"] == "Ana"
    assert executar(
        "transformar",
        {"acao": "base64_codificar", "entrada": "Capivara"},
        {},
    )["resultado"] == "Q2FwaXZhcmE="
    assert executar(
        "transformar",
        {"acao": "base64_decodificar", "entrada": "Q2FwaXZhcmE="},
        {},
    )["resultado"] == "Capivara"
    assert len(
        executar("transformar", {"acao": "hash_sha256", "entrada": "Capivara"}, {})[
            "resultado"
        ]
    ) == 64


def test_catalogo_tem_conjuntos_logos_e_campos_condicionais():
    from app.connectors import CATALOGO

    por_tipo = {item["tipo"]: item for item in CATALOGO}
    assert len(CATALOGO) == 94
    assert por_tipo["microsoft_graph_excel"]["conjunto"] == "Microsoft 365"
    assert por_tipo["microsoft_graph_excel"]["logo"].endswith("microsoftexcel.svg")
    assert por_tipo["email"]["logo"].endswith("email.svg")
    assert por_tipo["variavel"]["conjunto"] == "Variáveis"
    assert por_tipo["gitlab"]["conjunto"] == "Git"
    assert por_tipo["google_drive"]["conjunto"] == "Google Workspace"
    assert por_tipo["hubspot"]["conjunto"] == "CRM"
    assert por_tipo["utilidades_br"]["conjunto"] == "Dados"

    acao = next(campo for campo in por_tipo["email"]["campos"] if campo["nome"] == "acao")
    assert "listar" in acao["opcoes"]
    para = next(campo for campo in por_tipo["email"]["campos"] if campo["nome"] == "para")
    assert para["mostrar_se"] == {"acao": ["enviar"]}
    pasta = next(campo for campo in por_tipo["email"]["campos"] if campo["nome"] == "pasta")
    assert "listar" in pasta["mostrar_se"]["acao"]


def test_microsoft_graph_exige_credencial():
    with pytest.raises(ValueError, match="credencial Microsoft 365"):
        executar("microsoft_graph_email", {"para": "a@b.com"}, {})
    with pytest.raises(ValueError, match="credencial Microsoft 365"):
        executar("microsoft_graph_excel", {"acao": "ler"}, {})


def test_microsoft_graph_email_monta_payload(monkeypatch):
    import httpx

    from app import connectors, db

    db.criar_credencial(
        "graph_teste",
        "microsoft_graph",
        {
            "tenant_id": "tenant",
            "client_id": "client",
            "client_secret": "segredo",
            "usuario": "automacao@empresa.com",
        },
    )
    chamadas = {}

    def post_falso(url, **kwargs):
        chamadas["token"] = (url, kwargs)
        return httpx.Response(200, json={"access_token": "token-teste"})

    def request_falso(metodo, url, **kwargs):
        chamadas["pedido"] = (metodo, url, kwargs)
        return httpx.Response(202, json={})

    monkeypatch.setattr(connectors.httpx, "post", post_falso)
    monkeypatch.setattr(connectors.httpx, "request", request_falso)

    saida = executar(
        "microsoft_graph_email",
        {
            "credencial": "graph_teste",
            "para": "cliente@empresa.com",
            "assunto": "Relatório",
            "corpo": "<b>Oi</b>",
            "html": "sim",
        },
        {},
    )
    assert saida["enviado"] is True
    assert chamadas["token"][0].endswith("/tenant/oauth2/v2.0/token")
    metodo, url, kwargs = chamadas["pedido"]
    assert metodo == "POST"
    assert url.endswith("/users/automacao@empresa.com/sendMail")
    assert kwargs["headers"]["Authorization"] == "Bearer token-teste"
    mensagem = kwargs["json"]["message"]
    assert mensagem["subject"] == "Relatório"
    assert mensagem["body"] == {"contentType": "HTML", "content": "<b>Oi</b>"}
    assert mensagem["toRecipients"][0]["emailAddress"]["address"] == "cliente@empresa.com"


def test_catalogo_ampliado_tem_perfis_rest_e_novos_conjuntos():
    from app.connectors import CATALOGO, REST_PERFIS

    tipos = {item["tipo"] for item in CATALOGO}
    assert len(REST_PERFIS) == 24
    assert {
        "gitlab",
        "bitbucket",
        "github_issues",
        "github_actions",
        "git_release",
        "jira",
        "google_drive",
        "google_docs",
        "google_gmail",
        "google_calendar",
        "google_tasks",
        "google_contacts",
        "google_forms",
        "google_bigquery",
        "microsoft_graph_users",
        "microsoft_graph_groups",
        "microsoft_graph_sharepoint",
        "microsoft_graph_planner",
        "microsoft_graph_todo",
        "microsoft_webhook",
        "zoom",
        "calendly",
        "pipedrive",
        "hubspot",
        "renderizar_template",
        "validar_variaveis",
        "mesclar_dados",
        "mapear_valores",
        "tabela_decisao",
        "utilidades_br",
        "sap_document_ai",
    } <= tipos


def test_novos_conectores_locais_de_variaveis_e_dados():
    contexto = {"vars": {"nome": "Ana"}}
    assert executar("renderizar_template", {"modelo": "Olá, {{ vars.nome }}!"}, contexto)[
        "resultado"
    ] == "Olá, Ana!"

    validado = executar("validar_variaveis", {"nomes": "nome, cpf", "falhar": False}, contexto)
    assert validado["ok"] is False
    assert validado["faltando"] == ["cpf"]

    mesclado = executar(
        "mesclar_dados", {"destino": '{"a": 1}', "origem": '{"b": 2}'}, {}
    )
    assert mesclado["resultado"] == {"a": 1, "b": 2}

    mapeado = executar(
        "mapear_valores",
        {"valor": "SP", "mapeamento": '{"SP": "São Paulo"}', "padrao": "Outro"},
        {},
    )
    assert mapeado["resultado"] == "São Paulo"

    decidido = executar(
        "tabela_decisao",
        {
            "entrada": '{"uf": "SP"}',
            "regras": '[{"quando":{"uf":"SP"},"entao":"Aprovado"}]',
            "padrao": "Rejeitado",
        },
        {},
    )
    assert decidido["resultado"] == "Aprovado"

    assert executar("utilidades_br", {"acao": "cpf_validar", "valor": "529.982.247-25"}, {})[
        "resultado"
    ] is True
    assert executar("utilidades_br", {"acao": "cep_formatar", "valor": "01310100"}, {})[
        "resultado"
    ] == "01310-100"


def test_conector_rest_generico_monta_pedido(monkeypatch):
    import httpx

    from app import connectors

    chamadas = {}

    class ClienteFalso:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def request(self, **kwargs):
            chamadas["pedido"] = kwargs
            return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(connectors.httpx, "Client", ClienteFalso)
    saida = executar(
        "microsoft_webhook",
        {
            "base_url": "https://example.com/webhook",
            "titulo": "Capivara",
            "texto": "Funcionou",
        },
        {},
    )

    assert saida["status"] == 200
    assert saida["json"] == {"ok": True}
    pedido = chamadas["pedido"]
    assert pedido["method"] == "POST"
    assert pedido["url"] == "https://example.com/webhook"
    assert pedido["json"]["title"] == "Capivara"
    assert pedido["json"]["text"] == "Funcionou"


def test_conector_rest_exige_credencial_quando_configurado():
    with pytest.raises(ValueError, match="credencial com token"):
        executar("gitlab", {"projeto": "grupo/projeto"}, {})


def test_conector_graph_generico_usa_novo_perfil(monkeypatch):
    import httpx

    from app import connectors, db

    db.criar_credencial(
        "graph_usuarios_teste",
        "microsoft_graph",
        {
            "tenant_id": "tenant",
            "client_id": "client",
            "client_secret": "segredo",
        },
    )

    def post_falso(url, **kwargs):
        return httpx.Response(200, json={"access_token": "token-teste"})

    chamadas = {}

    class ClienteFalso:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def request(self, **kwargs):
            chamadas["pedido"] = kwargs
            return httpx.Response(200, json={"value": []})

    monkeypatch.setattr(connectors.httpx, "post", post_falso)
    monkeypatch.setattr(connectors.httpx, "Client", ClienteFalso)
    saida = executar("microsoft_graph_users", {"credencial": "graph_usuarios_teste"}, {})

    assert saida["json"] == {"value": []}
    pedido = chamadas["pedido"]
    assert pedido["url"] == "https://graph.microsoft.com/v1.0/users"
    assert pedido["headers"]["Authorization"] == "Bearer token-teste"


def test_sap_document_ai_extrai_documento(monkeypatch):
    chamadas = {"get": [], "request": []}
    credencial = {
        "dados": {
            "client_id": "id-sap",
            "client_secret": "segredo-sap",
            "token_url": "https://auth.exemplo.com/oauth/token",
            "api_url": "https://sap.exemplo.com",
        }
    }
    monkeypatch.setattr(
        connectors,
        "obter_credencial",
        lambda nome, mascarar_dados=False: credencial,
    )

    def get_falso(url, **kwargs):
        chamadas["get"].append((url, kwargs))
        return RespostaSapFalsa({"access_token": "tok-sap"})

    respostas = [
        RespostaSapFalsa({"id": "job-123", "status": "PENDING"}),
        RespostaSapFalsa({"id": "job-123", "status": "DONE", "headerFields": {}}),
    ]

    def request_falso(metodo, url, **kwargs):
        chamadas["request"].append((metodo, url, kwargs))
        return respostas.pop(0)

    monkeypatch.setattr(connectors.httpx, "get", get_falso)
    monkeypatch.setattr(connectors.httpx, "request", request_falso)
    monkeypatch.setattr(connectors.time, "sleep", lambda _segundos: None)

    saida = executar(
        "sap_document_ai",
        {
            "acao": "extrair_documento",
            "credencial": "sap",
            "arquivo_base64": base64.b64encode(b"%PDF teste").decode(),
            "arquivo_nome": "nota.pdf",
            "cliente_id": "cliente-teste",
            "tipo_documento": "invoice",
            "campos_cabecalho": ["documentNumber", "grossAmount"],
            "tentativas": 2,
            "intervalo": 0,
        },
        {},
    )

    assert saida["status"] == "DONE"
    assert saida["id_job"] == "job-123"
    assert chamadas["get"][0][1]["auth"] == ("id-sap", "segredo-sap")
    envio = chamadas["request"][0]
    assert envio[1].endswith("/document-information-extraction/v1/document/jobs")
    opcoes = json.loads(envio[2]["data"]["options"])
    assert opcoes["clientId"] == "cliente-teste"
    assert opcoes["extraction"]["headerFields"] == ["documentNumber", "grossAmount"]
    consulta = chamadas["request"][1]
    assert consulta[1].endswith("/document/jobs/job-123")
    assert consulta[2]["params"] == {"extractedValues": "true"}


def test_sap_document_ai_token_nunca_devolve_segredo(monkeypatch):
    credencial = {
        "dados": {
            "client_id": "id-sap",
            "client_secret": "segredo-sap",
            "token_url": "https://auth.exemplo.com/oauth/token",
            "api_url": "https://sap.exemplo.com",
        }
    }
    monkeypatch.setattr(
        connectors,
        "obter_credencial",
        lambda nome, mascarar_dados=False: credencial,
    )

    def get_falso(url, **kwargs):
        return RespostaSapFalsa({"access_token": "tok-sap"})

    monkeypatch.setattr(connectors.httpx, "get", get_falso)

    saida = executar("sap_document_ai", {"acao": "token", "credencial": "sap"}, {})
    assert saida["token"] == "********"
    assert "segredo-sap" not in json.dumps(saida)
    assert "tok-sap" not in json.dumps(saida)


def test_smtp_inalcancavel_explica_host_e_porta(monkeypatch):
    import smtplib

    from app import connectors as modulo

    def falha(*args, **kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(smtplib, "SMTP", falha)
    with pytest.raises(ValueError, match="smtp.exemplo.com:587 \\(tempo esgotado\\)"):
        modulo._smtp_conectar({"host": "smtp.exemplo.com", "porta": 587, "usuario": "u"})
