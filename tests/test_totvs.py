"""Conector TOTVS — fornecedores (sem rede)."""

from __future__ import annotations

import json

import pytest

from app import totvs
from app.connectors import CATALOGO_POR_TIPO, executar

URL = "https://protheus.exemplo.com/rest"
API = f"{URL}/api/crm/v1/customerVendor"


class Resposta:
    def __init__(self, dados=None, status=200):
        self.dados = {} if dados is None else dados
        self.status_code = status
        self.text = json.dumps(self.dados)
        self.content = self.text.encode()

    def json(self):
        return self.dados


@pytest.fixture
def totvs_falso(monkeypatch):
    estado = {
        "cred": {"url": URL + "/", "usuario": "admin", "senha": "s3", "tenant": "01,01"},
        "respostas": [],
        "chamadas": [],
    }
    monkeypatch.setattr(
        totvs, "obter_credencial", lambda nome, mascarar_dados=False: {"dados": estado["cred"]}
    )

    def request(metodo, url, **kwargs):
        estado["chamadas"].append({"metodo": metodo, "url": url, **kwargs})
        return estado["respostas"].pop(0)

    def post(url, **kwargs):
        return request("POST", url, **kwargs)

    monkeypatch.setattr(totvs.httpx, "request", request)
    monkeypatch.setattr(totvs.httpx, "post", post)
    return estado


def _rodar(config):
    return executar("totvs_fornecedores", {"credencial": "totvs", **config}, {})


def test_conector_no_catalogo():
    item = CATALOGO_POR_TIPO["totvs_fornecedores"]
    assert item["conjunto"] == "TOTVS" and item["credencial_tipo"] == "totvs"
    acoes = next(c for c in item["campos"] if c["nome"] == "acao")["opcoes"]
    assert {"criar_fornecedor", "editar_fornecedor", "adicionar_conta_bancaria"} <= set(acoes)


def test_criar_fornecedor_basic_tenant_e_apelidos(totvs_falso):
    totvs_falso["respostas"] = [Resposta({"code": "F1"}, 201)]
    _rodar(
        {
            "acao": "criar_fornecedor",
            "codigo": "F1",
            "loja": "01",
            "dados": {
                "nome": "ACME",
                "cnpj": "12.345.678/0001-90",
                "logradouro": "Av. Paulista",
                "cep": "01310-100",
                "uf": "sp",
                "email": "a@acme.com",
                "paymentConditionCode": "001",
            },
        }
    )
    chamada = totvs_falso["chamadas"][0]
    assert chamada["metodo"] == "POST" and chamada["url"] == API
    assert chamada["auth"] == ("admin", "s3") and chamada["headers"]["tenantId"] == "01,01"
    assert chamada["json"] == {
        "code": "F1",
        "storeId": "01",
        "name": "ACME",
        "governmentalInformation": [{"name": "CNPJ", "scope": "Federal", "Id": ["12345678000190"]}],
        "entityType": "J",
        "address": {"address": "Av. Paulista", "zipCode": "01310100", "state": {"stateId": "SP"}},
        "listOfCommunicationInformation": [{"Type": "1", "Email": "a@acme.com"}],
        "paymentConditionCode": "001",
        "type": "2",
    }


def test_editar_inativar_excluir(totvs_falso):
    totvs_falso["respostas"] = [Resposta(), Resposta(), Resposta()]
    _rodar(
        {"acao": "editar_fornecedor", "codigo": "F1", "loja": "01", "dados": {"nome_fantasia": "X"}}
    )
    _rodar({"acao": "inativar_fornecedor", "codigo": "F1", "loja": "01"})
    _rodar({"acao": "excluir_fornecedor", "codigo": "F1", "loja": "01"})
    chamadas = [(c["metodo"], c["url"], c.get("json")) for c in totvs_falso["chamadas"]]
    assert chamadas == [
        ("PUT", f"{API}/Vendor/F1%7C01", {"shortName": "X", "type": "2"}),
        ("PUT", f"{API}/Vendor/F1%7C01", {"registerSituation": "2", "type": "2"}),
        ("DELETE", f"{API}/Vendor/F1%7C01", None),
    ]
    with pytest.raises(ValueError, match="código do fornecedor"):
        _rodar({"acao": "obter_fornecedor"})


def test_adicionar_conta_preserva_e_nao_duplica(totvs_falso):
    existente = {
        "bankCode": "001",
        "branchCode": "1",
        "checkingAccountNumber": "9",
        "mainAccount": "1",
    }
    totvs_falso["respostas"] = [
        Resposta({"listOfBankingInformation": [existente]}),
        Resposta(),
        Resposta({"listOfBankingInformation": [existente]}),
    ]
    base = {"acao": "adicionar_conta_bancaria", "codigo": "F1", "loja": "01"}
    _rodar(
        {**base, "dados": {"banco": "341", "agencia": "1234", "conta": "5678", "digito_conta": "0"}}
    )
    contas = totvs_falso["chamadas"][1]["json"]["listOfBankingInformation"]
    assert [c["bankCode"] for c in contas] == ["001", "341"]
    assert contas[0]["mainAccount"] == "2" and contas[1]["checkingAccountNumberKey"] == "0"
    assert _rodar({**base, "dados": {"banco": "001", "agencia": "1", "conta": "9"}})["ja_existia"]
    with pytest.raises(ValueError, match="banco, agencia e conta"):
        totvs_falso["respostas"] = [Resposta({})]
        _rodar({**base, "dados": {"banco": "341"}})


def test_adicionar_contato_e_endereco(totvs_falso):
    totvs_falso["respostas"] = [Resposta({"listOfContacts": []}), Resposta(), Resposta()]
    _rodar(
        {
            "acao": "adicionar_contato",
            "codigo": "F1",
            "dados": {"nome": "Maria", "email": "m@acme.com", "cargo": "Compras"},
        }
    )
    _rodar(
        {
            "acao": "atualizar_endereco",
            "codigo": "F1",
            "dados": {"cidade_codigo": "50308", "bairro": "Centro"},
        }
    )
    contato = totvs_falso["chamadas"][1]["json"]["listOfContacts"][0]
    assert contato == {
        "ContactInformationName": "Maria",
        "ContactInformationTitle": "Compras",
        "CommunicationInformation": {"Email": "m@acme.com"},
    }
    assert totvs_falso["chamadas"][1]["url"] == f"{API}/Vendor/F1"
    assert totvs_falso["chamadas"][2]["json"] == {
        "address": {"district": "Centro", "city": {"cityCode": "50308"}},
        "type": "2",
    }


def test_oauth2_e_erro_detalhado(totvs_falso):
    totvs_falso["cred"] = {**totvs_falso["cred"], "autenticacao": "oauth2"}
    totvs_falso["respostas"] = [
        Resposta({"access_token": "tok"}),
        Resposta({"code": "400", "message": "CNPJ inválido", "detailedMessage": "A2_CGC"}, 400),
    ]
    with pytest.raises(ValueError, match="HTTP 400 — CNPJ inválido | A2_CGC"):
        _rodar({"acao": "criar_fornecedor", "dados": {"nome": "ACME"}})
    token, criar = totvs_falso["chamadas"]
    assert (
        token["url"] == f"{URL}/api/oauth2/v1/token" and token["params"]["grant_type"] == "password"
    )
    assert criar["headers"]["Authorization"] == "Bearer tok" and "auth" not in criar


def test_listar_e_requisicao_livre(totvs_falso):
    totvs_falso["respostas"] = [Resposta({"items": [{"code": "1"}], "hasNext": True}), Resposta()]
    saida = _rodar({"acao": "listar_fornecedores", "por_pagina": 10, "filtro": "name eq 'ACME'"})
    assert saida["itens"] == [{"code": "1"}] and saida["tem_mais"] is True
    assert totvs_falso["chamadas"][0]["params"] == {
        "page": 1,
        "pageSize": 10,
        "filter": "name eq 'ACME'",
    }
    _rodar({"acao": "requisicao", "caminho": "/api/crm/v1/customerVendor/Customer"})
    assert totvs_falso["chamadas"][1]["url"] == f"{API}/Customer"
    for caminho in ("https://outro.com", "../x", ""):
        with pytest.raises(ValueError, match="rota relativa"):
            _rodar({"acao": "requisicao", "caminho": caminho})


def test_credencial_incompleta(totvs_falso):
    totvs_falso["cred"] = {"usuario": "a", "senha": "b"}
    with pytest.raises(ValueError, match="URL do REST"):
        _rodar({"acao": "obter_fornecedor", "codigo": "F1"})
    totvs_falso["cred"] = {"url": URL}
    with pytest.raises(ValueError, match="usuario/senha ou token"):
        _rodar({"acao": "obter_fornecedor", "codigo": "F1"})
