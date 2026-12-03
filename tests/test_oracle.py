"""Conector Oracle Fusion — fornecedores (sem rede)."""

from __future__ import annotations

import json

import pytest

from app import oracle
from app.connectors import CATALOGO_POR_TIPO, executar

BASE = "https://erp.exemplo.com/fscmRestApi/resources/11.13.18.05"


class Resposta:
    def __init__(self, dados=None, status=200, texto=None):
        self.dados = {} if dados is None else dados
        self.status_code = status
        self.text = texto if texto is not None else json.dumps(self.dados)
        self.content = self.text.encode()

    def json(self):
        if not self.text.lstrip().startswith(("{", "[")):
            raise ValueError("não é JSON")
        return self.dados


@pytest.fixture
def oracle_falso(monkeypatch):
    estado = {
        "cred": {"url": "https://erp.exemplo.com/", "usuario": "int", "senha": "s3"},
        "respostas": [],
        "chamadas": [],
    }
    monkeypatch.setattr(
        oracle, "obter_credencial", lambda nome, mascarar_dados=False: {"dados": estado["cred"]}
    )

    def request(metodo, url, **kwargs):
        estado["chamadas"].append({"metodo": metodo, "url": url, **kwargs})
        return estado["respostas"].pop(0)

    monkeypatch.setattr(oracle.httpx, "request", request)
    return estado


def _rodar(config):
    return executar("oracle_fornecedores", {"credencial": "oracle", **config}, {})


def test_conector_no_catalogo():
    item = CATALOGO_POR_TIPO["oracle_fornecedores"]
    assert item["conjunto"] == "Oracle" and item["credencial_tipo"] == "oracle"
    acoes = next(c for c in item["campos"] if c["nome"] == "acao")["opcoes"]
    assert {
        "criar_fornecedor",
        "editar_fornecedor",
        "criar_endereco",
        "criar_conta_bancaria",
    } <= set(acoes)
    assert item["logo"].endswith(".svg")


def test_buscar_fornecedores_basic_e_filtro(oracle_falso):
    oracle_falso["respostas"] = [Resposta({"items": [{"SupplierId": 1}], "hasMore": False})]
    saida = _rodar({"acao": "buscar_fornecedores", "nome": "D'Ávila%", "cnpj": "123", "limite": 5})
    chamada = oracle_falso["chamadas"][0]
    assert chamada["metodo"] == "GET" and chamada["url"] == f"{BASE}/suppliers"
    assert chamada["auth"] == ("int", "s3")
    assert chamada["params"] == {
        "onlyData": "true",
        "limit": 5,
        "q": "Supplier LIKE 'D''Ávila%';TaxpayerId='123'",
    }
    assert saida["itens"] == [{"SupplierId": 1}] and saida["total"] == 1


def test_criar_fornecedor_com_apelidos(oracle_falso):
    oracle_falso["respostas"] = [Resposta({"SupplierId": 300, "SupplierPartyId": 900}, 201)]
    saida = _rodar(
        {"acao": "criar_fornecedor", "dados": '{"nome": "ACME", "cnpj": "123", "tipo": "SUPPLIER"}'}
    )
    chamada = oracle_falso["chamadas"][0]
    assert chamada["json"] == {
        "Supplier": "ACME",
        "TaxpayerId": "123",
        "SupplierTypeCode": "SUPPLIER",
        "TaxpayerCountryCode": "BR",
    }
    assert chamada["headers"]["Content-Type"] == oracle.TIPO_ITEM
    assert saida["json"]["SupplierId"] == 300


def test_editar_endereco_site_e_contato_usam_patch(oracle_falso):
    oracle_falso["respostas"] = [Resposta({}), Resposta({}), Resposta({})]
    _rodar(
        {
            "acao": "editar_endereco",
            "fornecedor_id": "300",
            "endereco_id": "11",
            "dados": {"cep": "01310-100"},
        }
    )
    _rodar(
        {"acao": "editar_site", "fornecedor_id": 300, "site_id": 22, "dados": {"PaymentTermsId": 5}}
    )
    _rodar(
        {
            "acao": "editar_contato",
            "fornecedor_id": 300,
            "contato_id": 44,
            "dados": {"email": "a@b.com"},
        }
    )
    urls = [(c["metodo"], c["url"].removeprefix(BASE), c["json"]) for c in oracle_falso["chamadas"]]
    assert urls == [
        ("PATCH", "/suppliers/300/child/addresses/11", {"PostalCode": "01310-100"}),
        ("PATCH", "/suppliers/300/child/sites/22", {"PaymentTermsId": 5}),
        ("PATCH", "/suppliers/300/child/contacts/44", {"Email": "a@b.com"}),
    ]


def test_criar_endereco_padrao_brasil_e_site_exige_bu(oracle_falso):
    oracle_falso["respostas"] = [Resposta({"SupplierAddressId": 11}, 201)]
    _rodar(
        {
            "acao": "criar_endereco",
            "fornecedor_id": 300,
            "dados": {"nome": "MATRIZ", "cidade": "SP"},
        }
    )
    assert oracle_falso["chamadas"][0]["json"] == {
        "CountryCode": "BR",
        "AddressName": "MATRIZ",
        "City": "SP",
    }
    with pytest.raises(ValueError, match="BU de compras"):
        _rodar({"acao": "criar_site", "fornecedor_id": 300, "dados": {"nome": "X"}})
    with pytest.raises(ValueError, match="fornecedor_id"):
        _rodar({"acao": "listar_sites"})


def test_conta_bancaria_e_vinculo(oracle_falso):
    oracle_falso["respostas"] = [
        Resposta({"BankAccountId": 555}, 201),
        Resposta({"items": [{"PayeeId": 77}], "hasMore": False}),
        Resposta({"PaymentInstrumentAssignmentId": 88}, 201),
    ]
    _rodar(
        {
            "acao": "criar_conta_bancaria",
            "party_id": 900,
            "dados": {"numero_conta": "123", "banco_id": 1},
        }
    )
    saida = _rodar({"acao": "vincular_conta", "party_id": "900", "conta_id": "555"})
    conta, payee, atr = oracle_falso["chamadas"]
    assert conta["json"]["accountOwners"] == [
        {"AccountOwnerPartyIdentifier": 900, "PrimaryOwnerIndicator": "Y"}
    ]
    assert conta["json"]["BankIdentifier"] == 1 and conta["json"]["CurrencyCode"] == "BRL"
    assert payee["url"] == f"{BASE}/paymentsExternalPayees"
    assert atr["json"]["PaymentPartyId"] == 77 and atr["json"]["PaymentInstrumentId"] == 555
    assert saida["json"]["PaymentInstrumentAssignmentId"] == 88


def test_token_bearer_e_erro_detalhado(oracle_falso):
    oracle_falso["cred"] = {
        "url": "https://erp.exemplo.com/fscmRestApi/resources/11.13.18.05",
        "token": "tok",
    }
    oracle_falso["respostas"] = [
        Resposta({"o:errorDetails": [{"detail": "Supplier já existe."}]}, 400)
    ]
    with pytest.raises(ValueError, match="HTTP 400 — Supplier já existe"):
        _rodar({"acao": "criar_fornecedor", "dados": {"nome": "ACME"}})
    chamada = oracle_falso["chamadas"][0]
    assert chamada["headers"]["Authorization"] == "Bearer tok" and "auth" not in chamada
    assert chamada["url"] == f"{BASE}/suppliers"


def test_requisicao_livre_bloqueia_url_absoluta(oracle_falso):
    for caminho in ("https://outro.com/x", "../../segredo", ""):
        with pytest.raises(ValueError, match="recurso relativo"):
            _rodar({"acao": "requisicao", "caminho": caminho})
    oracle_falso["respostas"] = [Resposta({"items": []})]
    _rodar({"acao": "requisicao", "metodo": "GET", "caminho": "/suppliers/1/child/sites"})
    assert oracle_falso["chamadas"][0]["url"] == f"{BASE}/suppliers/1/child/sites"


def test_credencial_sem_url_ou_autenticacao(oracle_falso):
    oracle_falso["cred"] = {"usuario": "x", "senha": "y"}
    with pytest.raises(ValueError, match="URL do Oracle"):
        _rodar({"acao": "buscar_fornecedores"})
    oracle_falso["cred"] = {"url": "https://erp.exemplo.com"}
    with pytest.raises(ValueError, match="usuario/senha ou token"):
        _rodar({"acao": "buscar_fornecedores"})
