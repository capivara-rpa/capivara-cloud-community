"""Conector TOTVS (Protheus/RM) — fornecedores pela API padrão Cliente/Fornecedor.

Mesmas ações da biblioteca ``capivara-rpa`` (``core/rpa/totvs.py``), sobre
``/api/crm/v1/customerVendor`` (contrato ``CustomerVendor`` v2 da TOTVS).
O campo ``dados`` aceita o JSON da TOTVS (``name``, ``address``…) ou apelidos
em português (``nome``, ``cnpj``, ``logradouro``, ``cep``, ``uf``…).
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

import httpx

from .db import obter_credencial
from .template import json_ou_texto, validar_url

CAMINHO_API = "api/crm/v1/customerVendor"
CAMINHO_TOKEN = "api/oauth2/v1/token"
ENTIDADE = "Vendor"
TIPO_FORNECEDOR = "2"

ACOES = [
    "listar_fornecedores",
    "obter_fornecedor",
    "criar_fornecedor",
    "editar_fornecedor",
    "inativar_fornecedor",
    "ativar_fornecedor",
    "excluir_fornecedor",
    "atualizar_endereco",
    "adicionar_conta_bancaria",
    "adicionar_contato",
    "requisicao",
]
_COM_CODIGO = [a for a in ACOES if a not in {"listar_fornecedores", "requisicao"}]
_COM_DADOS = [
    "criar_fornecedor",
    "editar_fornecedor",
    "atualizar_endereco",
    "adicionar_conta_bancaria",
    "adicionar_contato",
    "requisicao",
]

_SIMPLES = {
    "codigo": "code",
    "loja": "storeId",
    "filial": "branchId",
    "nome": "name",
    "nome_fantasia": "shortName",
    "condicao_pagamento": "paymentConditionCode",
}
_ENDERECO = {
    "logradouro": "address",
    "numero": "number",
    "complemento": "complement",
    "bairro": "district",
}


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
    "tipo": "totvs_fornecedores",
    "nome": "TOTVS — Fornecedores",
    "categoria": "TOTVS",
    "conjunto": "TOTVS",
    "icone": "🟦",
    "cor": "#0B5CAD",
    "descricao": (
        "Inclui, altera e consulta fornecedores no TOTVS Protheus/RM (API padrão "
        "customerVendor): endereço, conta bancária e contatos."
    ),
    "docs": (
        "https://github.com/totvs/ttalk-standard-message/blob/master/"
        "jsonschema/apis/CustomerVendor_v1_000.json"
    ),
    "entradas": 1,
    "saidas": 1,
    "credencial_tipo": "totvs",
    "modelo_credencial": {
        "url": "http://servidor-protheus:8080/rest",
        "usuario": "admin",
        "senha": "segredo",
        "autenticacao": "basic",
        "tenant": "01,01",
        "separador_id": "|",
    },
    "campos": [
        _campo("acao", "Ação", "select", opcoes=ACOES, padrao="obter_fornecedor"),
        _campo("credencial", "Credencial", "credencial", obrigatorio=True),
        _campo("codigo", "Código (A2_COD)", placeholder="F00001", acoes=_COM_CODIGO),
        _campo("loja", "Loja (A2_LOJA)", placeholder="01", acoes=_COM_CODIGO),
        _campo(
            "metodo",
            "Método",
            "select",
            opcoes=["GET", "POST", "PUT", "DELETE"],
            padrao="GET",
            acoes=["requisicao"],
        ),
        _campo(
            "caminho",
            "Rota",
            placeholder="api/crm/v1/customerVendor/Customer",
            ajuda="Relativa à URL da credencial.",
            acoes=["requisicao"],
        ),
        _campo(
            "dados",
            "Dados (JSON)",
            "textarea",
            placeholder='{"nome": "ACME Ltda", "cnpj": "12345678000190", "uf": "SP"}',
            ajuda=(
                "JSON da TOTVS ou apelidos: nome, nome_fantasia, cnpj, cpf, inscricao_estadual, "
                "logradouro, numero, bairro, cep, cidade, cidade_codigo, uf, email, ddd, telefone; "
                "conta: banco, agencia, conta, digito_conta; contato: nome, email, telefone."
            ),
            acoes=_COM_DADOS,
        ),
        _campo("pagina", "Página", "number", padrao=1, acoes=["listar_fornecedores"]),
        _campo(
            "por_pagina", "Itens por página", "number", padrao=50, acoes=["listar_fornecedores"]
        ),
        _campo(
            "filtro",
            "Filtro",
            ajuda="Parâmetro filter (aceito pelo RM; o Protheus ignora).",
            acoes=["listar_fornecedores"],
        ),
        _campo("timeout", "Timeout (s)", "number", padrao=60),
    ],
}


# ------------------------------------------------------------- montagem
def _digitos(valor: Any) -> str:
    return "".join(c for c in str(valor or "") if c.isdigit())


def _endereco(dados: dict[str, Any]) -> dict[str, Any]:
    endereco = {
        destino: dados[origem] for origem, destino in _ENDERECO.items() if dados.get(origem)
    }
    if dados.get("cep"):
        endereco["zipCode"] = _digitos(dados["cep"])
    cidade = {
        k: dados[o]
        for o, k in (("cidade_codigo", "cityCode"), ("cidade", "cityDescription"))
        if dados.get(o)
    }
    if cidade:
        endereco["city"] = cidade
    if dados.get("uf"):
        endereco["state"] = {"stateId": str(dados["uf"]).upper()}
    if dados.get("pais"):
        endereco["country"] = {"countryCode": dados["pais"]}
    return endereco


def _conta(dados: dict[str, Any]) -> dict[str, Any]:
    if "bankCode" in dados:
        return dados
    for chave in ("banco", "agencia", "conta"):
        if not dados.get(chave):
            raise ValueError("Informe banco, agencia e conta nos dados.")
    conta = {
        "bankCode": str(dados["banco"]),
        "branchCode": str(dados["agencia"]),
        "checkingAccountNumber": str(dados["conta"]),
        "checkingAccountType": "2" if dados.get("poupanca") else "1",
        "mainAccount": "2" if dados.get("principal") is False else "1",
    }
    if dados.get("digito_agencia"):
        conta["branchKey"] = str(dados["digito_agencia"])
    if dados.get("digito_conta"):
        conta["checkingAccountNumberKey"] = str(dados["digito_conta"])
    return conta


def _contato(dados: dict[str, Any]) -> dict[str, Any]:
    if "ContactInformationName" in dados:
        return dados
    if not dados.get("nome"):
        raise ValueError("Informe o nome do contato nos dados.")
    contato: dict[str, Any] = {"ContactInformationName": dados["nome"]}
    if dados.get("cargo"):
        contato["ContactInformationTitle"] = dados["cargo"]
    if dados.get("departamento"):
        contato["ContactInformationDepartment"] = dados["departamento"]
    comunicacao = {
        k: dados[o]
        for o, k in (("email", "Email"), ("telefone", "PhoneNumber"), ("ddd", "DiallingCode"))
        if dados.get(o)
    }
    if comunicacao:
        contato["CommunicationInformation"] = comunicacao
    return contato


def montar_fornecedor(dados: dict[str, Any]) -> dict[str, Any]:
    """Converte apelidos em português no ``customerVendorInfo`` (campos TOTVS passam direto)."""
    reservados = set(_SIMPLES) | set(_ENDERECO) | {
        "cnpj", "cpf", "inscricao_estadual", "inscricao_municipal", "cep", "cidade",
        "cidade_codigo", "uf", "pais", "email", "telefone", "ddd", "site", "ativo",
    }  # fmt: skip
    corpo = {_SIMPLES[k]: v for k, v in dados.items() if k in _SIMPLES and v not in (None, "")}
    documentos = []
    for chave, nome, escopo in (
        ("cnpj", "CNPJ", "Federal"),
        ("cpf", "CPF", "Federal"),
        ("inscricao_estadual", "INSCRICAO ESTADUAL", "State"),
        ("inscricao_municipal", "INSCRICAO MUNICIPAL", "Municipal"),
    ):
        if dados.get(chave):
            valor = _digitos(dados[chave]) if chave in {"cnpj", "cpf"} else str(dados[chave])
            documentos.append({"name": nome, "scope": escopo, "Id": [valor]})
    if documentos:
        corpo["governmentalInformation"] = documentos
    if dados.get("cnpj") or dados.get("cpf"):
        corpo["entityType"] = "J" if dados.get("cnpj") else "F"
    endereco = _endereco(dados)
    if endereco:
        corpo["address"] = endereco
    comunicacao = {
        k: dados[o]
        for o, k in (
            ("email", "Email"),
            ("telefone", "PhoneNumber"),
            ("ddd", "DiallingCode"),
            ("site", "HomePage"),
        )
        if dados.get(o)
    }
    if comunicacao:
        corpo["listOfCommunicationInformation"] = [{"Type": "1", **comunicacao}]
    if "ativo" in dados and dados["ativo"] is not None:
        corpo["registerSituation"] = "1" if dados["ativo"] else "2"
    corpo.update({k: v for k, v in dados.items() if k not in reservados and v is not None})
    return corpo


# -------------------------------------------------------------- execução
def _mensagem_erro(resposta: httpx.Response) -> str:
    try:
        corpo = resposta.json()
    except ValueError:
        return resposta.text.strip()[:800]
    if isinstance(corpo, dict):
        partes = [
            str(corpo[k]) for k in ("message", "detailedMessage", "errorMessage") if corpo.get(k)
        ]
        if partes:
            return " | ".join(partes)[:800]
    return str(corpo)[:800]


class _TOTVS:
    def __init__(self, config: dict[str, Any]) -> None:
        nome = config.get("credencial")
        if not nome:
            raise ValueError("Escolha a credencial da TOTVS.")
        registro = obter_credencial(str(nome), mascarar_dados=False)
        if not registro:
            raise ValueError(f"Credencial '{nome}' não encontrada.")
        cred = registro.get("dados", {})
        self.url = str(cred.get("url") or "").strip().rstrip("/")
        if not self.url:
            raise ValueError(
                "Configure a URL do REST da TOTVS na credencial (ex.: http://servidor:8080/rest)."
            )
        validar_url(self.url)
        self.usuario = str(cred.get("usuario") or "")
        self.senha = str(cred.get("senha") or "")
        self.token = str(cred.get("token") or "")
        self.oauth2 = str(cred.get("autenticacao") or "basic").lower() == "oauth2"
        separador = cred.get("separador_id")
        self.separador = "|" if separador is None else str(separador)
        if not self.token and not (self.usuario and self.senha):
            raise ValueError("A credencial da TOTVS precisa de usuario/senha ou token.")
        self.headers = {"Accept": "application/json"}
        if cred.get("tenant"):
            self.headers["tenantId"] = str(cred["tenant"])
        try:
            self.timeout = max(1.0, min(float(config.get("timeout") or 60), 120.0))
        except (TypeError, ValueError):
            self.timeout = 60.0

    def _autenticar(self) -> dict[str, Any]:
        if self.token:
            return {"headers": {**self.headers, "Authorization": f"Bearer {self.token}"}}
        if not self.oauth2:
            return {"headers": dict(self.headers), "auth": (self.usuario, self.senha)}
        resposta = httpx.post(
            f"{self.url}/{CAMINHO_TOKEN}",
            params={"grant_type": "password", "username": self.usuario, "password": self.senha},
            headers={"Accept": "application/json"},
            timeout=self.timeout,
        )
        if resposta.status_code >= 400:
            raise ValueError(
                f"TOTVS negou o token: HTTP {resposta.status_code} — {_mensagem_erro(resposta)}"
            )
        self.token = str((resposta.json() or {}).get("access_token") or "")
        if not self.token:
            raise ValueError("TOTVS não devolveu access_token.")
        return {"headers": {**self.headers, "Authorization": f"Bearer {self.token}"}}

    def pedir(
        self,
        metodo: str,
        caminho: str,
        dados: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "timeout": self.timeout,
            "follow_redirects": True,
            **self._autenticar(),
        }
        if params:
            kwargs["params"] = params
        if dados is not None:
            kwargs["json"] = dados
        inicio = time.perf_counter()
        resposta = httpx.request(metodo, f"{self.url}/{caminho.lstrip('/')}", **kwargs)
        if resposta.status_code >= 400:
            raise ValueError(
                f"TOTVS recusou {metodo} {caminho}: HTTP {resposta.status_code} — "
                f"{_mensagem_erro(resposta)}"
            )
        try:
            corpo = resposta.json() if resposta.content else {}
        except ValueError:
            corpo = {"texto": resposta.text[:20000]}
        return {
            "status": resposta.status_code,
            "json": corpo,
            "duracao": round(time.perf_counter() - inicio, 3),
        }

    def caminho_fornecedor(self, config: dict[str, Any]) -> str:
        codigo = str(config.get("codigo") or "").strip()
        if not codigo:
            raise ValueError("Informe o código do fornecedor.")
        loja = str(config.get("loja") or "").strip()
        identificador = f"{codigo}{self.separador}{loja}" if loja else codigo
        return f"{CAMINHO_API}/{ENTIDADE}/{quote(identificador, safe='')}"


def _dados(config: dict[str, Any]) -> dict[str, Any]:
    bruto = json_ou_texto(config.get("dados"), {}) or {}
    if not isinstance(bruto, dict):
        raise ValueError("Dados precisam ser um objeto JSON.")
    return bruto


def executar_totvs(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "obter_fornecedor").lower()
    if acao not in ACOES:
        raise ValueError(f"Ação desconhecida na TOTVS: {acao}")
    totvs = _TOTVS(config)

    if acao == "listar_fornecedores":
        params: dict[str, Any] = {
            "page": int(config.get("pagina") or 1),
            "pageSize": max(1, min(int(config.get("por_pagina") or 50), 500)),
        }
        if config.get("filtro"):
            params["filter"] = str(config["filtro"])
        saida = totvs.pedir("GET", f"{CAMINHO_API}/{ENTIDADE}", params=params)
        itens = (saida["json"] or {}).get("items") or []
        saida.update(
            {"itens": itens, "total": len(itens), "tem_mais": bool(saida["json"].get("hasNext"))}
        )
    elif acao == "obter_fornecedor":
        saida = totvs.pedir("GET", totvs.caminho_fornecedor(config))
    elif acao == "criar_fornecedor":
        dados = {k: v for k, v in config.items() if k in {"codigo", "loja"} and v} | _dados(config)
        corpo = montar_fornecedor(dados)
        if not corpo.get("name"):
            raise ValueError("Informe o nome do fornecedor (nome ou name) nos dados.")
        corpo["type"] = TIPO_FORNECEDOR
        saida = totvs.pedir("POST", CAMINHO_API, corpo)
    elif acao in {
        "editar_fornecedor",
        "inativar_fornecedor",
        "ativar_fornecedor",
        "atualizar_endereco",
    }:
        if acao == "inativar_fornecedor":
            corpo = {"registerSituation": "2"}
        elif acao == "ativar_fornecedor":
            corpo = {"registerSituation": "1"}
        elif acao == "atualizar_endereco":
            endereco = _endereco(_dados(config))
            corpo = {"address": endereco} if endereco else {}
        else:
            corpo = montar_fornecedor(_dados(config))
        if not corpo:
            raise ValueError("Informe nos dados o que deve ser alterado.")
        corpo.setdefault("type", TIPO_FORNECEDOR)
        saida = totvs.pedir("PUT", totvs.caminho_fornecedor(config), corpo)
    elif acao == "excluir_fornecedor":
        saida = totvs.pedir("DELETE", totvs.caminho_fornecedor(config))
    elif acao in {"adicionar_conta_bancaria", "adicionar_contato"}:
        caminho = totvs.caminho_fornecedor(config)
        atual = totvs.pedir("GET", caminho)["json"] or {}
        if acao == "adicionar_conta_bancaria":
            nova = _conta(_dados(config))
            contas = list(atual.get("listOfBankingInformation") or [])
            chave = (nova["bankCode"], nova["branchCode"], nova["checkingAccountNumber"])
            if any(
                (
                    str(c.get("bankCode")),
                    str(c.get("branchCode")),
                    str(c.get("checkingAccountNumber")),
                )
                == chave
                for c in contas
            ):
                return {"acao": acao, "ja_existia": True}
            if nova.get("mainAccount") == "1":
                contas = [{**c, "mainAccount": "2"} for c in contas]
            corpo = {"listOfBankingInformation": [*contas, nova], "type": TIPO_FORNECEDOR}
        else:
            contatos = list(atual.get("listOfContacts") or [])
            corpo = {
                "listOfContacts": [*contatos, _contato(_dados(config))],
                "type": TIPO_FORNECEDOR,
            }
        saida = totvs.pedir("PUT", caminho, corpo)
    else:  # requisicao
        metodo = str(config.get("metodo") or "GET").upper()
        caminho = str(config.get("caminho") or "").strip().lstrip("/")
        if not caminho or ".." in caminho or "://" in caminho:
            raise ValueError("Informe a rota relativa (ex.: api/crm/v1/customerVendor/Customer).")
        dados = _dados(config) if metodo in {"POST", "PUT"} else None
        saida = totvs.pedir(metodo, caminho, dados)
    return {"acao": acao, **saida}
