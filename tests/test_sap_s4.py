"""Conector SAP S/4HANA — Business Partner (sem SAP real)."""

from __future__ import annotations

import json

import pytest

from app import sap_s4
from app.connectors import CATALOGO_POR_TIPO, executar

API = "https://s4.exemplo.com/sap/opu/odata/sap/API_BUSINESS_PARTNER"


class Resposta:
    def __init__(self, dados=None, status=200, headers=None):
        self.dados = {} if dados is None else dados
        self.status_code = status
        self.text = json.dumps(self.dados)
        self.content = self.text.encode()
        self.headers = headers or {}

    def json(self):
        return self.dados


class ClienteFalso:
    def __init__(self, estado, **kwargs):
        self.estado = estado
        estado["cliente_kwargs"] = kwargs

    def request(self, metodo, url, **kwargs):
        self.estado["chamadas"].append({"metodo": metodo, "url": url, **kwargs})
        return self.estado["respostas"].pop(0)

    def close(self):
        self.estado["fechado"] = True


def _csrf(token="tok"):
    return Resposta({}, 200, {"x-csrf-token": token})


@pytest.fixture
def s4(monkeypatch):
    estado = {
        "cred": {"url": "https://s4.exemplo.com/", "usuario": "U", "senha": "S", "mandante": "100"},
        "respostas": [],
        "chamadas": [],
    }
    monkeypatch.setattr(
        sap_s4, "obter_credencial", lambda nome, mascarar_dados=False: {"dados": estado["cred"]}
    )
    monkeypatch.setattr(sap_s4.httpx, "Client", lambda **kw: ClienteFalso(estado, **kw))
    return estado


def _rodar(config):
    return executar("sap_business_partner", {"credencial": "s4", **config}, {})


def test_no_catalogo():
    item = CATALOGO_POR_TIPO["sap_business_partner"]
    assert item["conjunto"] == "SAP" and item["credencial_tipo"] == "sap_s4"
    acoes = next(c for c in item["campos"] if c["nome"] == "acao")["opcoes"]
    assert {"criar_fornecedor", "editar_parceiro", "adicionar_conta_bancaria"} <= set(acoes)


def test_criar_fornecedor_deep_insert(s4):
    s4["respostas"] = [_csrf(), Resposta({"d": {"BusinessPartner": "1000123"}}, 201)]
    saida = _rodar(
        {
            "acao": "criar_fornecedor",
            "dados": {
                "nome": "ACME Ltda",
                "cnpj": "12.345.678/0001-90",
                "agrupamento": "BPAB",
                "endereco": {
                    "rua": "Av. Paulista",
                    "uf": "SP",
                    "cep": "01310100",
                    "email": "a@acme.com",
                },
                "banco": {"banco": "34101234", "conta": "1"},
                "empresa": "1010",
                "org_compras": "1010",
            },
        }
    )
    token, post = s4["chamadas"]
    assert s4["cliente_kwargs"]["auth"] == ("U", "S") and s4["fechado"]
    assert token["headers"] == {"x-csrf-token": "Fetch"} and token["params"]["sap-client"] == "100"
    assert post["url"] == f"{API}/A_BusinessPartner" and post["headers"]["x-csrf-token"] == "tok"
    corpo = post["json"]
    assert (
        corpo["OrganizationBPName1"] == "ACME Ltda" and corpo["BusinessPartnerGrouping"] == "BPAB"
    )
    assert [r["BusinessPartnerRole"] for r in corpo["to_BusinessPartnerRole"]] == [
        "FLVN00",
        "FLVN01",
    ]
    assert corpo["to_BusinessPartnerTax"] == [{"BPTaxType": "BR1", "BPTaxNumber": "12345678000190"}]
    assert corpo["to_BusinessPartnerAddress"][0]["PostalCode"] == "01310-100"
    assert corpo["to_BusinessPartnerBank"][0]["BankIdentification"] == "0001"
    assert corpo["to_Supplier"]["to_SupplierPurchasingOrg"][0]["PurchaseOrderCurrency"] == "BRL"
    assert saida["json"]["BusinessPartner"] == "1000123"


def test_criar_cliente_pessoa_fisica(s4):
    s4["respostas"] = [_csrf(), Resposta({"d": {}}, 201)]
    _rodar({"acao": "criar_cliente", "dados": {"nome": "Maria da Silva", "cpf": "123.456.789-09"}})
    corpo = s4["chamadas"][1]["json"]
    assert corpo["BusinessPartnerCategory"] == "1" and corpo["LastName"] == "da Silva"
    assert corpo["to_BusinessPartnerRole"][0]["BusinessPartnerRole"] == "FLCU00"
    with pytest.raises(ValueError, match="nome"):
        s4["respostas"] = []
        _rodar({"acao": "criar_cliente", "dados": {}})


def test_buscas_e_edicoes(s4):
    s4["respostas"] = [
        Resposta({"d": {"results": [{"BusinessPartner": "1"}]}}),
        Resposta({"d": {"results": [{"BusinessPartner": "7"}]}}),
        _csrf(),
        Resposta({}, 204),
    ]
    saida = _rodar({"acao": "buscar_parceiros", "nome": "D'Ávila", "limite": 5})
    assert saida["itens"] == [{"BusinessPartner": "1"}] and saida["total"] == 1
    assert (
        s4["chamadas"][0]["params"]["$filter"] == "substringof('D''Ávila', BusinessPartnerFullName)"
    )
    _rodar({"acao": "buscar_parceiros", "cnpj": "12.345.678/0001-90"})
    assert s4["chamadas"][1]["url"] == f"{API}/A_BusinessPartnerTaxNumber"
    s4["respostas"] = [_csrf(), Resposta({}, 204)]
    _rodar(
        {
            "acao": "editar_endereco",
            "parceiro": "1",
            "endereco_id": "22",
            "dados": {"cep": "01310-100"},
        }
    )
    patch = s4["chamadas"][-1]
    assert patch["metodo"] == "PATCH" and patch["headers"]["If-Match"] == "*"
    assert patch["url"] == f"{API}/A_BusinessPartnerAddress(BusinessPartner='1',AddressID='22')"


def test_conta_bancaria_proximo_id_e_bloqueio(s4):
    s4["respostas"] = [
        Resposta({"d": {"results": [{"BankIdentification": "0001"}]}}),
        _csrf(),
        Resposta({"d": {}}, 201),
    ]
    _rodar(
        {
            "acao": "adicionar_conta_bancaria",
            "parceiro": "1",
            "dados": {"banco": "23700001", "conta": "9"},
        }
    )
    assert s4["chamadas"][-1]["json"]["BankIdentification"] == "0002"
    s4["respostas"] = [_csrf(), Resposta({}, 204)]
    _rodar({"acao": "bloquear_fornecedor", "parceiro": "1"})
    assert s4["chamadas"][-1]["url"] == f"{API}/A_Supplier('1')"
    assert s4["chamadas"][-1]["json"] == {"PostingIsBlocked": True, "PurchasingIsBlocked": True}


def test_csrf_renova_e_erro_odata(s4):
    erro = {"error": {"message": {"value": "Agrupamento inválido"}}}
    s4["respostas"] = [
        _csrf("velho"),
        Resposta({}, 403, {"x-csrf-token": "Required"}),
        _csrf("novo"),
        Resposta(erro, 400),
    ]
    with pytest.raises(ValueError, match="HTTP 400 — Agrupamento inválido"):
        _rodar({"acao": "adicionar_papel", "parceiro": "1", "papel": "FLVN01"})
    assert s4["chamadas"][3]["headers"]["x-csrf-token"] == "novo"


def test_requisicao_e_credencial(s4):
    for caminho in ("https://x.com/a", "../a", ""):
        with pytest.raises(ValueError, match="entidade relativa"):
            _rodar({"acao": "requisicao", "caminho": caminho})
    s4["cred"] = {"url": "https://s4.exemplo.com"}
    with pytest.raises(ValueError, match="usuario/senha ou token"):
        _rodar({"acao": "buscar_parceiros"})
