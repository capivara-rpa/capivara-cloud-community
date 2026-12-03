"""Conector PushinPay (gateway PIX): cobrança, consulta, estorno, saque, saldo e assinaturas.

Mesmas regras da biblioteca ``capivara-rpa`` (``core/rpa/pushinpay.py``): valores
em **reais** no nó (convertidos para centavos), no máximo 1 consulta por minuto
por transação, saque só para chave do titular e ``webhook_url`` apenas quando
houver quem receba (o gatilho Webhook do próprio Cloud serve).
Fonte: repositório oficial ``Pushin-Pay/pushinpay-mcp-server`` (OpenAPI).
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

import httpx

from .capivara.numeros import arredondar_decimal
from .db import obter_credencial
from .template import json_ou_texto, validar_url

URL_PRODUCAO = "https://api.pushinpay.com.br"
URL_SANDBOX = "https://api-sandbox.pushinpay.com.br"
INTERVALO_MINIMO_CONSULTA = 60.0
FREQUENCIAS = {
    "semanal": 1,
    "mensal": 2,
    "semestral": 3,
    "anual": 4,
    "bimestral": 5,
    "trimestral": 6,
    "quadrimestral": 7,
}
AVISO_PROCESSADORA = "A PUSHIN PAY atua exclusivamente como processadora de pagamentos."

# (credencial/token, id) -> instante da última consulta
_ULTIMAS_CONSULTAS: dict[tuple[str, str], float] = {}

ACOES = [
    "criar_cobranca_pix",
    "consultar_transacao",
    "reembolsar",
    "sacar_pix",
    "consultar_saldo",
    "criar_assinatura",
    "listar_assinaturas",
    "cancelar_assinatura",
    "criar_boleto",
    "consultar_boleto",
    "boletos_por_periodo",
    "dados_boleto",
    "cancelar_boleto",
    "obter_conta",
    "infracao_da_transacao",
    "listar_infracoes",
    "ler_webhook",
    "requisicao",
]
_COM_ID = [
    "consultar_transacao",
    "reembolsar",
    "cancelar_assinatura",
    "consultar_boleto",
    "dados_boleto",
    "cancelar_boleto",
    "obter_conta",
    "infracao_da_transacao",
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
    "tipo": "pushinpay",
    "nome": "PushinPay (PIX)",
    "categoria": "Pagamentos",
    "conjunto": "Pagamentos",
    "icone": "💸",
    "cor": "#00B37E",
    "descricao": (
        "Cobrança PIX com QR Code, consulta, estorno, saque, saldo, assinaturas e "
        "boletos pela PushinPay."
    ),
    "docs": "https://app.theneo.io/pushinpay/pix",
    "entradas": 1,
    "saidas": 1,
    "credencial_tipo": "pushinpay",
    "modelo_credencial": {"token": "seu-token-pushinpay", "sandbox": False},
    "campos": [
        _campo("acao", "Ação", "select", opcoes=ACOES, padrao="criar_cobranca_pix"),
        _campo("credencial", "Credencial", "credencial", obrigatorio=True),
        _campo(
            "valor",
            "Valor (R$)",
            placeholder="25,90",
            ajuda="Em reais; o conector converte para centavos.",
            acoes=["criar_cobranca_pix", "sacar_pix", "criar_assinatura"],
        ),
        _campo(
            "descricao",
            "Descrição",
            placeholder="Pedido {{ entrada.pedido }}",
            acoes=["criar_cobranca_pix"],
        ),
        _campo(
            "webhook_url",
            "URL de webhook",
            placeholder="https://…/webhook/…",
            ajuda="Só preencha se houver quem receba (ex.: gatilho Webhook do Cloud).",
            acoes=["criar_cobranca_pix", "sacar_pix", "criar_assinatura"],
        ),
        _campo(
            "split",
            "Split (JSON)",
            "textarea",
            placeholder='[{"conta": "UUID-DA-CONTA", "valor": 5.00}]',
            ajuda="Valores em reais; a soma não pode passar do total.",
            acoes=["criar_cobranca_pix", "criar_assinatura"],
        ),
        _campo(
            "id",
            "ID",
            placeholder="{{ ultimo.json.id }}",
            acoes=_COM_ID,
        ),
        _campo(
            "chave_pix",
            "Chave PIX (do titular)",
            ajuda="Saque só para chave vinculada ao CPF/CNPJ do titular da conta.",
            acoes=["sacar_pix"],
        ),
        _campo("cpf_cnpj_recebedor", "CPF/CNPJ do recebedor", acoes=["sacar_pix"]),
        _campo(
            "frequencia",
            "Frequência",
            "select",
            opcoes=list(FREQUENCIAS),
            padrao="mensal",
            acoes=["criar_assinatura"],
        ),
        _campo(
            "valor_promocional",
            "Valor da 1ª cobrança (R$)",
            ajuda="Opcional; menor que o valor.",
            acoes=["criar_assinatura"],
        ),
        _campo(
            "novas_tentativas",
            "Tentar de novo (até 3x em 7 dias)",
            "checkbox",
            padrao=True,
            acoes=["criar_assinatura"],
        ),
        _campo("nome", "Nome da assinatura", acoes=["criar_assinatura"]),
        _campo(
            "cliente",
            "Cliente (JSON)",
            "textarea",
            placeholder='{"name": "Ana", "document": {"type": "cpf", "number": "12345678909"}}',
            acoes=["criar_assinatura"],
        ),
        _campo(
            "dados",
            "Dados (JSON)",
            "textarea",
            ajuda="Corpo/filtros no formato da API PushinPay; no ler_webhook, o aviso recebido.",
            acoes=[
                "criar_boleto",
                "boletos_por_periodo",
                "listar_infracoes",
                "ler_webhook",
                "requisicao",
            ],
        ),
        _campo(
            "metodo",
            "Método",
            "select",
            opcoes=["GET", "POST", "DELETE"],
            padrao="GET",
            acoes=["requisicao"],
        ),
        _campo("caminho", "Rota", placeholder="/api/balance", acoes=["requisicao"]),
        _campo("timeout", "Timeout (s)", "number", padrao=30),
    ],
}


# ------------------------------------------------------------- apoio
def para_centavos(valor: Any) -> int:
    if valor in (None, ""):
        raise ValueError("Informe o valor em reais.")
    return int(arredondar_decimal(valor, 2) * 100)


def para_reais(centavos: Any) -> float:
    try:
        return int(centavos) / 100
    except (TypeError, ValueError):
        return 0.0


def _com_reais(dados: Any) -> Any:
    if isinstance(dados, dict):
        for origem, destino in (
            ("value", "valor_reais"),
            ("fee", "taxa_reais"),
            ("total", "total_reais"),
        ):
            if dados.get(origem) is not None:
                dados[destino] = para_reais(dados[origem])
    return dados


def _json(config: dict[str, Any], nome: str, padrao: Any) -> Any:
    valor = config.get(nome)
    if valor in (None, ""):
        return padrao
    return json_ou_texto(valor, padrao) if isinstance(valor, str) else valor


def _split(config: dict[str, Any], recorrente: bool = False) -> list[dict[str, Any]] | None:
    itens = _json(config, "split", None)
    if not itens:
        return None
    if not isinstance(itens, list):
        raise ValueError("Split precisa ser uma lista JSON.")
    regras = []
    for item in itens:
        conta = item.get("account_id") or item.get("conta")
        if not conta:
            raise ValueError("Cada regra de split precisa da conta (account_id).")
        centavos = int(item["value"]) if "value" in item else para_centavos(item.get("valor"))
        regra: dict[str, Any] = {"value": centavos, "account_id": str(conta)}
        if recorrente:
            escopo = item.get("recurrence_scope") or item.get("escopo") or "all_paid_occurrences"
            regra["recurrence_scope"] = {
                "primeira": "first_paid_occurrence",
                "todas": "all_paid_occurrences",
            }.get(escopo, escopo)
        regras.append(regra)
    return regras


def _mensagem_erro(resposta: httpx.Response) -> str:
    try:
        dados = resposta.json()
    except ValueError:
        return resposta.text.strip()[:800]
    if isinstance(dados, dict):
        for chave in ("message", "error", "errors", "detail"):
            if dados.get(chave):
                return str(dados[chave])[:800]
    return str(dados)[:800]


class _PushinPay:
    def __init__(self, config: dict[str, Any]) -> None:
        nome = config.get("credencial")
        if not nome:
            raise ValueError("Escolha a credencial da PushinPay.")
        registro = obter_credencial(str(nome), mascarar_dados=False)
        if not registro:
            raise ValueError(f"Credencial '{nome}' não encontrada.")
        cred = registro.get("dados", {})
        self.token = str(cred.get("token") or "").strip()
        if not self.token:
            raise ValueError("A credencial da PushinPay precisa do token.")
        sandbox = str(cred.get("sandbox", "")).strip().lower() in {"1", "true", "sim", "s", "yes"}
        self.url = str(cred.get("url") or (URL_SANDBOX if sandbox else URL_PRODUCAO)).rstrip("/")
        validar_url(self.url)
        self.chave_limite = str(nome)
        try:
            self.timeout = max(1.0, min(float(config.get("timeout") or 30), 60.0))
        except (TypeError, ValueError):
            self.timeout = 30.0

    def pedir(
        self,
        metodo: str,
        caminho: str,
        dados: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        kwargs: dict[str, Any] = {"headers": headers, "timeout": self.timeout}
        if dados is not None:
            headers["Content-Type"] = "application/json"
            kwargs["json"] = dados
        if params:
            kwargs["params"] = params
        resposta = httpx.request(metodo, f"{self.url}/{caminho.lstrip('/')}", **kwargs)
        if resposta.status_code == 404:
            raise ValueError(f"PushinPay: não encontrado ({metodo} {caminho}).")
        if resposta.status_code >= 400:
            raise ValueError(
                f"PushinPay recusou {metodo} {caminho}: HTTP {resposta.status_code} — "
                f"{_mensagem_erro(resposta)}"
            )
        conteudo_tipo = resposta.headers.get("content-type", "")
        if (
            "json" not in conteudo_tipo
            and resposta.content
            and not resposta.text.lstrip().startswith(("{", "["))
        ):
            return {"status": resposta.status_code, "json": None, "tamanho": len(resposta.content)}
        corpo = resposta.json() if resposta.content else {}
        return {"status": resposta.status_code, "json": _com_reais(corpo)}


def _id(config: dict[str, Any]) -> str:
    valor = str(config.get("id") or "").strip()
    if not valor:
        raise ValueError("Informe o ID.")
    return quote(valor, safe="")


def executar_pushinpay(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "criar_cobranca_pix").lower()
    if acao not in ACOES:
        raise ValueError(f"Ação desconhecida na PushinPay: {acao}")
    if acao == "ler_webhook":
        return {"acao": acao, "resultado": ler_webhook(_json(config, "dados", {}))}
    pp = _PushinPay(config)

    if acao == "criar_cobranca_pix":
        centavos = para_centavos(config.get("valor"))
        if centavos < 50:
            raise ValueError("A cobrança PIX mínima da PushinPay é R$ 0,50.")
        corpo: dict[str, Any] = {"value": centavos}
        if config.get("descricao"):
            corpo["description"] = str(config["descricao"])[:255]
        if config.get("webhook_url"):
            corpo["webhook_url"] = str(config["webhook_url"])
        regras = _split(config)
        if regras:
            if sum(r["value"] for r in regras) > centavos:
                raise ValueError("A soma do split não pode passar do valor da cobrança.")
            corpo["split_rules"] = regras
        saida = pp.pedir("POST", "/api/pix/cashIn", corpo)
    elif acao == "consultar_transacao":
        identificador = _id(config)
        chave = (pp.chave_limite, identificador)
        decorrido = time.monotonic() - _ULTIMAS_CONSULTAS.get(chave, -1e9)
        if decorrido < INTERVALO_MINIMO_CONSULTA:
            raise ValueError(
                f"PushinPay permite consultar a mesma transação 1x por minuto; aguarde "
                f"{INTERVALO_MINIMO_CONSULTA - decorrido:.0f}s (use webhook ou um nó Espera)."
            )
        _ULTIMAS_CONSULTAS[chave] = time.monotonic()
        saida = pp.pedir("GET", f"/api/transactions/{identificador}")
        if isinstance(saida["json"], list):
            raise ValueError("PushinPay: transação não encontrada.")
        status = str((saida["json"] or {}).get("status") or "")
        saida["pago"] = status == "paid"
    elif acao == "reembolsar":
        saida = pp.pedir("POST", f"/api/transactions/{_id(config)}/refund")
    elif acao == "sacar_pix":
        centavos = para_centavos(config.get("valor"))
        if centavos < 100:
            raise ValueError("O saque mínimo da PushinPay é R$ 1,00.")
        chave_pix = str(config.get("chave_pix") or "").strip()
        if not chave_pix:
            raise ValueError("Informe a chave PIX do saque.")
        corpo = {"value": centavos, "pix_key": chave_pix, "pix_key_type": "national_registration"}
        if config.get("cpf_cnpj_recebedor"):
            corpo["receiver_national_registration"] = "".join(
                c for c in str(config["cpf_cnpj_recebedor"]) if c.isdigit()
            )
        if config.get("webhook_url"):
            corpo["webhook_url"] = str(config["webhook_url"])
        saida = pp.pedir("POST", "/api/pix/cashOut", corpo)
    elif acao == "consultar_saldo":
        saida = pp.pedir("GET", "/api/balance")
        dados = saida["json"] or {}
        dados["disponivel_reais"] = para_reais(dados.get("amount"))
        dados["bloqueado_reais"] = para_reais(dados.get("blocked_balance"))
    elif acao == "criar_assinatura":
        saida = pp.pedir("POST", "/api/pix/cashIn/subscription", _corpo_assinatura(config))
    elif acao == "listar_assinaturas":
        saida = pp.pedir("GET", "/api/pix/cashIn/subscription")
    elif acao == "cancelar_assinatura":
        saida = pp.pedir("DELETE", f"/api/pix/cashIn/subscription/{_id(config)}/cancel")
    elif acao == "criar_boleto":
        dados = _json(config, "dados", {})
        if not dados:
            raise ValueError("Informe os dados do boleto (JSON no formato da PushinPay).")
        saida = pp.pedir("POST", "/api/transactions/bankslip", dados)
    elif acao == "consultar_boleto":
        saida = pp.pedir("GET", f"/api/transactions/bankslip/show/{_id(config)}")
    elif acao == "boletos_por_periodo":
        saida = pp.pedir(
            "GET", "/api/transactions/bankslip/period", params=_json(config, "dados", {})
        )
    elif acao == "dados_boleto":
        saida = pp.pedir("GET", f"/api/transactions/{_id(config)}/boleto")
    elif acao == "cancelar_boleto":
        saida = pp.pedir("POST", f"/api/transactions/bankslip/{_id(config)}/void")
    elif acao == "obter_conta":
        saida = pp.pedir("GET", "/api/accounts/search", params={"id": str(config.get("id"))})
    elif acao == "infracao_da_transacao":
        saida = pp.pedir("GET", f"/api/transactions/{_id(config)}/infraction")
    elif acao == "listar_infracoes":
        saida = pp.pedir("GET", "/api/infractions", params=_json(config, "dados", {}))
    else:  # requisicao
        metodo = str(config.get("metodo") or "GET").upper()
        caminho = str(config.get("caminho") or "").strip()
        if not caminho.startswith("/api/") or ".." in caminho or "://" in caminho:
            raise ValueError("Informe a rota da API começando por /api/ (ex.: /api/balance).")
        dados = _json(config, "dados", None) if metodo == "POST" else None
        saida = pp.pedir(metodo, caminho, dados)
    return {"acao": acao, **saida}


def _corpo_assinatura(config: dict[str, Any]) -> dict[str, Any]:
    webhook = str(config.get("webhook_url") or "").strip()
    if not webhook:
        raise ValueError("Assinaturas da PushinPay exigem webhook_url.")
    frequencia = str(config.get("frequencia") or "mensal").lower()
    if frequencia not in FREQUENCIAS:
        raise ValueError(f"Frequência inválida: {frequencia}. Use {', '.join(FREQUENCIAS)}.")
    centavos = para_centavos(config.get("valor"))
    if centavos < 50:
        raise ValueError("O valor mínimo da assinatura é R$ 0,50.")
    novas = config.get("novas_tentativas", True)
    novas = novas if isinstance(novas, bool) else str(novas).lower() in {"1", "true", "sim", "s"}
    corpo: dict[str, Any] = {
        "value": centavos,
        "frequency": FREQUENCIAS[frequencia],
        "pix_recurring_retry_policy": 2 if novas else 1,
        "webhook_url": webhook,
    }
    if config.get("valor_promocional") not in (None, ""):
        promo = para_centavos(config["valor_promocional"])
        if not 50 <= promo < centavos:
            raise ValueError(
                "O valor promocional deve ser de no mínimo R$ 0,50 e menor que o valor."
            )
        corpo["promo_value"] = promo
    if config.get("nome"):
        corpo["name"] = str(config["nome"])[:200]
    cliente = _json(config, "cliente", None)
    if cliente:
        corpo["customer"] = cliente
    regras = _split(config, recorrente=True)
    if regras:
        corpo["split_rules"] = regras
    return corpo


def ler_webhook(payload: Any) -> dict[str, Any]:
    """Normaliza o aviso da PushinPay (para usar após o gatilho Webhook do Cloud)."""
    if not isinstance(payload, dict) or not payload.get("id"):
        raise ValueError("Webhook da PushinPay sem id.")
    status = str(payload.get("status") or "").lower()
    return {
        "id": payload["id"],
        "status": status,
        "pago": status == "paid",
        "cancelado": status == "canceled",
        "valor_centavos": payload.get("value"),
        "valor_reais": para_reais(payload.get("value")),
        "end_to_end_id": payload.get("end_to_end_id"),
        "pagador_nome": payload.get("payer_name"),
        "pagador_documento": payload.get("payer_national_registration"),
        "assinatura_id": payload.get("subscription_id"),
        "assinatura_status": payload.get("subscription_status"),
        "parcela": payload.get("installment_number"),
    }
