"""Conector SAP S/4HANA — Business Partner (fornecedores e clientes).

Mesmas regras da biblioteca ``capivara-rpa`` (``core/rpa/sap_s4.py``): serviço
OData ``API_BUSINESS_PARTNER``, token CSRF buscado sozinho (com os cookies da
mesma sessão), criação em *deep insert* e edição por entidade (PATCH +
``If-Match: *``). O campo ``dados`` aceita os nomes da SAP ou apelidos em
português.
"""

from __future__ import annotations

from typing import Any

import httpx

from .db import obter_credencial
from .template import json_ou_texto, validar_url

SERVICO = "sap/opu/odata/sap/API_BUSINESS_PARTNER"
PAPEIS = {"fornecedor": ["FLVN00", "FLVN01"], "cliente": ["FLCU00", "FLCU01"]}

_PARCEIRO = {
    "nome": "OrganizationBPName1",
    "nome2": "OrganizationBPName2",
    "primeiro_nome": "FirstName",
    "sobrenome": "LastName",
    "nome_busca": "SearchTerm1",
    "agrupamento": "BusinessPartnerGrouping",
    "categoria": "BusinessPartnerCategory",
    "bloqueado": "BusinessPartnerIsBlocked",
}
_ENDERECO = {
    "rua": "StreetName",
    "numero": "HouseNumber",
    "complemento": "HouseNumberSupplementText",
    "bairro": "District",
    "cidade": "CityName",
    "uf": "Region",
    "cep": "PostalCode",
    "pais": "Country",
    "idioma": "Language",
}
_BANCO = {
    "pais": "BankCountryKey",
    "banco": "BankNumber",
    "conta": "BankAccount",
    "titular": "BankAccountHolderName",
    "nome_conta": "BankAccountName",
    "chave_controle": "BankControlKey",
    "iban": "IBAN",
    "swift": "SWIFTCode",
    "id": "BankIdentification",
}

ACOES = [
    "buscar_parceiros",
    "obter_parceiro",
    "criar_fornecedor",
    "criar_cliente",
    "editar_parceiro",
    "adicionar_papel",
    "bloquear_fornecedor",
    "desbloquear_fornecedor",
    "listar_enderecos",
    "adicionar_endereco",
    "editar_endereco",
    "listar_contas_bancarias",
    "adicionar_conta_bancaria",
    "editar_conta_bancaria",
    "remover_conta_bancaria",
    "adicionar_imposto",
    "requisicao",
]
_COM_BP = [
    a
    for a in ACOES
    if a not in {"buscar_parceiros", "criar_fornecedor", "criar_cliente", "requisicao"}
]
_COM_DADOS = [
    "criar_fornecedor",
    "criar_cliente",
    "editar_parceiro",
    "adicionar_endereco",
    "editar_endereco",
    "adicionar_conta_bancaria",
    "editar_conta_bancaria",
    "adicionar_imposto",
    "requisicao",
]


def _campo(nome: str, rotulo: str, tipo: str = "text", **extras: Any) -> dict[str, Any]:
    return {
        "nome": nome,
        "rotulo": rotulo,
        "tipo": tipo,
        "placeholder": extras.get("placeholder", ""),
        "ajuda": extras.get("ajuda", ""),
        "opcoes": extras.get("opcoes", []),
        "padrao": extras.get("padrao", ""),
        "obrigatorio": extras.get("obrigatorio", False),
        **({"mostrar_se": {"acao": extras["acoes"]}} if extras.get("acoes") else {}),
    }


CONECTOR = {
    "tipo": "sap_business_partner",
    "nome": "SAP S/4HANA — Business Partner",
    "categoria": "SAP",
    "conjunto": "SAP",
    "icone": "🧱",
    "cor": "#0A6ED1",
    "descricao": (
        "Fornecedores e clientes no SAP S/4HANA (API_BUSINESS_PARTNER): endereço, "
        "CNPJ/CPF, conta bancária, papéis e bloqueio."
    ),
    "docs": "https://api.sap.com/api/API_BUSINESS_PARTNER/overview",
    "entradas": 1,
    "saidas": 1,
    "credencial_tipo": "sap_s4",
    "modelo_credencial": {
        "url": "https://meu-s4.empresa.com",
        "usuario": "COMM_USER",
        "senha": "segredo",
        "token": "",
        "mandante": "100",
    },
    "campos": [
        _campo("acao", "Ação", "select", opcoes=ACOES, padrao="buscar_parceiros"),
        _campo("credencial", "Credencial", "credencial", obrigatorio=True),
        _campo(
            "parceiro",
            "Business Partner",
            placeholder="{{ ultimo.json.BusinessPartner }}",
            acoes=_COM_BP,
        ),
        _campo("endereco_id", "AddressID", acoes=["editar_endereco"]),
        _campo(
            "conta_id",
            "BankIdentification",
            placeholder="0001",
            acoes=["editar_conta_bancaria", "remover_conta_bancaria"],
        ),
        _campo("papel", "Papel", placeholder="FLVN01", acoes=["adicionar_papel"]),
        _campo("nome", "Nome (contém)", acoes=["buscar_parceiros"]),
        _campo("cnpj", "CNPJ", acoes=["buscar_parceiros"]),
        _campo("cpf", "CPF", acoes=["buscar_parceiros"]),
        _campo(
            "filtro",
            "Filtro OData ($filter)",
            placeholder="BusinessPartnerGrouping eq 'BPAB'",
            acoes=["buscar_parceiros"],
        ),
        _campo(
            "expandir",
            "Expandir",
            placeholder="to_BusinessPartnerAddress,to_BusinessPartnerBank",
            acoes=["obter_parceiro"],
        ),
        _campo(
            "dados",
            "Dados (JSON)",
            "textarea",
            placeholder=(
                '{"nome": "ACME Ltda", "cnpj": "12345678000190", "agrupamento": "BPAB", '
                '"endereco": {"rua": "Av. Paulista", "cidade": "São Paulo", "uf": "SP"}}'
            ),
            ajuda=(
                "Nomes da SAP ou apelidos: nome, cnpj, cpf, inscricao_estadual, agrupamento, "
                "endereco{rua, numero, bairro, cidade, uf, cep, email, telefone}, "
                "banco{banco, conta, titular}, empresa, conta_conciliacao, org_compras; "
                "imposto: tipo (BR1/BR2/BR3) e numero."
            ),
            acoes=_COM_DADOS,
        ),
        _campo(
            "metodo",
            "Método",
            "select",
            opcoes=["GET", "POST", "PATCH", "DELETE"],
            padrao="GET",
            acoes=["requisicao"],
        ),
        _campo("caminho", "Entidade", placeholder="A_Supplier('1000123')", acoes=["requisicao"]),
        _campo("limite", "Limite", "number", padrao=50, acoes=["buscar_parceiros"]),
        _campo("timeout", "Timeout (s)", "number", padrao=60),
    ],
}


# ------------------------------------------------------------- montagem
def _digitos(valor: Any) -> str:
    return "".join(c for c in str(valor or "") if c.isdigit())


def _chave(valor: Any) -> str:
    return "'" + str(valor).replace("'", "''") + "'"


def _mapear(mapa: dict[str, str], dados: dict[str, Any]) -> dict[str, Any]:
    return {mapa.get(k, k): v for k, v in dados.items() if v is not None}


def _endereco(dados: dict[str, Any]) -> dict[str, Any]:
    dados = dict(dados)
    email, telefone = dados.pop("email", None), dados.pop("telefone", None)
    dados.setdefault("pais", "BR")
    cep = _digitos(dados.get("cep"))
    if len(cep) == 8 and str(dados["pais"]).upper() == "BR":
        dados["cep"] = f"{cep[:5]}-{cep[5:]}"
    endereco = _mapear(_ENDERECO, dados)
    if email:
        endereco["to_EmailAddress"] = [{"EmailAddress": email, "IsDefaultEmailAddress": True}]
    if telefone:
        endereco["to_PhoneNumber"] = [
            {"PhoneNumber": str(telefone), "DestinationLocationCountry": endereco["Country"]}
        ]
    return endereco


def _banco(dados: dict[str, Any], indice: int = 1) -> dict[str, Any]:
    if "BankNumber" in dados:
        return dados
    if not dados.get("banco") or not dados.get("conta"):
        raise ValueError("Conta bancária SAP: informe banco (chave do banco) e conta.")
    return _mapear(_BANCO, {"pais": "BR", "id": f"{indice:04d}", **dados})


def _impostos(dados: dict[str, Any]) -> list[dict[str, str]]:
    itens = []
    for chave, tipo, numerico in (
        ("cnpj", "BR1", True),
        ("cpf", "BR2", True),
        ("inscricao_estadual", "BR3", False),
        ("inscricao_municipal", "BR4", False),
    ):
        if dados.get(chave):
            itens.append(
                {
                    "BPTaxType": tipo,
                    "BPTaxNumber": _digitos(dados[chave]) if numerico else str(dados[chave]),
                }
            )
    return itens


def montar_criacao(dados: dict[str, Any], papel: str) -> dict[str, Any]:
    """Corpo do deep insert (BP + papéis + impostos + endereço + banco + extensão de fornecedor)."""
    dados = dict(dados)
    reservados = {
        "cnpj", "cpf", "inscricao_estadual", "inscricao_municipal", "endereco", "banco",
        "empresa", "conta_conciliacao", "condicao_pagamento", "org_compras", "moeda_pedido",
    }  # fmt: skip
    pessoa = bool(dados.get("cpf") and not dados.get("cnpj"))
    corpo = _mapear(
        _PARCEIRO, {k: v for k, v in dados.items() if k not in reservados and k != "nome"}
    )
    nome = dados.get("nome")
    corpo.setdefault("BusinessPartnerCategory", "1" if pessoa else "2")
    if nome:
        if pessoa:
            partes = str(nome).split(" ", 1)
            corpo.setdefault("FirstName", partes[0])
            corpo.setdefault("LastName", partes[1] if len(partes) > 1 else partes[0])
        else:
            corpo.setdefault("OrganizationBPName1", str(nome)[:40])
        corpo.setdefault("SearchTerm1", str(nome)[:20].upper())
    elif not (corpo.get("OrganizationBPName1") or corpo.get("LastName")):
        raise ValueError("Informe o nome do parceiro nos dados.")
    corpo["to_BusinessPartnerRole"] = [{"BusinessPartnerRole": p} for p in PAPEIS[papel]]
    impostos = _impostos(dados)
    if impostos:
        corpo["to_BusinessPartnerTax"] = impostos
    if dados.get("endereco"):
        corpo["to_BusinessPartnerAddress"] = [_endereco(dados["endereco"])]
    if dados.get("banco"):
        contas = dados["banco"] if isinstance(dados["banco"], list) else [dados["banco"]]
        corpo["to_BusinessPartnerBank"] = [_banco(c, i + 1) for i, c in enumerate(contas)]
    if papel == "fornecedor":
        fornecedor: dict[str, Any] = {}
        if dados.get("empresa"):
            fornecedor["to_SupplierCompany"] = [
                _mapear(
                    {},
                    {
                        "CompanyCode": dados["empresa"],
                        "ReconciliationAccount": dados.get("conta_conciliacao"),
                        "PaymentTerms": dados.get("condicao_pagamento"),
                    },
                )
            ]
        if dados.get("org_compras"):
            fornecedor["to_SupplierPurchasingOrg"] = [
                _mapear(
                    {},
                    {
                        "PurchasingOrganization": dados["org_compras"],
                        "PurchaseOrderCurrency": dados.get("moeda_pedido") or "BRL",
                        "PaymentTerms": dados.get("condicao_pagamento"),
                    },
                )
            ]
        if fornecedor:
            corpo["to_Supplier"] = fornecedor
    return corpo


def _mensagem_erro(resposta: httpx.Response) -> str:
    try:
        dados = resposta.json()
    except ValueError:
        return resposta.text.strip()[:800]
    erro = dados.get("error") if isinstance(dados, dict) else None
    if not isinstance(erro, dict):
        return str(dados)[:800]
    mensagem = erro.get("message")
    texto = mensagem.get("value") if isinstance(mensagem, dict) else str(mensagem or "")
    detalhes = [
        d.get("message")
        for d in (erro.get("innererror") or {}).get("errordetails") or []
        if isinstance(d, dict) and d.get("message") and d.get("message") != texto
    ]
    return " | ".join([texto, *detalhes])[:800]


# --------------------------------------------------------------- execução
class _S4:
    def __init__(self, config: dict[str, Any]) -> None:
        nome = config.get("credencial")
        if not nome:
            raise ValueError("Escolha a credencial do SAP S/4HANA.")
        registro = obter_credencial(str(nome), mascarar_dados=False)
        if not registro:
            raise ValueError(f"Credencial '{nome}' não encontrada.")
        cred = registro.get("dados", {})
        base = str(cred.get("url") or "").strip().rstrip("/")
        if not base:
            raise ValueError("Configure a URL do S/4HANA na credencial.")
        base = base.split("/sap/opu/odata", 1)[0]
        validar_url(base)
        self.api = f"{base}/{SERVICO}"
        self.mandante = str(cred.get("mandante") or "")
        headers = {"Accept": "application/json"}
        auth = None
        if cred.get("token"):
            headers["Authorization"] = f"Bearer {cred['token']}"
        elif cred.get("usuario") and cred.get("senha"):
            auth = (str(cred["usuario"]), str(cred["senha"]))
        else:
            raise ValueError("A credencial do S/4HANA precisa de usuario/senha ou token.")
        try:
            timeout = max(1.0, min(float(config.get("timeout") or 60), 120.0))
        except (TypeError, ValueError):
            timeout = 60.0
        self.cliente = httpx.Client(
            headers=headers, auth=auth, timeout=timeout, follow_redirects=True
        )
        self.csrf: str | None = None

    def _params(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        resultado = {"$format": "json", **(params or {})}
        if self.mandante:
            resultado["sap-client"] = self.mandante
        return resultado

    def _token(self, renovar: bool = False) -> str:
        if self.csrf and not renovar:
            return self.csrf
        resposta = self.cliente.request(
            "GET", f"{self.api}/", params=self._params(), headers={"x-csrf-token": "Fetch"}
        )
        token = resposta.headers.get("x-csrf-token")
        if resposta.status_code >= 400 or not token or token.lower() == "required":
            raise ValueError(f"SAP S/4 não devolveu o token CSRF (HTTP {resposta.status_code}).")
        self.csrf = token
        return token

    def pedir(
        self,
        metodo: str,
        caminho: str,
        dados: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        metodo = metodo.upper()
        url = f"{self.api}/{caminho.lstrip('/')}"
        headers: dict[str, str] = {}
        if metodo != "GET":
            headers.update({"x-csrf-token": self._token(), "Content-Type": "application/json"})
            if metodo in {"PATCH", "DELETE"}:
                headers["If-Match"] = "*"
        kwargs: dict[str, Any] = {"params": self._params(params), "headers": headers}
        if dados is not None:
            kwargs["json"] = dados
        resposta = self.cliente.request(metodo, url, **kwargs)
        if (
            resposta.status_code == 403
            and "required" in str(resposta.headers.get("x-csrf-token", "")).lower()
        ):
            headers["x-csrf-token"] = self._token(renovar=True)
            resposta = self.cliente.request(metodo, url, **kwargs)
        if resposta.status_code >= 400:
            raise ValueError(
                f"SAP S/4 recusou {metodo} {caminho}: HTTP {resposta.status_code} — "
                f"{_mensagem_erro(resposta)}"
            )
        corpo = resposta.json() if resposta.content else {}
        dados_d = corpo.get("d", corpo) if isinstance(corpo, dict) else corpo
        saida: dict[str, Any] = {"status": resposta.status_code, "json": dados_d}
        if isinstance(dados_d, dict) and isinstance(dados_d.get("results"), list):
            saida["itens"] = dados_d["results"]
            saida["total"] = len(dados_d["results"])
        return saida


def _texto(config: dict[str, Any], nome: str) -> str:
    valor = str(config.get(nome) or "").strip()
    if not valor:
        raise ValueError(f"Informe {nome}.")
    return valor


def _dados(config: dict[str, Any]) -> dict[str, Any]:
    bruto = json_ou_texto(config.get("dados"), {}) or {}
    if not isinstance(bruto, dict):
        raise ValueError("Dados precisam ser um objeto JSON.")
    return bruto


def executar_sap_s4(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "buscar_parceiros").lower()
    if acao not in ACOES:
        raise ValueError(f"Ação desconhecida no SAP S/4HANA: {acao}")
    s4 = _S4(config)
    try:
        return {"acao": acao, **_executar(s4, acao, config)}
    finally:
        s4.cliente.close()


def _executar(s4: _S4, acao: str, config: dict[str, Any]) -> dict[str, Any]:
    bp = lambda: _chave(_texto(config, "parceiro"))  # noqa: E731
    try:
        limite = max(1, min(int(config.get("limite") or 50), 1000))
    except (TypeError, ValueError):
        limite = 50
    if acao == "buscar_parceiros":
        if config.get("cnpj") or config.get("cpf"):
            tipo, numero = ("BR1", config["cnpj"]) if config.get("cnpj") else ("BR2", config["cpf"])
            filtro = f"BPTaxType eq '{tipo}' and BPTaxNumber eq {_chave(_digitos(numero))}"
            return s4.pedir(
                "GET", "A_BusinessPartnerTaxNumber", params={"$filter": filtro, "$top": limite}
            )
        condicoes = [str(config["filtro"])] if config.get("filtro") else []
        if config.get("nome"):
            condicoes.append(f"substringof({_chave(config['nome'])}, BusinessPartnerFullName)")
        params: dict[str, Any] = {"$top": limite}
        if condicoes:
            params["$filter"] = " and ".join(condicoes)
        return s4.pedir("GET", "A_BusinessPartner", params=params)
    if acao == "obter_parceiro":
        params = {"$expand": config["expandir"]} if config.get("expandir") else None
        return s4.pedir("GET", f"A_BusinessPartner({bp()})", params=params)
    if acao in {"criar_fornecedor", "criar_cliente"}:
        papel = "fornecedor" if acao == "criar_fornecedor" else "cliente"
        return s4.pedir("POST", "A_BusinessPartner", montar_criacao(_dados(config), papel))
    if acao == "editar_parceiro":
        corpo = _mapear(_PARCEIRO, _dados(config))
        if not corpo:
            raise ValueError("Informe nos dados o que deve ser alterado.")
        return s4.pedir("PATCH", f"A_BusinessPartner({bp()})", corpo)
    if acao == "adicionar_papel":
        return s4.pedir(
            "POST",
            f"A_BusinessPartner({bp()})/to_BusinessPartnerRole",
            {"BusinessPartnerRole": _texto(config, "papel")},
        )
    if acao in {"bloquear_fornecedor", "desbloquear_fornecedor"}:
        bloquear = acao == "bloquear_fornecedor"
        return s4.pedir(
            "PATCH",
            f"A_Supplier({bp()})",
            {"PostingIsBlocked": bloquear, "PurchasingIsBlocked": bloquear},
        )
    if acao == "listar_enderecos":
        return s4.pedir("GET", f"A_BusinessPartner({bp()})/to_BusinessPartnerAddress")
    if acao == "adicionar_endereco":
        return s4.pedir(
            "POST",
            "A_BusinessPartnerAddress",
            {"BusinessPartner": _texto(config, "parceiro"), **_endereco(_dados(config))},
        )
    if acao == "editar_endereco":
        corpo = _mapear(
            _ENDERECO, {k: v for k, v in _dados(config).items() if k not in {"email", "telefone"}}
        )
        if not corpo:
            raise ValueError("Informe nos dados o que deve ser alterado.")
        endereco_id = _chave(_texto(config, "endereco_id"))
        chave = f"A_BusinessPartnerAddress(BusinessPartner={bp()},AddressID={endereco_id})"
        return s4.pedir("PATCH", chave, corpo)
    if acao == "listar_contas_bancarias":
        return s4.pedir("GET", f"A_BusinessPartner({bp()})/to_BusinessPartnerBank")
    if acao == "adicionar_conta_bancaria":
        dados = _dados(config)
        if not dados.get("id") and "BankIdentification" not in dados:
            atuais = s4.pedir("GET", f"A_BusinessPartner({bp()})/to_BusinessPartnerBank").get(
                "itens", []
            )
            usados = {c.get("BankIdentification") for c in atuais}
            dados["id"] = next(f"{i:04d}" for i in range(1, 10000) if f"{i:04d}" not in usados)
        return s4.pedir(
            "POST",
            "A_BusinessPartnerBank",
            {"BusinessPartner": _texto(config, "parceiro"), **_banco(dados)},
        )
    if acao in {"editar_conta_bancaria", "remover_conta_bancaria"}:
        conta_id = _chave(_texto(config, "conta_id"))
        chave = f"A_BusinessPartnerBank(BusinessPartner={bp()},BankIdentification={conta_id})"
        if acao == "remover_conta_bancaria":
            return s4.pedir("DELETE", chave)
        corpo = _mapear(_BANCO, {k: v for k, v in _dados(config).items() if k != "id"})
        if not corpo:
            raise ValueError("Informe nos dados o que deve ser alterado.")
        return s4.pedir("PATCH", chave, corpo)
    if acao == "adicionar_imposto":
        dados = _dados(config)
        tipo = str(dados.get("tipo") or dados.get("BPTaxType") or "").upper()
        numero = dados.get("numero") or dados.get("BPTaxNumber")
        if not tipo or not numero:
            raise ValueError("Informe tipo (BR1 CNPJ, BR2 CPF, BR3 IE, BR4 IM) e numero nos dados.")
        numero = _digitos(numero) if tipo in {"BR1", "BR2"} else str(numero)
        return s4.pedir(
            "POST",
            "A_BusinessPartnerTaxNumber",
            {
                "BusinessPartner": _texto(config, "parceiro"),
                "BPTaxType": tipo,
                "BPTaxNumber": numero,
            },
        )
    # requisicao
    metodo = str(config.get("metodo") or "GET").upper()
    caminho = str(config.get("caminho") or "").strip().lstrip("/")
    if not caminho or ".." in caminho or "://" in caminho:
        raise ValueError("Informe a entidade relativa ao serviço (ex.: A_Supplier('1000123')).")
    return s4.pedir(metodo, caminho, _dados(config) if metodo in {"POST", "PATCH"} else None)
