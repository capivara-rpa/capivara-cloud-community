"""Conector Oracle Fusion Cloud ERP — cadastro de fornecedores (REST ``fscmRestApi``).

Mesmas ações da biblioteca ``capivara-rpa`` (``core/rpa/oracle.py``): fornecedor,
endereço, site, atribuição à BU, contato, conta bancária e vínculo da conta.
O campo ``dados`` aceita os nomes da Oracle (``Supplier``, ``AddressLine1``...)
ou os apelidos em português (``nome``, ``logradouro``...).
"""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import quote

import httpx

from .db import obter_credencial
from .template import json_ou_texto, validar_url

VERSAO_PADRAO = "11.13.18.05"
TIPO_ITEM = "application/vnd.oracle.adf.resourceitem+json"

CAMPOS_FORNECEDOR = {
    "nome": "Supplier",
    "numero": "SupplierNumber",
    "tipo": "SupplierTypeCode",
    "tipo_organizacao": "TaxOrganizationTypeCode",
    "cnpj": "TaxpayerId",
    "pais_fiscal": "TaxpayerCountryCode",
    "inscricao": "TaxRegistrationNumber",
    "nome_alternativo": "AlternateName",
    "moeda": "PreferredFunctionalCurrencyCode",
    "data_inativacao": "InactiveDate",
}
CAMPOS_ENDERECO = {
    "nome": "AddressName",
    "pais": "CountryCode",
    "logradouro": "AddressLine1",
    "complemento": "AddressLine2",
    "bairro": "AddressLine3",
    "cidade": "City",
    "estado": "State",
    "municipio": "County",
    "cep": "PostalCode",
    "email": "Email",
    "ddd": "PhoneAreaCode",
    "telefone": "PhoneNumber",
    "pedido": "AddressPurposeOrderingFlag",
    "pagamento": "AddressPurposeRemitToFlag",
    "cotacao": "AddressPurposeRFQOrBiddingFlag",
    "data_inativacao": "InactiveDate",
}
CAMPOS_SITE = {
    "nome": "SupplierSite",
    "unidade_negocio": "ProcurementBU",
    "unidade_negocio_id": "ProcurementBUId",
    "endereco": "SupplierAddressName",
    "endereco_id": "SupplierAddressId",
    "compra": "SitePurposePurchasingFlag",
    "pagamento": "SitePurposePayFlag",
    "condicao_pagamento": "PaymentTerms",
    "grupo_pagamento": "PayGroupCode",
    "moeda_pagamento": "PaymentCurrencyCode",
    "moeda_fatura": "InvoiceCurrencyCode",
    "data_inativacao": "InactiveDate",
}
CAMPOS_ATRIBUICAO = {
    "unidade_negocio": "ClientBU",
    "unidade_negocio_id": "ClientBUId",
    "unidade_cobranca": "BillToBU",
    "local_cobranca": "BillToLocationCode",
    "local_entrega": "ShipToLocationCode",
    "data_inativacao": "InactiveDate",
}
CAMPOS_CONTATO = {
    "nome": "FirstName",
    "sobrenome": "LastName",
    "cargo": "JobTitle",
    "email": "Email",
    "ddd": "PhoneAreaCode",
    "telefone": "PhoneNumber",
    "celular_ddd": "MobileAreaCode",
    "celular": "MobileNumber",
    "administrativo": "AdministrativeContactFlag",
    "data_inativacao": "InactiveDate",
}
CAMPOS_CONTA = {
    "numero_conta": "BankAccountNumber",
    "nome_conta": "BankAccountName",
    "pais": "CountryCode",
    "moeda": "CurrencyCode",
    "banco": "BankName",
    "banco_id": "BankIdentifier",
    "agencia": "BankBranchName",
    "agencia_id": "BankBranchIdentifier",
    "digito": "CheckDigits",
    "tipo_conta": "AccountType",
    "iban": "IBAN",
}

ACOES = [
    "buscar_fornecedores",
    "obter_fornecedor",
    "criar_fornecedor",
    "editar_fornecedor",
    "inativar_fornecedor",
    "listar_enderecos",
    "criar_endereco",
    "editar_endereco",
    "listar_sites",
    "criar_site",
    "editar_site",
    "atribuir_site",
    "listar_contatos",
    "criar_contato",
    "editar_contato",
    "criar_conta_bancaria",
    "vincular_conta",
    "requisicao",
]

_COM_FORNECEDOR = [
    "obter_fornecedor",
    "editar_fornecedor",
    "inativar_fornecedor",
    "listar_enderecos",
    "criar_endereco",
    "editar_endereco",
    "listar_sites",
    "criar_site",
    "editar_site",
    "atribuir_site",
    "listar_contatos",
    "criar_contato",
    "editar_contato",
]
_COM_DADOS = [
    "criar_fornecedor",
    "editar_fornecedor",
    "criar_endereco",
    "editar_endereco",
    "criar_site",
    "editar_site",
    "atribuir_site",
    "criar_contato",
    "editar_contato",
    "criar_conta_bancaria",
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
    "tipo": "oracle_fornecedores",
    "nome": "Oracle Fusion — Fornecedores",
    "categoria": "Oracle",
    "conjunto": "Oracle",
    "icone": "🏛️",
    "cor": "#C74634",
    "descricao": (
        "Cria e edita fornecedores no Oracle Fusion Cloud ERP: endereços, sites, "
        "atribuição à BU, contatos e conta bancária."
    ),
    "docs": "https://docs.oracle.com/en/cloud/saas/procurement/25d/fapra/api-suppliers.html",
    "entradas": 1,
    "saidas": 1,
    "credencial_tipo": "oracle",
    "modelo_credencial": {
        "url": "https://seu-ambiente.fa.ocs.oraclecloud.com",
        "usuario": "usuario.integracao",
        "senha": "segredo",
        "token": "",
        "versao": VERSAO_PADRAO,
    },
    "campos": [
        _campo("acao", "Ação", "select", opcoes=ACOES, padrao="buscar_fornecedores"),
        _campo("credencial", "Credencial", "credencial", obrigatorio=True),
        _campo(
            "fornecedor_id",
            "SupplierId",
            placeholder="{{ ultimo.json.SupplierId }}",
            acoes=_COM_FORNECEDOR,
        ),
        _campo("endereco_id", "SupplierAddressId", acoes=["editar_endereco"]),
        _campo(
            "site_id", "SupplierSiteId", acoes=["editar_site", "atribuir_site", "vincular_conta"]
        ),
        _campo("contato_id", "SupplierContactId", acoes=["editar_contato"]),
        _campo(
            "party_id",
            "SupplierPartyId",
            ajuda="Party do fornecedor (vem em SupplierPartyId ao criar/buscar).",
            acoes=["criar_conta_bancaria", "vincular_conta"],
        ),
        _campo("conta_id", "BankAccountId", acoes=["vincular_conta"]),
        _campo("nome", "Nome", acoes=["buscar_fornecedores"], ajuda="Aceita curinga: ACME%"),
        _campo("numero", "Número do fornecedor", acoes=["buscar_fornecedores"]),
        _campo("cnpj", "CNPJ / Taxpayer ID", acoes=["buscar_fornecedores"]),
        _campo(
            "filtro",
            "Filtro (q)",
            placeholder="SupplierTypeCode='SUPPLIER'",
            ajuda="Expressão q da Oracle; combina com os campos acima.",
            acoes=["buscar_fornecedores"],
        ),
        _campo(
            "expandir",
            "Expandir filhos",
            placeholder="addresses,sites,contacts",
            acoes=["obter_fornecedor"],
        ),
        _campo(
            "data",
            "Data de inativação",
            placeholder="AAAA-MM-DD (vazio = hoje)",
            acoes=["inativar_fornecedor"],
        ),
        _campo(
            "metodo",
            "Método",
            "select",
            opcoes=["GET", "POST", "PATCH", "DELETE"],
            padrao="GET",
            acoes=["requisicao"],
        ),
        _campo(
            "caminho",
            "Recurso",
            placeholder="suppliers/123/child/sites",
            ajuda="Relativo a /fscmRestApi/resources/<versão>/.",
            acoes=["requisicao"],
        ),
        _campo(
            "dados",
            "Dados (JSON)",
            "textarea",
            placeholder='{"nome": "ACME Ltda", "cnpj": "12345678000190", "tipo": "SUPPLIER"}',
            ajuda=(
                "Campos da Oracle ou apelidos em português "
                "(nome, cnpj, logradouro, cidade, cep…)."
            ),
            acoes=_COM_DADOS,
        ),
        _campo("limite", "Limite", "number", padrao=25, acoes=["buscar_fornecedores"]),
        _campo("timeout", "Timeout (s)", "number", padrao=60),
    ],
}


# ----------------------------------------------------------------- execução
def _credencial(nome: Any) -> dict[str, Any]:
    if not nome:
        raise ValueError("Escolha a credencial da Oracle.")
    registro = obter_credencial(str(nome), mascarar_dados=False)
    if not registro:
        raise ValueError(f"Credencial '{nome}' não encontrada.")
    return registro.get("dados", {})


def _texto_q(valor: Any) -> str:
    return str(valor).replace("'", "''")


def _id(config: dict[str, Any], chave: str) -> str:
    valor = str(config.get(chave) or "").strip()
    if not valor:
        raise ValueError(f"Informe {chave} para esta ação da Oracle.")
    return quote(valor, safe="")


def _dados(config: dict[str, Any], mapa: dict[str, str]) -> dict[str, Any]:
    bruto = json_ou_texto(config.get("dados"), {}) or {}
    if not isinstance(bruto, dict):
        raise ValueError("Dados precisam ser um objeto JSON.")
    return {mapa.get(chave, chave): valor for chave, valor in bruto.items() if valor is not None}


def _mensagem_erro(resposta: httpx.Response) -> str:
    try:
        corpo = resposta.json()
    except ValueError:
        return resposta.text.strip()[:800]
    if isinstance(corpo, dict):
        detalhes = [
            str(d.get("detail") or d.get("title") or "")
            for d in corpo.get("o:errorDetails") or []
            if isinstance(d, dict)
        ]
        detalhes = [d for d in detalhes if d]
        if detalhes:
            return " | ".join(detalhes)[:800]
        return str(corpo.get("detail") or corpo.get("title") or corpo)[:800]
    return str(corpo)[:800]


class _Oracle:
    def __init__(self, config: dict[str, Any]) -> None:
        cred = _credencial(config.get("credencial"))
        base = str(cred.get("url") or cred.get("base_url") or "").strip().rstrip("/")
        if not base:
            raise ValueError("Configure a URL do Oracle Fusion na credencial (campo url).")
        base = base.split("/fscmRestApi", 1)[0]
        validar_url(base)
        versao = str(cred.get("versao") or VERSAO_PADRAO)
        self.api = f"{base}/fscmRestApi/resources/{versao}"
        self.headers = {"Accept": "application/json"}
        self.auth: tuple[str, str] | None = None
        if cred.get("token"):
            self.headers["Authorization"] = f"Bearer {cred['token']}"
        elif cred.get("usuario") and cred.get("senha"):
            self.auth = (str(cred["usuario"]), str(cred["senha"]))
        else:
            raise ValueError("A credencial da Oracle precisa de usuario/senha ou token.")
        try:
            self.timeout = max(1.0, min(float(config.get("timeout") or 60), 120.0))
        except (TypeError, ValueError):
            self.timeout = 60.0

    def pedir(
        self,
        metodo: str,
        caminho: str,
        dados: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = dict(self.headers)
        kwargs: dict[str, Any] = {
            "headers": headers,
            "timeout": self.timeout,
            "follow_redirects": True,
        }
        if self.auth:
            kwargs["auth"] = self.auth
        if params:
            kwargs["params"] = params
        if dados is not None:
            headers["Content-Type"] = TIPO_ITEM
            kwargs["json"] = dados
        resposta = httpx.request(metodo, f"{self.api}/{caminho.lstrip('/')}", **kwargs)
        if resposta.status_code >= 400:
            raise ValueError(
                f"Oracle recusou {metodo} {caminho}: HTTP {resposta.status_code} — "
                f"{_mensagem_erro(resposta)}"
            )
        try:
            corpo = resposta.json() if resposta.content else {}
        except ValueError:
            corpo = {"texto": resposta.text[:20000]}
        return {"status": resposta.status_code, "json": corpo}

    def listar(self, caminho: str, filtro: str | None, limite: int) -> dict[str, Any]:
        params: dict[str, Any] = {"onlyData": "true", "limit": limite}
        if filtro:
            params["q"] = filtro
        saida = self.pedir("GET", caminho, params=params)
        itens = (saida["json"] or {}).get("items") or []
        return {
            **saida,
            "itens": itens,
            "total": len(itens),
            "tem_mais": bool(saida["json"].get("hasMore")),
        }


def _filtro_fornecedor(config: dict[str, Any]) -> str | None:
    condicoes = [str(config["filtro"])] if config.get("filtro") else []
    if config.get("nome"):
        nome = str(config["nome"])
        operador = " LIKE " if "%" in nome else "="
        condicoes.append(f"Supplier{operador}'{_texto_q(nome)}'")
    if config.get("numero"):
        condicoes.append(f"SupplierNumber='{_texto_q(config['numero'])}'")
    if config.get("cnpj"):
        condicoes.append(f"TaxpayerId='{_texto_q(config['cnpj'])}'")
    return ";".join(condicoes) or None


def _limite(config: dict[str, Any], padrao: int = 25) -> int:
    try:
        return max(1, min(int(config.get("limite") or padrao), 500))
    except (TypeError, ValueError):
        return padrao


def executar_oracle(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "buscar_fornecedores").lower()
    if acao not in ACOES:
        raise ValueError(f"Ação desconhecida no Oracle: {acao}")
    oracle = _Oracle(config)

    def fornecedor() -> str:
        return f"suppliers/{_id(config, 'fornecedor_id')}"

    if acao == "buscar_fornecedores":
        saida = oracle.listar("suppliers", _filtro_fornecedor(config), _limite(config))
    elif acao == "obter_fornecedor":
        params = {"onlyData": "true"}
        if config.get("expandir"):
            params["expand"] = str(config["expandir"])
        saida = oracle.pedir("GET", fornecedor(), params=params)
    elif acao == "criar_fornecedor":
        dados = _dados(config, CAMPOS_FORNECEDOR)
        if not dados.get("Supplier"):
            raise ValueError("Informe o nome do fornecedor (nome ou Supplier) nos dados.")
        if dados.get("TaxpayerId") and not dados.get("TaxpayerCountryCode"):
            dados["TaxpayerCountryCode"] = "BR"
        saida = oracle.pedir("POST", "suppliers", dados)
    elif acao == "editar_fornecedor":
        saida = oracle.pedir("PATCH", fornecedor(), _exigir(_dados(config, CAMPOS_FORNECEDOR)))
    elif acao == "inativar_fornecedor":
        data = str(config.get("data") or date.today().isoformat())
        saida = oracle.pedir("PATCH", fornecedor(), {"InactiveDate": data})
    elif acao in {"listar_enderecos", "listar_sites", "listar_contatos"}:
        filho = {
            "listar_enderecos": "addresses",
            "listar_sites": "sites",
            "listar_contatos": "contacts",
        }[acao]
        saida = oracle.listar(f"{fornecedor()}/child/{filho}", None, 500)
    elif acao == "criar_endereco":
        dados = {"CountryCode": "BR", **_dados(config, CAMPOS_ENDERECO)}
        saida = oracle.pedir("POST", f"{fornecedor()}/child/addresses", dados)
    elif acao == "editar_endereco":
        caminho = f"{fornecedor()}/child/addresses/{_id(config, 'endereco_id')}"
        saida = oracle.pedir("PATCH", caminho, _exigir(_dados(config, CAMPOS_ENDERECO)))
    elif acao == "criar_site":
        dados = _dados(config, CAMPOS_SITE)
        if not (dados.get("ProcurementBU") or dados.get("ProcurementBUId")):
            raise ValueError(
                "Informe a BU de compras (unidade_negocio ou ProcurementBU) nos dados."
            )
        saida = oracle.pedir("POST", f"{fornecedor()}/child/sites", dados)
    elif acao == "editar_site":
        caminho = f"{fornecedor()}/child/sites/{_id(config, 'site_id')}"
        saida = oracle.pedir("PATCH", caminho, _exigir(_dados(config, CAMPOS_SITE)))
    elif acao == "atribuir_site":
        caminho = f"{fornecedor()}/child/sites/{_id(config, 'site_id')}/child/assignments"
        saida = oracle.pedir("POST", caminho, _exigir(_dados(config, CAMPOS_ATRIBUICAO)))
    elif acao == "criar_contato":
        saida = oracle.pedir(
            "POST", f"{fornecedor()}/child/contacts", _dados(config, CAMPOS_CONTATO)
        )
    elif acao == "editar_contato":
        caminho = f"{fornecedor()}/child/contacts/{_id(config, 'contato_id')}"
        saida = oracle.pedir("PATCH", caminho, _exigir(_dados(config, CAMPOS_CONTATO)))
    elif acao == "criar_conta_bancaria":
        party = int(_id(config, "party_id"))
        dados = {"CountryCode": "BR", "CurrencyCode": "BRL", **_dados(config, CAMPOS_CONTA)}
        if not dados.get("BankAccountNumber"):
            raise ValueError("Informe numero_conta (BankAccountNumber) nos dados.")
        dados.setdefault(
            "accountOwners", [{"AccountOwnerPartyIdentifier": party, "PrimaryOwnerIndicator": "Y"}]
        )
        saida = oracle.pedir("POST", "externalBankAccounts", dados)
    elif acao == "vincular_conta":
        saida = _vincular_conta(oracle, config)
    else:  # requisicao
        metodo = str(config.get("metodo") or "GET").upper()
        caminho = str(config.get("caminho") or "").strip().lstrip("/")
        if not caminho or ".." in caminho or "://" in caminho:
            raise ValueError("Informe o recurso relativo (ex.: suppliers/123/child/sites).")
        dados = _dados(config, {}) if metodo in {"POST", "PATCH"} else None
        saida = oracle.pedir(metodo, caminho, dados)
    return {"acao": acao, **saida}


def _exigir(dados: dict[str, Any]) -> dict[str, Any]:
    if not dados:
        raise ValueError("Informe nos dados o que deve ser alterado.")
    return dados


def _vincular_conta(oracle: _Oracle, config: dict[str, Any]) -> dict[str, Any]:
    party = int(_id(config, "party_id"))
    conta = int(_id(config, "conta_id"))
    filtro = f"PayeePartyIdentifier={party}"
    site = str(config.get("site_id") or "").strip()
    if site:
        filtro += f";SupplierSiteIdentifier={int(site)}"
    beneficiarios = oracle.listar("paymentsExternalPayees", filtro, 50)["itens"]
    if not site:
        beneficiarios = [
            b for b in beneficiarios if not b.get("SupplierSiteIdentifier")
        ] or beneficiarios
    if not beneficiarios:
        raise ValueError(
            f"Nenhum beneficiário de pagamento para o party {party}. "
            "Confira se o fornecedor (e o site de pagamento) já existem."
        )
    pagador = beneficiarios[0].get("PayeeId") or beneficiarios[0].get("PaymentPartyId")
    return oracle.pedir(
        "POST",
        "instrumentAssignments",
        {
            "PaymentPartyId": int(pagador),
            "PaymentInstrumentId": conta,
            "PaymentInstrumentType": "BANKACCOUNT",
            "PaymentFlow": "DISBURSEMENTS",
            "Intent": "Supplier",
            "PrimaryIndicator": "Y",
        },
    )
