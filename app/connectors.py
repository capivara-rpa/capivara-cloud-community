from __future__ import annotations

import base64
import binascii
import contextlib
import email
import hashlib
import imaplib
import json
import mimetypes
import re
import smtplib
import ssl
import time
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta
from email import policy
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from openpyxl import Workbook, load_workbook

from . import nos_extras
from .bancos import CONECTOR as CONECTOR_BANCO
from .bancos import executar_banco
from .config import PASTA_DADOS, PASTA_SAIDAS, RAIZ
from .db import obter_credencial
from .funcoes import CONECTORES as CONECTORES_FUNCOES
from .funcoes import TIPOS as TIPOS_FUNCOES
from .funcoes import executar_funcao
from .gatilhos import CONECTORES as CONECTORES_GATILHOS
from .gatilhos import TIPOS_SENTINELA
from .gatilhos import amostra as amostra_gatilho
from .oracle import CONECTOR as CONECTOR_ORACLE
from .oracle import executar_oracle
from .pushinpay import CONECTOR as CONECTOR_PUSHINPAY
from .pushinpay import executar_pushinpay
from .sap_s4 import CONECTOR as CONECTOR_SAP_S4
from .sap_s4 import executar_sap_s4
from .template import json_ou_texto, obter_caminho, resolver_template, validar_url
from .totvs import CONECTOR as CONECTOR_TOTVS
from .totvs import executar_totvs

WHATSAPP_VERSAO_PADRAO = "v23.0"


def _campo(
    nome: str,
    rotulo: str,
    tipo: str = "text",
    *,
    placeholder: str = "",
    ajuda: str = "",
    opcoes: list[str] | None = None,
    padrao: Any = "",
    obrigatorio: bool = False,
    mostrar_se: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    campo = {
        "nome": nome,
        "rotulo": rotulo,
        "tipo": tipo,
        "placeholder": placeholder,
        "ajuda": ajuda,
        "opcoes": opcoes or [],
        "padrao": padrao,
        "obrigatorio": obrigatorio,
    }
    if mostrar_se:
        campo["mostrar_se"] = mostrar_se
    return campo


def _conector_rest(
    tipo: str,
    nome: str,
    icone: str,
    cor: str,
    descricao: str,
    docs: str,
    conjunto: str,
    logo: str,
    acoes: list[str],
    *,
    credencial_tipo: str | None = None,
    modelo_credencial: dict[str, Any] | None = None,
    campos: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    resultado: dict[str, Any] = {
        "tipo": tipo,
        "nome": nome,
        "categoria": conjunto,
        "icone": icone,
        "cor": cor,
        "descricao": descricao,
        "docs": docs,
        "entradas": 1,
        "saidas": 1,
        "conjunto": conjunto,
        "logo": f"/static/img/logos/{logo}.svg",
        "campos": [
            _campo("acao", "Ação", "select", opcoes=acoes, padrao=acoes[0]),
            *(
                [
                    _campo(
                        "credencial",
                        "Credencial",
                        "credencial",
                        obrigatorio=True,
                    )
                ]
                if credencial_tipo
                else []
            ),
            _campo(
                "base_url",
                "URL base",
                placeholder="https://api.exemplo.com",
                ajuda="Opcional: sobrescreve a URL padrão do serviço.",
            ),
            _campo(
                "caminho",
                "Caminho personalizado",
                placeholder="recurso/{id}",
                ajuda="Opcional: sobrescreve o caminho da ação escolhida.",
            ),
            _campo(
                "metodo",
                "Método",
                "select",
                opcoes=["GET", "POST", "PUT", "PATCH", "DELETE"],
                padrao="GET",
            ),
            _campo(
                "consulta",
                "Parâmetros de consulta (JSON)",
                "textarea",
                placeholder='{"limite": 10}',
            ),
            _campo(
                "corpo",
                "Corpo (JSON)",
                "textarea",
                placeholder='{"nome": "Ana"}',
            ),
            _campo("timeout", "Timeout (s)", "number", padrao=20),
            *(campos or []),
        ],
    }
    if credencial_tipo:
        resultado["credencial_tipo"] = credencial_tipo
    if modelo_credencial:
        resultado["modelo_credencial"] = modelo_credencial
    return resultado


CATALOGO: list[dict[str, Any]] = [
    {
        "tipo": "gatilho_manual",
        "nome": "Início manual",
        "categoria": "Gatilhos",
        "icone": "▶",
        "cor": "#1FA463",
        "descricao": "Executa o fluxo quando você clicar em Rodar.",
        "docs": "",
        "entradas": 0,
        "saidas": 1,
        "campos": [],
    },
    {
        "tipo": "gatilho_webhook",
        "nome": "Webhook",
        "categoria": "Gatilhos",
        "icone": "⇥",
        "cor": "#1FA463",
        "descricao": "Recebe um POST em /api/webhooks/{id} com o corpo JSON.",
        "docs": "https://swagger.io/docs/specification/",
        "entradas": 0,
        "saidas": 1,
        "campos": [
            _campo(
                "caminho",
                "Apelido do webhook",
                placeholder="prioridade",
                ajuda="Usado apenas como documentação no MVP.",
            )
        ],
    },
    {
        "tipo": "http",
        "nome": "HTTP Request",
        "categoria": "Ações",
        "icone": "↗",
        "cor": "#1F5FD1",
        "descricao": "Chama qualquer API REST. O canivete suíço da Capivara Cloud.",
        "docs": "https://developer.mozilla.org/pt-BR/docs/Web/HTTP",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "http",
        "modelo_credencial": {
            "tipo": "bearer",
            "token": "seu-token",
        },
        "campos": [
            _campo(
                "metodo",
                "Método",
                "select",
                opcoes=["GET", "POST", "PUT", "PATCH", "DELETE"],
                padrao="GET",
            ),
            _campo(
                "url",
                "URL",
                placeholder="https://api.exemplo.com/v1/clientes",
                obrigatorio=True,
            ),
            _campo(
                "headers",
                "Headers (JSON)",
                "textarea",
                placeholder='{"Accept": "application/json"}',
            ),
            _campo(
                "corpo",
                "Corpo (JSON ou texto)",
                "textarea",
                placeholder='{"nome": "{{ entrada.nome }}"}',
            ),
            _campo(
                "credencial",
                "Credencial",
                "credencial",
                ajuda="Opcional: Bearer, Basic ou API key.",
            ),
            _campo("timeout", "Timeout (s)", "number", padrao=20),
        ],
    },
    {
        "tipo": "email",
        "nome": "E-mail (SMTP/IMAP)",
        "categoria": "Ações",
        "icone": "✉",
        "cor": "#9B6B43",
        "descricao": "Envia, testa, lista e lê e-mails com anexos via SMTP/IMAP.",
        "docs": "https://datatracker.ietf.org/doc/html/rfc5321",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "smtp",
        "modelo_credencial": {
            "host": "smtp.exemplo.com",
            "porta": 587,
            "usuario": "conta@exemplo.com",
            "senha": "sua-senha",
            "remetente": "Capivara Cloud <conta@exemplo.com>",
            "tls": True,
            "imap_host": "imap.exemplo.com",
            "imap_porta": 993,
            "imap_ssl": True,
        },
        "campos": [
            _campo(
                "acao",
                "Ação",
                "select",
                opcoes=[
                    "enviar",
                    "testar_conexao",
                    "listar",
                    "ler",
                    "baixar_anexos",
                    "mover",
                    "marcar_lido",
                    "marcar_nao_lido",
                ],
                padrao="enviar",
            ),
            _campo("credencial", "Credencial SMTP/IMAP", "credencial", obrigatorio=True),
            _campo(
                "para",
                "Para",
                placeholder="cliente@exemplo.com",
                obrigatorio=True,
                mostrar_se={"acao": ["enviar"]},
            ),
            _campo(
                "cc",
                "CC",
                placeholder="copia@exemplo.com",
                mostrar_se={"acao": ["enviar"]},
            ),
            _campo(
                "bcc",
                "BCC",
                placeholder="copia-oculta@exemplo.com",
                mostrar_se={"acao": ["enviar"]},
            ),
            _campo(
                "assunto",
                "Assunto",
                placeholder="Relatório diário",
                obrigatorio=True,
                mostrar_se={"acao": ["enviar"]},
            ),
            _campo(
                "corpo",
                "Corpo",
                "textarea",
                placeholder="Olá, {{ entrada.nome }}!",
                obrigatorio=True,
                mostrar_se={"acao": ["enviar"]},
            ),
            _campo(
                "html",
                "Enviar como HTML",
                "select",
                opcoes=["não", "sim"],
                padrao="não",
                mostrar_se={"acao": ["enviar"]},
            ),
            _campo(
                "anexos",
                "Anexos (JSON)",
                "textarea",
                placeholder=(
                    '["relatorios/janeiro.pdf", '
                    '{"caminho": "fotos/logo.png", "nome": "logo.png"}]'
                ),
                ajuda="Aceita caminhos dentro de data/output ou objetos com base64.",
                mostrar_se={"acao": ["enviar"]},
            ),
            _campo(
                "pasta",
                "Pasta IMAP",
                placeholder="INBOX",
                padrao="INBOX",
                mostrar_se={
                    "acao": [
                        "listar",
                        "ler",
                        "baixar_anexos",
                        "mover",
                        "marcar_lido",
                        "marcar_nao_lido",
                    ]
                },
            ),
            _campo(
                "limite",
                "Limite de mensagens",
                "number",
                padrao=10,
                mostrar_se={"acao": ["listar"]},
            ),
            _campo(
                "uid",
                "UID da mensagem",
                placeholder="123",
                obrigatorio=True,
                mostrar_se={
                    "acao": [
                        "ler",
                        "baixar_anexos",
                        "mover",
                        "marcar_lido",
                        "marcar_nao_lido",
                    ]
                },
            ),
            _campo(
                "destino",
                "Pasta de destino",
                placeholder="Arquivados",
                obrigatorio=True,
                mostrar_se={"acao": ["mover"]},
            ),
            _campo(
                "marcar_lido",
                "Marcar como lido após baixar",
                "checkbox",
                padrao=False,
                mostrar_se={"acao": ["baixar_anexos"]},
            ),
        ],
    },
    {
        "tipo": "excel",
        "nome": "Excel",
        "categoria": "Ações",
        "icone": "▦",
        "cor": "#168A52",
        "descricao": "Cria ou lê planilhas .xlsx no armazenamento local.",
        "docs": "https://openpyxl.readthedocs.io/",
        "entradas": 1,
        "saidas": 1,
        "campos": [
            _campo(
                "acao",
                "Ação",
                "select",
                opcoes=["criar", "ler"],
                padrao="criar",
            ),
            _campo(
                "caminho",
                "Arquivo",
                placeholder="relatorios/clientes.xlsx",
                obrigatorio=True,
            ),
            _campo("aba", "Aba", placeholder="Planilha1"),
            _campo(
                "dados",
                "Dados (JSON)",
                "textarea",
                placeholder='[{"nome": "Ana", "cidade": "São Paulo"}]',
                ajuda="Para criar: lista de objetos. Para ler: deixe vazio.",
            ),
        ],
    },
    {
        "tipo": "slack",
        "nome": "Slack",
        "categoria": "Ações",
        "icone": "#",
        "cor": "#4A154B",
        "descricao": "Mensagem via Incoming Webhook ou chat.postMessage.",
        "docs": "https://api.slack.com/specs",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "slack",
        "modelo_credencial": {
            "webhook_url": "https://hooks.slack.com/services/...",
        },
        "campos": [
            _campo("credencial", "Credencial Slack", "credencial"),
            _campo("webhook_url", "Webhook URL", placeholder="https://hooks.slack.com/..."),
            _campo("canal", "Canal", placeholder="#automacoes"),
            _campo("texto", "Texto", "textarea", placeholder="Deu bom: {{ entrada.nome }}"),
        ],
    },
    {
        "tipo": "teams",
        "nome": "Microsoft Teams",
        "categoria": "Ações",
        "icone": "T",
        "cor": "#5B5FC7",
        "descricao": "Envia mensagem para um canal via Incoming Webhook.",
        "docs": "https://learn.microsoft.com/graph/api/channel-post-messages",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "teams",
        "modelo_credencial": {
            "webhook_url": "https://...webhook.office.com/webhookb2/...",
        },
        "campos": [
            _campo("credencial", "Credencial Teams", "credencial"),
            _campo("webhook_url", "Webhook URL"),
            _campo("titulo", "Título", placeholder="Capivara Cloud"),
            _campo("texto", "Texto", "textarea", placeholder="Novo pedido: {{ entrada.id }}"),
        ],
    },
    {
        "tipo": "google_sheets",
        "nome": "Google Sheets",
        "categoria": "Ações",
        "icone": "G",
        "cor": "#0F9D58",
        "descricao": "Lê ou adiciona linhas em uma planilha via API v4.",
        "docs": "https://developers.google.com/sheets/api/reference/rest",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "google",
        "modelo_credencial": {
            "service_account_json": (
                '{"type":"service_account","project_id":"...",'
                '"client_email":"...","private_key":"..."}'
            ),
        },
        "campos": [
            _campo("credencial", "Conta de serviço", "credencial", obrigatorio=True),
            _campo("spreadsheet_id", "Spreadsheet ID", obrigatorio=True),
            _campo("range", "Range", placeholder="Página1!A1", obrigatorio=True),
            _campo("acao", "Ação", "select", opcoes=["append", "read"], padrao="append"),
            _campo(
                "valores",
                "Valores (JSON)",
                "textarea",
                placeholder='[["Ana", "SP"]] ou [{"nome":"Ana","uf":"SP"}]',
            ),
        ],
    },
    {
        "tipo": "telegram",
        "nome": "Telegram",
        "categoria": "Ações",
        "icone": "➤",
        "cor": "#229ED9",
        "descricao": "Envia mensagem via Bot API.",
        "docs": "https://core.telegram.org/bots/api",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "telegram",
        "modelo_credencial": {"bot_token": "123456:ABC..."},
        "campos": [
            _campo("credencial", "Credencial Telegram", "credencial", obrigatorio=True),
            _campo("chat_id", "Chat ID", obrigatorio=True),
            _campo("texto", "Texto", "textarea", obrigatorio=True),
        ],
    },
    {
        "tipo": "discord",
        "nome": "Discord",
        "categoria": "Ações",
        "icone": "◉",
        "cor": "#5865F2",
        "descricao": "Mensagem via webhook de canal.",
        "docs": "https://discord.com/developers/docs/resources/webhook",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "discord",
        "modelo_credencial": {"webhook_url": "https://discord.com/api/webhooks/..."},
        "campos": [
            _campo("credencial", "Credencial Discord", "credencial"),
            _campo("webhook_url", "Webhook URL"),
            _campo("conteudo", "Conteúdo", "textarea", obrigatorio=True),
        ],
    },
    {
        "tipo": "notion",
        "nome": "Notion",
        "categoria": "Ações",
        "icone": "N",
        "cor": "#111111",
        "descricao": "Cria uma página em um database do Notion.",
        "docs": "https://developers.notion.com/reference",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "notion",
        "modelo_credencial": {"token": "secret_..."},
        "campos": [
            _campo("credencial", "Credencial Notion", "credencial", obrigatorio=True),
            _campo("database_id", "Database ID", obrigatorio=True),
            _campo(
                "propriedades",
                "Propriedades (JSON)",
                "textarea",
                placeholder='{"Nome": {"title": [{"text": {"content": "{{ entrada.nome }}"}}]}}',
            ),
        ],
    },
    {
        "tipo": "airtable",
        "nome": "Airtable",
        "categoria": "Ações",
        "icone": "A",
        "cor": "#FCB400",
        "descricao": "Cria um registro em uma tabela.",
        "docs": "https://airtable.com/developers/web/api/introduction",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "airtable",
        "modelo_credencial": {"token": "pat..."},
        "campos": [
            _campo("credencial", "Credencial Airtable", "credencial", obrigatorio=True),
            _campo("base_id", "Base ID", obrigatorio=True),
            _campo("tabela", "Tabela", obrigatorio=True),
            _campo("campos", "Campos (JSON)", "textarea", obrigatorio=True),
        ],
    },
    {
        "tipo": "github",
        "nome": "GitHub",
        "categoria": "Ações",
        "icone": "⌂",
        "cor": "#24292F",
        "descricao": "Abre uma issue em um repositório.",
        "docs": "https://docs.github.com/en/rest",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "github",
        "modelo_credencial": {"token": "ghp_..."},
        "campos": [
            _campo("credencial", "Credencial GitHub", "credencial", obrigatorio=True),
            _campo("repo", "Repositório", placeholder="capivara-rpa/capivara", obrigatorio=True),
            _campo("titulo", "Título", obrigatorio=True),
            _campo("corpo", "Corpo", "textarea"),
            _campo("labels", "Labels (JSON)", "textarea", placeholder='["automacao"]'),
        ],
    },
    {
        "tipo": "stripe",
        "nome": "Stripe",
        "categoria": "Ações",
        "icone": "S",
        "cor": "#635BFF",
        "descricao": "Cria um PaymentIntent.",
        "docs": "https://stripe.com/docs/api",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "stripe",
        "modelo_credencial": {"secret_key": "sk_test_..."},
        "campos": [
            _campo("credencial", "Credencial Stripe", "credencial", obrigatorio=True),
            _campo("valor", "Valor em centavos", "number", padrao=1000, obrigatorio=True),
            _campo("moeda", "Moeda", placeholder="brl", padrao="brl"),
            _campo("descricao", "Descrição"),
            _campo("email", "E-mail do cliente"),
        ],
    },
    {
        "tipo": "openai",
        "nome": "OpenAI",
        "categoria": "Ações",
        "icone": "✳",
        "cor": "#10A37F",
        "descricao": "Gera texto com Chat Completions.",
        "docs": "https://platform.openai.com/docs/api-reference",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "openai",
        "modelo_credencial": {"api_key": "sk-..."},
        "campos": [
            _campo("credencial", "Credencial OpenAI", "credencial", obrigatorio=True),
            _campo("modelo", "Modelo", placeholder="gpt-4o-mini", padrao="gpt-4o-mini"),
            _campo("system", "System prompt", "textarea"),
            _campo("prompt", "Prompt", "textarea", obrigatorio=True),
        ],
    },
    {
        "tipo": "whatsapp",
        "nome": "WhatsApp Cloud",
        "categoria": "Ações",
        "icone": "W",
        "cor": "#25D366",
        "descricao": (
            "API oficial da Meta (WhatsApp Cloud API). Para falar primeiro com o cliente, "
            "use um template aprovado; texto livre só vale até 24h após a última mensagem dele."
        ),
        "docs": "https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-message-templates",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "whatsapp",
        "modelo_credencial": {
            "token": "EAAG...",
            "phone_number_id": "1234567890",
            "versao_api": WHATSAPP_VERSAO_PADRAO,
        },
        "campos": [
            _campo("credencial", "Credencial WhatsApp", "credencial", obrigatorio=True),
            _campo(
                "acao",
                "Tipo de mensagem",
                "select",
                opcoes=["template", "texto"],
                padrao="template",
                ajuda="template: mensagem aprovada no WhatsApp Manager (obrigatória fora das 24h).",
            ),
            _campo(
                "phone_number_id",
                "Phone Number ID",
                ajuda="Opcional: se vazio, usa o da credencial.",
            ),
            _campo("para", "Para", placeholder="{{ entrada.telefone }}", obrigatorio=True),
            _campo(
                "normalizar_br",
                "Número brasileiro (adiciona 55)",
                "checkbox",
                padrao=True,
            ),
            _campo(
                "template",
                "Nome do template",
                placeholder="boas_vindas",
                obrigatorio=True,
                mostrar_se={"acao": ["template"]},
            ),
            _campo(
                "idioma",
                "Idioma do template",
                placeholder="pt_BR",
                padrao="pt_BR",
                mostrar_se={"acao": ["template"]},
            ),
            _campo(
                "parametros",
                "Variáveis do template",
                "textarea",
                placeholder="{{ entrada.nome }}\n{{ entrada.id }}",
                ajuda="Uma por linha, na ordem {{1}}, {{2}}... do corpo do template.",
                mostrar_se={"acao": ["template"]},
            ),
            _campo(
                "texto",
                "Texto",
                "textarea",
                obrigatorio=True,
                mostrar_se={"acao": ["texto"]},
            ),
        ],
    },
    {
        "tipo": "condicao",
        "nome": "Condição",
        "categoria": "Lógica",
        "icone": "◇",
        "cor": "#FFD84D",
        "descricao": "Dois caminhos: verdadeiro (saída 1) ou falso (saída 2).",
        "docs": "",
        "entradas": 1,
        "saidas": 2,
        "campos": [
            _campo("campo", "Campo", placeholder="{{ entrada.prioridade }}", obrigatorio=True),
            _campo(
                "operador",
                "Operador",
                "select",
                opcoes=["==", "!=", ">", "<", ">=", "<=", "contem", "vazio", "nao_vazio"],
                padrao="==",
            ),
            _campo("valor", "Valor", placeholder="alta"),
        ],
    },
    {
        "tipo": "json",
        "nome": "JSON",
        "categoria": "Lógica",
        "icone": "{ }",
        "cor": "#1F5FD1",
        "descricao": "Extrai um caminho, faz parse ou stringify.",
        "docs": "https://www.json.org/json-pt.html",
        "entradas": 1,
        "saidas": 1,
        "campos": [
            _campo(
                "acao",
                "Ação",
                "select",
                opcoes=["extrair", "parse", "stringify"],
                padrao="extrair",
            ),
            _campo("texto", "Entrada", "textarea", placeholder="{{ passos.2.json }}"),
            _campo("caminho", "Caminho", placeholder="data.clientes.0.nome"),
        ],
    },
    {
        "tipo": "espera",
        "nome": "Espera",
        "categoria": "Lógica",
        "icone": "◷",
        "cor": "#9B6B43",
        "descricao": "Pausa o fluxo por alguns segundos (máximo 30 no MVP).",
        "docs": "",
        "entradas": 1,
        "saidas": 1,
        "campos": [_campo("segundos", "Segundos", "number", padrao=2)],
    },
    {
        "tipo": "log",
        "nome": "Log",
        "categoria": "Lógica",
        "icone": "≡",
        "cor": "#6B6357",
        "descricao": "Registra uma mensagem no trace da execução.",
        "docs": "",
        "entradas": 1,
        "saidas": 1,
        "campos": [
            _campo(
                "mensagem",
                "Mensagem",
                "textarea",
                placeholder="Processado: {{ entrada.nome }}",
                obrigatorio=True,
            )
        ],
    },
    {
        "tipo": "fim",
        "nome": "Fim",
        "categoria": "Lógica",
        "icone": "■",
        "cor": "#6B6357",
        "descricao": "Encerra o fluxo com sucesso.",
        "docs": "",
        "entradas": 1,
        "saidas": 0,
        "campos": [],
    },
    {
        "tipo": "microsoft_graph_email",
        "nome": "Outlook — enviar e-mail",
        "categoria": "Ações",
        "icone": "✉",
        "cor": "#0078D4",
        "descricao": "Envia e-mail pelo Microsoft Graph com anexos e HTML.",
        "docs": "https://learn.microsoft.com/graph/api/user-sendmail",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "microsoft_graph",
        "modelo_credencial": {
            "tenant_id": "00000000-0000-0000-0000-000000000000",
            "client_id": "00000000-0000-0000-0000-000000000000",
            "client_secret": "segredo",
            "usuario": "automacao@empresa.com",
        },
        "campos": [
            _campo("credencial", "Credencial Microsoft 365", "credencial", obrigatorio=True),
            _campo(
                "usuario",
                "Usuário remetente",
                placeholder="automacao@empresa.com",
                ajuda="Opcional: sobrescreve o usuário da credencial.",
            ),
            _campo("para", "Para", placeholder="cliente@empresa.com", obrigatorio=True),
            _campo("cc", "CC", placeholder="copia@empresa.com"),
            _campo("bcc", "BCC", placeholder="copia-oculta@empresa.com"),
            _campo("assunto", "Assunto", placeholder="Relatório diário", obrigatorio=True),
            _campo("corpo", "Corpo", "textarea", obrigatorio=True),
            _campo("html", "Enviar como HTML", "select", opcoes=["não", "sim"], padrao="não"),
            _campo(
                "anexos",
                "Anexos (JSON)",
                "textarea",
                placeholder='["relatorios/janeiro.pdf", {"base64": "...", "nome": "logo.png"}]',
                ajuda="Aceita caminhos em data/output ou objetos com base64.",
            ),
        ],
    },
    {
        "tipo": "microsoft_graph_teams",
        "nome": "Teams — mensagem em canal",
        "categoria": "Ações",
        "icone": "T",
        "cor": "#6264A7",
        "descricao": "Publica uma mensagem em um canal do Teams via Microsoft Graph.",
        "docs": "https://learn.microsoft.com/graph/api/channel-post-messages",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "microsoft_graph",
        "modelo_credencial": {
            "tenant_id": "00000000-0000-0000-0000-000000000000",
            "client_id": "00000000-0000-0000-0000-000000000000",
            "client_secret": "segredo",
            "usuario": "automacao@empresa.com",
        },
        "campos": [
            _campo("credencial", "Credencial Microsoft 365", "credencial", obrigatorio=True),
            _campo("team_id", "ID do time", obrigatorio=True),
            _campo("channel_id", "ID do canal", obrigatorio=True),
            _campo("texto", "Mensagem", "textarea", obrigatorio=True),
            _campo("html", "Enviar como HTML", "select", opcoes=["não", "sim"], padrao="não"),
        ],
    },
    {
        "tipo": "microsoft_graph_calendar",
        "nome": "Outlook — criar evento",
        "categoria": "Ações",
        "icone": "◷",
        "cor": "#0078D4",
        "descricao": "Cria um evento no calendário do Outlook via Microsoft Graph.",
        "docs": "https://learn.microsoft.com/graph/api/user-post-events",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "microsoft_graph",
        "modelo_credencial": {
            "tenant_id": "00000000-0000-0000-0000-000000000000",
            "client_id": "00000000-0000-0000-0000-000000000000",
            "client_secret": "segredo",
            "usuario": "automacao@empresa.com",
        },
        "campos": [
            _campo("credencial", "Credencial Microsoft 365", "credencial", obrigatorio=True),
            _campo(
                "usuario",
                "Usuário",
                placeholder="automacao@empresa.com",
                ajuda="Opcional: sobrescreve o usuário da credencial.",
            ),
            _campo("assunto", "Assunto", obrigatorio=True),
            _campo("inicio", "Início", placeholder="2026-11-20T09:00:00", obrigatorio=True),
            _campo("fim", "Fim", placeholder="2026-11-20T10:00:00", obrigatorio=True),
            _campo("timezone", "Fuso horário", padrao="America/Sao_Paulo"),
            _campo("participantes", "Participantes", placeholder="a@empresa.com, b@empresa.com"),
            _campo("local", "Local", placeholder="Sala virtual"),
            _campo("corpo", "Descrição", "textarea"),
            _campo("html", "Descrição em HTML", "select", opcoes=["não", "sim"], padrao="não"),
        ],
    },
    {
        "tipo": "microsoft_graph_excel",
        "nome": "Excel Online — ler/escrever",
        "categoria": "Ações",
        "icone": "▦",
        "cor": "#217346",
        "descricao": "Lê, escreve ou adiciona linhas em uma pasta do Excel no OneDrive.",
        "docs": "https://learn.microsoft.com/graph/api/resources/excel",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "microsoft_graph",
        "modelo_credencial": {
            "tenant_id": "00000000-0000-0000-0000-000000000000",
            "client_id": "00000000-0000-0000-0000-000000000000",
            "client_secret": "segredo",
            "usuario": "automacao@empresa.com",
        },
        "campos": [
            _campo(
                "acao",
                "Ação",
                "select",
                opcoes=["ler", "escrever", "adicionar"],
                padrao="ler",
            ),
            _campo("credencial", "Credencial Microsoft 365", "credencial", obrigatorio=True),
            _campo(
                "usuario",
                "Usuário",
                placeholder="automacao@empresa.com",
                ajuda="Opcional: sobrescreve o usuário da credencial.",
            ),
            _campo(
                "item_id",
                "Item ID",
                placeholder="01ABCDEF...",
                ajuda="Alternativa ao caminho do arquivo no OneDrive.",
            ),
            _campo(
                "caminho",
                "Arquivo no OneDrive",
                placeholder="Relatórios/clientes.xlsx",
                mostrar_se={"acao": ["ler", "escrever", "adicionar"]},
            ),
            _campo("aba", "Aba", placeholder="Sheet1"),
            _campo(
                "range",
                "Range",
                placeholder="A1:D20",
                obrigatorio=True,
                mostrar_se={"acao": ["ler", "escrever"]},
            ),
            _campo(
                "valores",
                "Valores (JSON)",
                "textarea",
                placeholder='[["Ana", "SP"], ["Bia", "RJ"]]',
                mostrar_se={"acao": ["escrever", "adicionar"]},
            ),
        ],
    },
    {
        "tipo": "microsoft_graph_onedrive",
        "nome": "OneDrive — arquivos",
        "categoria": "Ações",
        "icone": "☁",
        "cor": "#0078D4",
        "descricao": "Lista, envia e baixa arquivos do OneDrive via Microsoft Graph.",
        "docs": "https://learn.microsoft.com/graph/api/resources/onedrive",
        "entradas": 1,
        "saidas": 1,
        "credencial_tipo": "microsoft_graph",
        "modelo_credencial": {
            "tenant_id": "00000000-0000-0000-0000-000000000000",
            "client_id": "00000000-0000-0000-0000-000000000000",
            "client_secret": "segredo",
            "usuario": "automacao@empresa.com",
        },
        "campos": [
            _campo(
                "acao",
                "Ação",
                "select",
                opcoes=["listar", "enviar", "baixar"],
                padrao="listar",
            ),
            _campo("credencial", "Credencial Microsoft 365", "credencial", obrigatorio=True),
            _campo(
                "usuario",
                "Usuário",
                placeholder="automacao@empresa.com",
                ajuda="Opcional: sobrescreve o usuário da credencial.",
            ),
            _campo(
                "caminho",
                "Caminho no OneDrive",
                placeholder="Relatórios",
                ajuda="Para listar, use uma pasta; para enviar/baixar, inclua o arquivo.",
            ),
            _campo(
                "conteudo",
                "Conteúdo (texto)",
                "textarea",
                mostrar_se={"acao": ["enviar"]},
            ),
            _campo(
                "base64",
                "Conteúdo (base64)",
                "textarea",
                mostrar_se={"acao": ["enviar"]},
            ),
            _campo(
                "arquivo",
                "Arquivo local",
                placeholder="relatorios/clientes.xlsx",
                ajuda="Caminho dentro de data/output.",
                mostrar_se={"acao": ["enviar"]},
            ),
        ],
    },
    {
        "tipo": "variavel",
        "nome": "Variável",
        "categoria": "Lógica",
        "icone": "𝑥",
        "cor": "#1F5FD1",
        "descricao": "Define, consulta ou remove variáveis do fluxo.",
        "docs": "",
        "entradas": 1,
        "saidas": 1,
        "campos": [
            _campo(
                "acao",
                "Ação",
                "select",
                opcoes=["definir", "obter", "remover", "listar"],
                padrao="definir",
            ),
            _campo(
                "nome",
                "Nome da variável",
                placeholder="cliente",
                obrigatorio=True,
                mostrar_se={"acao": ["definir", "obter", "remover"]},
            ),
            _campo(
                "valor",
                "Valor",
                "textarea",
                placeholder="{{ entrada.nome }}",
                mostrar_se={"acao": ["definir"]},
            ),
        ],
    },
    {
        "tipo": "transformar",
        "nome": "Transformar",
        "categoria": "Lógica",
        "icone": "ƒ",
        "cor": "#1F5FD1",
        "descricao": "Texto, listas, datas, números, JSON, base64 e hash em um só bloco.",
        "docs": "https://docs.python.org/3/library/stdtypes.html",
        "entradas": 1,
        "saidas": 1,
        "campos": [
            _campo(
                "acao",
                "Ação",
                "select",
                opcoes=[
                    "texto_limpar",
                    "texto_acentos",
                    "texto_maiusculo",
                    "texto_minusculo",
                    "texto_titulo",
                    "texto_slug",
                    "texto_substituir",
                    "texto_regex",
                    "texto_dividir",
                    "texto_juntar",
                    "texto_truncar",
                    "lista_filtrar",
                    "lista_mapear",
                    "lista_ordenar",
                    "lista_agrupar",
                    "lista_somar",
                    "lista_contar",
                    "lista_distintos",
                    "lista_primeiro",
                    "lista_ultimo",
                    "data_agora",
                    "data_formatar",
                    "data_adicionar",
                    "data_diferenca",
                    "numero_arredondar",
                    "numero_formatar",
                    "json_parse",
                    "json_stringify",
                    "json_extrair",
                    "base64_codificar",
                    "base64_decodificar",
                    "hash_sha256",
                    "uuid",
                    "converter_texto",
                    "converter_numero",
                    "converter_booleano",
                ],
                padrao="texto_limpar",
            ),
            _campo(
                "entrada",
                "Entrada",
                "textarea",
                placeholder="{{ passos.2.json }}",
                ajuda="Aceita texto, JSON, listas ou o resultado de um passo anterior.",
            ),
            _campo(
                "valor",
                "Valor / parâmetro",
                placeholder="novo, alta, asc",
                mostrar_se={
                    "acao": [
                        "texto_substituir",
                        "texto_regex",
                        "lista_filtrar",
                        "lista_ordenar",
                        "data_diferenca",
                    ]
                },
            ),
            _campo(
                "valor2",
                "Substituir por",
                mostrar_se={"acao": ["texto_substituir"]},
            ),
            _campo(
                "separador",
                "Separador",
                placeholder=",",
                mostrar_se={"acao": ["texto_dividir", "texto_juntar"]},
            ),
            _campo(
                "formato",
                "Formato",
                placeholder="%d/%m/%Y",
                ajuda="Use formato de data (strftime) ou quantidade de casas.",
                mostrar_se={"acao": ["data_agora", "data_formatar", "numero_formatar"]},
            ),
            _campo(
                "caminho",
                "Caminho do campo",
                placeholder="nome",
                ajuda="Para listas de objetos e JSON.",
                mostrar_se={
                    "acao": [
                        "lista_filtrar",
                        "lista_mapear",
                        "lista_ordenar",
                        "lista_agrupar",
                        "lista_somar",
                        "lista_distintos",
                        "lista_primeiro",
                        "lista_ultimo",
                        "json_extrair",
                    ]
                },
            ),
            _campo(
                "operador",
                "Operador",
                "select",
                opcoes=["==", "!=", "contem", ">", "<", ">=", "<=", "vazio", "nao_vazio"],
                padrao="==",
                mostrar_se={"acao": ["lista_filtrar"]},
            ),
            _campo(
                "quantidade",
                "Quantidade",
                "number",
                padrao=2,
                mostrar_se={
                    "acao": [
                        "texto_truncar",
                        "data_adicionar",
                        "numero_arredondar",
                        "numero_formatar",
                    ]
                },
            ),
            _campo(
                "unidade",
                "Unidade",
                "select",
                opcoes=["dias", "horas", "minutos", "segundos"],
                padrao="dias",
                mostrar_se={"acao": ["data_adicionar"]},
            ),
            _campo(
                "ignorar_caso",
                "Ignorar maiúsculas/minúsculas",
                "checkbox",
                padrao=True,
                mostrar_se={"acao": ["texto_regex"]},
            ),
        ],
    },
]

MODELO_TOKEN = {"tipo": "bearer", "token": "seu-token"}
MODELO_BASICO = {"tipo": "basic", "usuario": "usuario", "senha": "segredo"}
MODELO_GOOGLE = {
    "service_account_json": (
        '{"type":"service_account","project_id":"...",'
        '"client_email":"...","private_key":"..."}'
    ),
    "escopo": "https://www.googleapis.com/auth/cloud-platform",
}
MODELO_GRAPH = {
    "tenant_id": "00000000-0000-0000-0000-000000000000",
    "client_id": "00000000-0000-0000-0000-000000000000",
    "client_secret": "segredo",
}

CATALOGO.extend(
    [
        _conector_rest(
            "gitlab",
            "GitLab",
            "🦊",
            "#FC6D26",
            "Projetos, issues, merge requests e tags no GitLab.",
            "https://docs.gitlab.com/ee/api/rest/",
            "Git",
            "gitlab",
            [
                "listar_projetos",
                "criar_issue",
                "listar_issues",
                "criar_merge_request",
                "listar_merge_requests",
                "criar_tag",
            ],
            credencial_tipo="token",
            modelo_credencial=MODELO_TOKEN,
            campos=[_campo("projeto", "Projeto", placeholder="grupo/projeto")],
        ),
        _conector_rest(
            "bitbucket",
            "Bitbucket",
            "🪣",
            "#2684FF",
            "Repositórios e pull requests no Bitbucket Cloud.",
            "https://developer.atlassian.com/cloud/bitbucket/rest/",
            "Git",
            "bitbucket",
            ["listar_repositorios", "criar_pull_request", "listar_pull_requests"],
            credencial_tipo="basic",
            modelo_credencial=MODELO_BASICO,
            campos=[_campo("workspace", "Workspace", obrigatorio=True)],
        ),
        _conector_rest(
            "github_issues",
            "GitHub Issues",
            "🐙",
            "#181717",
            "Abrir, listar, comentar e fechar issues do GitHub.",
            "https://docs.github.com/rest/issues",
            "Git",
            "github",
            ["listar", "criar", "comentar", "fechar"],
            credencial_tipo="token",
            modelo_credencial=MODELO_TOKEN,
            campos=[
                _campo("repositorio", "Repositório", placeholder="orga/repo", obrigatorio=True),
                _campo("numero", "Número da issue"),
                _campo("titulo", "Título"),
                _campo("texto", "Texto", "textarea"),
            ],
        ),
        _conector_rest(
            "github_actions",
            "GitHub Actions",
            "⚙️",
            "#2088FF",
            "Disparar, acompanhar e cancelar workflows do GitHub Actions.",
            "https://docs.github.com/rest/actions/workflow-runs",
            "Git",
            "github",
            ["listar_runs", "disparar", "obter_run", "cancelar_run"],
            credencial_tipo="token",
            modelo_credencial=MODELO_TOKEN,
            campos=[
                _campo("repositorio", "Repositório", placeholder="orga/repo", obrigatorio=True),
                _campo("workflow", "Arquivo do workflow", placeholder="deploy.yml"),
                _campo("evento", "Nome do evento", placeholder="deploy"),
                _campo("run_id", "ID da execução"),
            ],
        ),
        _conector_rest(
            "git_release",
            "Release de Git",
            "🏷️",
            "#9B6B43",
            "Criar e consultar releases/tags publicadas no GitHub.",
            "https://docs.github.com/rest/releases/releases",
            "Git",
            "github",
            ["listar", "criar", "obter_por_tag", "excluir"],
            credencial_tipo="token",
            modelo_credencial=MODELO_TOKEN,
            campos=[
                _campo("repositorio", "Repositório", placeholder="orga/repo", obrigatorio=True),
                _campo("tag", "Tag", placeholder="v1.2.0"),
                _campo("nome", "Nome da release"),
                _campo("notas", "Notas", "textarea"),
            ],
        ),
        _conector_rest(
            "jira",
            "Jira",
            "🧩",
            "#0052CC",
            "Criar, buscar, atualizar e comentar issues no Jira.",
            "https://developer.atlassian.com/cloud/jira/platform/rest/v3/",
            "Git",
            "jira",
            ["criar_issue", "buscar", "obter", "transicionar", "comentar"],
            credencial_tipo="basic",
            modelo_credencial=MODELO_BASICO,
            campos=[
                _campo(
                    "base_url",
                    "URL base do Jira",
                    placeholder="https://empresa.atlassian.net/rest/api/3",
                    obrigatorio=True,
                ),
                _campo("chave", "Chave da issue", placeholder="RPA-123"),
                _campo("projeto", "Projeto", placeholder="RPA"),
                _campo("resumo", "Resumo"),
                _campo("transition_id", "ID da transição"),
                _campo("jql", "JQL", placeholder="project = RPA ORDER BY created DESC"),
            ],
        ),
        _conector_rest(
            "google_drive",
            "Google Drive",
            "📁",
            "#1FA463",
            "Listar, buscar, criar pastas e excluir arquivos no Drive.",
            "https://developers.google.com/drive/api/reference/rest/v3",
            "Google Workspace",
            "googledrive",
            ["listar", "buscar", "criar_pasta", "obter", "excluir"],
            credencial_tipo="google",
            modelo_credencial=MODELO_GOOGLE,
        ),
        _conector_rest(
            "google_docs",
            "Google Docs",
            "📄",
            "#1A73E8",
            "Criar e ler documentos no Google Docs.",
            "https://developers.google.com/docs/api/reference/rest",
            "Google Workspace",
            "googledocs",
            ["criar", "ler", "substituir"],
            credencial_tipo="google",
            modelo_credencial=MODELO_GOOGLE,
            campos=[_campo("documento_id", "ID do documento")],
        ),
        _conector_rest(
            "google_gmail",
            "Gmail",
            "✉️",
            "#EA4335",
            "Listar, ler e enviar mensagens pelo Gmail.",
            "https://developers.google.com/gmail/api/reference/rest",
            "Google Workspace",
            "gmail",
            ["listar", "ler", "enviar", "listar_labels", "criar_rascunho"],
            credencial_tipo="google",
            modelo_credencial=MODELO_GOOGLE,
            campos=[
                _campo("mensagem_id", "ID da mensagem"),
                _campo("para", "Para"),
                _campo("assunto", "Assunto"),
                _campo("texto", "Texto", "textarea"),
            ],
        ),
        _conector_rest(
            "google_calendar",
            "Google Agenda",
            "📅",
            "#4285F4",
            "Listar e criar eventos em agendas do Google Calendar.",
            "https://developers.google.com/calendar/api/v3/reference",
            "Google Workspace",
            "googlecalendar",
            ["listar", "criar", "obter", "excluir"],
            credencial_tipo="google",
            modelo_credencial=MODELO_GOOGLE,
            campos=[
                _campo("calendario", "ID da agenda", placeholder="primary", padrao="primary"),
                _campo("evento_id", "ID do evento"),
            ],
        ),
        _conector_rest(
            "google_tasks",
            "Google Tasks",
            "✅",
            "#34A853",
            "Listar listas/tarefas, criar tarefas e marcar como concluídas.",
            "https://developers.google.com/tasks/reference/rest",
            "Google Workspace",
            "googletasks",
            ["listar_listas", "listar_tarefas", "criar", "concluir", "excluir"],
            credencial_tipo="google",
            modelo_credencial=MODELO_GOOGLE,
            campos=[
                _campo("lista", "ID da lista", placeholder="@default"),
                _campo("tarefa_id", "ID da tarefa"),
                _campo("titulo", "Título"),
            ],
        ),
        _conector_rest(
            "google_contacts",
            "Google Contacts",
            "👥",
            "#1A73E8",
            "Listar, obter e criar contatos no People API.",
            "https://developers.google.com/people/api/rest",
            "Google Workspace",
            "generico",
            ["listar", "obter", "criar"],
            credencial_tipo="google",
            modelo_credencial=MODELO_GOOGLE,
            campos=[
                _campo("pessoa", "Resource name", placeholder="people/c123"),
                _campo("nome", "Nome"),
                _campo("email", "E-mail"),
            ],
        ),
        _conector_rest(
            "google_forms",
            "Google Forms",
            "📝",
            "#1A73E8",
            "Criar formulários e listar respostas no Google Forms.",
            "https://developers.google.com/forms/api/reference/rest",
            "Google Workspace",
            "googleforms",
            ["criar", "obter", "listar_respostas"],
            credencial_tipo="google",
            modelo_credencial=MODELO_GOOGLE,
            campos=[_campo("formulario_id", "ID do formulário")],
        ),
        _conector_rest(
            "google_bigquery",
            "Google BigQuery",
            "📊",
            "#4285F4",
            "Executar consultas SQL e inspecionar datasets/jobs no BigQuery.",
            "https://cloud.google.com/bigquery/docs/reference/rest",
            "Google Workspace",
            "googlebigquery",
            ["consultar", "listar_datasets", "obter_job"],
            credencial_tipo="google",
            modelo_credencial=MODELO_GOOGLE,
            campos=[
                _campo("projeto", "Projeto GCP", obrigatorio=True),
                _campo("sql", "SQL", "textarea", placeholder="SELECT 1 AS ok"),
                _campo("job_id", "Job ID"),
            ],
        ),
        _conector_rest(
            "microsoft_graph_users",
            "Microsoft Graph · Usuários",
            "🧑‍💼",
            "#0078D4",
            "Listar, criar e obter usuários no Microsoft Entra ID.",
            "https://learn.microsoft.com/graph/api/resources/user",
            "Microsoft 365",
            "microsoftoutlook",
            ["listar", "obter", "criar"],
            credencial_tipo="microsoft_graph",
            modelo_credencial=MODELO_GRAPH,
            campos=[_campo("usuario_id", "ID ou e-mail do usuário")],
        ),
        _conector_rest(
            "microsoft_graph_groups",
            "Microsoft Graph · Grupos",
            "👨‍👩‍👧",
            "#0078D4",
            "Gerenciar grupos e membros pelo Microsoft Graph.",
            "https://learn.microsoft.com/graph/api/resources/group",
            "Microsoft 365",
            "microsoftteams",
            ["listar", "obter", "criar", "listar_membros", "adicionar_membro"],
            credencial_tipo="microsoft_graph",
            modelo_credencial=MODELO_GRAPH,
            campos=[
                _campo("grupo_id", "ID do grupo"),
                _campo("usuario_id", "ID do usuário"),
            ],
        ),
        _conector_rest(
            "microsoft_graph_sharepoint",
            "Microsoft Graph · SharePoint",
            "📚",
            "#0078D4",
            "Buscar sites, listar unidades e arquivos do SharePoint/OneDrive.",
            "https://learn.microsoft.com/graph/api/resources/sharepoint",
            "Microsoft 365",
            "microsoftonedrive",
            ["buscar_sites", "listar_unidades", "listar_arquivos", "obter_arquivo"],
            credencial_tipo="microsoft_graph",
            modelo_credencial=MODELO_GRAPH,
            campos=[
                _campo("site_id", "ID do site"),
                _campo("drive_id", "ID da unidade"),
                _campo("item_id", "ID do item"),
            ],
        ),
        _conector_rest(
            "microsoft_graph_planner",
            "Microsoft Graph · Planner",
            "🗂️",
            "#0078D4",
            "Listar e criar tarefas do Microsoft Planner.",
            "https://learn.microsoft.com/graph/api/resources/planner",
            "Microsoft 365",
            "microsoftteams",
            ["listar_tarefas_usuario", "listar_tarefas_plano", "criar", "obter"],
            credencial_tipo="microsoft_graph",
            modelo_credencial=MODELO_GRAPH,
            campos=[
                _campo("usuario_id", "ID do usuário"),
                _campo("plano_id", "ID do plano"),
                _campo("tarefa_id", "ID da tarefa"),
                _campo("titulo", "Título"),
            ],
        ),
        _conector_rest(
            "microsoft_graph_todo",
            "Microsoft Graph · To Do",
            "✔️",
            "#0078D4",
            "Listar listas e tarefas do Microsoft To Do.",
            "https://learn.microsoft.com/graph/api/resources/todo",
            "Microsoft 365",
            "microsoftoutlook",
            ["listar_listas", "criar_lista", "listar_tarefas", "criar_tarefa"],
            credencial_tipo="microsoft_graph",
            modelo_credencial=MODELO_GRAPH,
            campos=[
                _campo("lista_id", "ID da lista"),
                _campo("titulo", "Título"),
            ],
        ),
        _conector_rest(
            "microsoft_webhook",
            "Webhook do Teams",
            "🔔",
            "#6264A7",
            "Enviar cards adaptativos para um webhook do Teams.",
            "https://learn.microsoft.com/microsoftteams/platform/webhooks-and-connectors",
            "Microsoft 365",
            "microsoftteams",
            ["enviar"],
            campos=[
                _campo(
                    "base_url",
                    "URL do webhook",
                    placeholder="https://outlook.office.com/webhook/...",
                    obrigatorio=True,
                ),
                _campo("titulo", "Título"),
                _campo("texto", "Texto", "textarea"),
            ],
        ),
        _conector_rest(
            "zoom",
            "Zoom",
            "🎥",
            "#2D8CFF",
            "Listar usuários e criar/consultar reuniões no Zoom.",
            "https://developers.zoom.us/docs/api/rest/",
            "Produtividade",
            "zoom",
            ["listar_usuarios", "criar_reuniao", "listar_reunioes", "obter_reuniao"],
            credencial_tipo="token",
            modelo_credencial=MODELO_TOKEN,
            campos=[
                _campo("usuario_id", "ID do usuário", placeholder="me"),
                _campo("reuniao_id", "ID da reunião"),
                _campo("topico", "Tópico"),
            ],
        ),
        _conector_rest(
            "calendly",
            "Calendly",
            "🗓️",
            "#00A2FF",
            "Listar eventos agendados e criar eventos no Calendly.",
            "https://developer.calendly.com/api-docs",
            "Produtividade",
            "calendly",
            ["listar_eventos", "obter_evento", "criar_evento"],
            credencial_tipo="token",
            modelo_credencial=MODELO_TOKEN,
            campos=[
                _campo("evento_id", "ID do evento"),
                _campo("url", "URL do evento"),
            ],
        ),
        _conector_rest(
            "pipedrive",
            "Pipedrive",
            "🧠",
            "#1FA463",
            "Gerenciar pessoas e negócios (deals) no Pipedrive.",
            "https://developers.pipedrive.com/docs/api/v1",
            "CRM",
            "generico",
            ["listar_pessoas", "criar_pessoa", "listar_deals", "criar_deal", "obter_deal"],
            credencial_tipo="token",
            modelo_credencial=MODELO_TOKEN,
            campos=[
                _campo("id", "ID do registro"),
                _campo("nome", "Nome"),
                _campo("email", "E-mail"),
                _campo("titulo", "Título do negócio"),
                _campo("valor", "Valor"),
            ],
        ),
        _conector_rest(
            "hubspot",
            "HubSpot",
            "🧲",
            "#FF7A59",
            "Criar/listar contatos e negócios no HubSpot CRM.",
            "https://developers.hubspot.com/docs/api/overview",
            "CRM",
            "hubspot",
            ["listar_contatos", "criar_contato", "listar_deals", "criar_deal", "obter"],
            credencial_tipo="token",
            modelo_credencial=MODELO_TOKEN,
            campos=[
                _campo("id", "ID do registro"),
                _campo("email", "E-mail"),
                _campo("nome", "Nome"),
                _campo("titulo", "Título do negócio"),
                _campo("valor", "Valor"),
            ],
        ),
        {
            "tipo": "renderizar_template",
            "nome": "Renderizar texto",
            "categoria": "Variáveis",
            "icone": "🧾",
            "cor": "#1F5FD1",
            "descricao": "Aplica {{ variaveis }} em um texto e devolve o resultado.",
            "docs": "",
            "entradas": 1,
            "saidas": 1,
            "conjunto": "Variáveis",
            "logo": "/static/img/logos/transformar.svg",
            "campos": [
                _campo(
                    "modelo",
                    "Modelo",
                    "textarea",
                    placeholder="Olá, {{ vars.nome }}!",
                    obrigatorio=True,
                )
            ],
        },
        {
            "tipo": "validar_variaveis",
            "nome": "Validar variáveis",
            "categoria": "Variáveis",
            "icone": "🔎",
            "cor": "#1FA463",
            "descricao": "Confere se variáveis obrigatórias foram definidas no fluxo.",
            "docs": "",
            "entradas": 1,
            "saidas": 1,
            "conjunto": "Variáveis",
            "logo": "/static/img/logos/variavel.svg",
            "campos": [
                _campo("nomes", "Nomes", placeholder="nome, cpf, valor", obrigatorio=True),
                _campo("falhar", "Falhar se faltar", "checkbox", padrao=True),
            ],
        },
        {
            "tipo": "mesclar_dados",
            "nome": "Mesclar dados",
            "categoria": "Variáveis",
            "icone": "🧬",
            "cor": "#1F5FD1",
            "descricao": "Junta dois objetos ou duas listas em um único resultado.",
            "docs": "",
            "entradas": 1,
            "saidas": 1,
            "conjunto": "Variáveis",
            "logo": "/static/img/logos/transformar.svg",
            "campos": [
                _campo("destino", "Destino (JSON)", "textarea", placeholder='{"a": 1}'),
                _campo("origem", "Origem (JSON)", "textarea", placeholder='{"b": 2}'),
            ],
        },
        {
            "tipo": "mapear_valores",
            "nome": "Mapear valores",
            "categoria": "Variáveis",
            "icone": "🔁",
            "cor": "#FFD84D",
            "descricao": "Traduz um valor usando um mapa chave/valor em JSON.",
            "docs": "",
            "entradas": 1,
            "saidas": 1,
            "conjunto": "Variáveis",
            "logo": "/static/img/logos/transformar.svg",
            "campos": [
                _campo("valor", "Valor", obrigatorio=True),
                _campo(
                    "mapeamento",
                    "Mapeamento (JSON)",
                    "textarea",
                    placeholder='{"SP": "São Paulo"}',
                    obrigatorio=True,
                ),
                _campo("padrao", "Valor padrão"),
            ],
        },
        {
            "tipo": "tabela_decisao",
            "nome": "Tabela de decisão",
            "categoria": "Variáveis",
            "icone": "🧭",
            "cor": "#9B6B43",
            "descricao": "Avalia regras em ordem e devolve a ação da primeira que casar.",
            "docs": "",
            "entradas": 1,
            "saidas": 1,
            "conjunto": "Variáveis",
            "logo": "/static/img/logos/condicao.svg",
            "campos": [
                _campo("entrada", "Entrada (JSON)", "textarea", placeholder='{"uf": "SP"}'),
                _campo(
                    "regras",
                    "Regras (JSON)",
                    "textarea",
                    placeholder='[{"quando":{"uf":"SP"},"entao":"Aprovado"}]',
                    obrigatorio=True,
                ),
                _campo("padrao", "Ação padrão"),
            ],
        },
        {
            "tipo": "utilidades_br",
            "nome": "Utilidades Brasil",
            "categoria": "Dados",
            "icone": "🇧🇷",
            "cor": "#FFD84D",
            "descricao": "Validar/formatar CPF, CNPJ, CEP, telefone, moeda e data.",
            "docs": "",
            "entradas": 1,
            "saidas": 1,
            "conjunto": "Dados",
            "logo": "/static/img/logos/generico.svg",
            "campos": [
                _campo(
                    "acao",
                    "Ação",
                    "select",
                    opcoes=[
                        "cpf_validar",
                        "cpf_formatar",
                        "cnpj_validar",
                        "cnpj_formatar",
                        "cep_formatar",
                        "telefone_formatar",
                        "moeda",
                        "data_br",
                    ],
                    padrao="cpf_validar",
                ),
                _campo("valor", "Valor", obrigatorio=True),
            ],
        },
        {
            "tipo": "sap_document_ai",
            "nome": "SAP Document AI",
            "categoria": "SAP",
            "icone": "🧾",
            "cor": "#1F5FD1",
            "descricao": (
                "Extrai dados de documentos com SAP Document AI "
                "(Document Information Extraction)."
            ),
            "docs": "https://help.sap.com/docs/document-ai/sap-document-ai/document-api",
            "entradas": 1,
            "saidas": 1,
            "credencial_tipo": "sap_document_ai",
            "modelo_credencial": {
                "client_id": "seu-client-id",
                "client_secret": "seu-client-secret",
                "token_url": "https://seu-tenant.authentication.eu10.hana.ondemand.com/oauth/token",
                "api_url": "https://seu-tenant.document-information-extraction.eu10.cs.sap.com",
            },
            "campos": [
                _campo(
                    "acao",
                    "Ação",
                    "select",
                    opcoes=[
                        "token",
                        "capacidades",
                        "listar_clientes",
                        "criar_cliente",
                        "enviar_documento",
                        "consultar_job",
                        "extrair_documento",
                        "remover_cliente",
                    ],
                    padrao="extrair_documento",
                ),
                _campo("credencial", "Credencial", "credencial", obrigatorio=True),
                _campo(
                    "api_url",
                    "URL da API",
                    placeholder="https://tenant.document-information-extraction...",
                    ajuda="Opcional: sobrescreve a URL da credencial.",
                ),
                _campo(
                    "token_url",
                    "URL do token OAuth",
                    placeholder="https://tenant.authentication.../oauth/token",
                    ajuda="Opcional: sobrescreve a URL da credencial.",
                ),
                _campo(
                    "cliente_id",
                    "Cliente lógico",
                    placeholder="default",
                    padrao="default",
                    ajuda="Client ID lógico usado nas opções de extração.",
                ),
                _campo(
                    "tipo_documento",
                    "Tipo de documento",
                    placeholder="invoice",
                    padrao="invoice",
                    ajuda="Usar 'default' para detectar automaticamente.",
                ),
                _campo(
                    "nome_cliente",
                    "Nome do cliente",
                    mostrar_se={"acao": ["criar_cliente"]},
                ),
                _campo(
                    "id_cliente_remover",
                    "ID do cliente",
                    mostrar_se={"acao": ["remover_cliente"]},
                ),
                _campo(
                    "arquivo",
                    "Arquivo",
                    placeholder="data/output/nota.pdf",
                    ajuda="Caminho dentro do projeto ou da pasta de dados do Cloud.",
                    mostrar_se={"acao": ["enviar_documento", "extrair_documento"]},
                ),
                _campo(
                    "arquivo_base64",
                    "Arquivo em Base64",
                    "textarea",
                    ajuda="Alternativa ao caminho: conteúdo Base64 (aceita data URI).",
                    mostrar_se={"acao": ["enviar_documento", "extrair_documento"]},
                ),
                _campo(
                    "arquivo_nome",
                    "Nome do arquivo",
                    placeholder="nota-fiscal.pdf",
                    mostrar_se={"acao": ["enviar_documento", "extrair_documento"]},
                ),
                _campo(
                    "id_job",
                    "ID do job",
                    placeholder="d4a0...",
                    mostrar_se={"acao": ["consultar_job"]},
                ),
                _campo(
                    "campos_cabecalho",
                    "Campos do cabeçalho",
                    "textarea",
                    placeholder='["documentNumber", "grossAmount"]',
                    ajuda="JSON em lista ou texto separado por vírgula.",
                    mostrar_se={"acao": ["enviar_documento", "extrair_documento"]},
                ),
                _campo(
                    "campos_linha",
                    "Campos de itens",
                    "textarea",
                    placeholder='["description", "quantity"]',
                    ajuda="JSON em lista ou texto separado por vírgula.",
                    mostrar_se={"acao": ["enviar_documento", "extrair_documento"]},
                ),
                _campo(
                    "schema_name",
                    "Nome do schema",
                    mostrar_se={"acao": ["enviar_documento", "extrair_documento"]},
                ),
                _campo(
                    "schema_version",
                    "Versão do schema",
                    mostrar_se={"acao": ["enviar_documento", "extrair_documento"]},
                ),
                _campo(
                    "enriquecimento",
                    "Enriquecimento",
                    "textarea",
                    placeholder='{"customFields": []}',
                    ajuda="JSON opcional com parâmetros de enrichment.",
                    mostrar_se={"acao": ["enviar_documento", "extrair_documento"]},
                ),
                _campo(
                    "limite",
                    "Limite",
                    "number",
                    padrao=100,
                    mostrar_se={"acao": ["listar_clientes"]},
                ),
                _campo(
                    "esperar",
                    "Esperar conclusão",
                    "checkbox",
                    padrao=True,
                    mostrar_se={"acao": ["extrair_documento"]},
                ),
                _campo(
                    "tentativas",
                    "Tentativas",
                    "number",
                    padrao=20,
                    mostrar_se={"acao": ["extrair_documento"]},
                ),
                _campo(
                    "intervalo",
                    "Intervalo (s)",
                    "number",
                    padrao=3,
                    mostrar_se={"acao": ["extrair_documento"]},
                ),
                _campo("timeout", "Timeout (s)", "number", padrao=60),
            ],
        },
    ]
)
CATALOGO[2:2] = CONECTORES_GATILHOS
CATALOGO.append(CONECTOR_BANCO)
CATALOGO.append(CONECTOR_SAP_S4)
CATALOGO.append(CONECTOR_ORACLE)
CATALOGO.append(CONECTOR_TOTVS)
CATALOGO.append(CONECTOR_PUSHINPAY)
CATALOGO.extend(CONECTORES_FUNCOES)

CONJUNTOS = {
    "gatilho_manual": "Gatilhos",
    "gatilho_webhook": "Gatilhos",
    "http": "Web",
    "email": "E-mail",
    "excel": "Dados",
    "slack": "Comunicação",
    "teams": "Microsoft 365",
    "telegram": "Comunicação",
    "discord": "Comunicação",
    "whatsapp": "Comunicação",
    "google_sheets": "Google Workspace",
    "notion": "Integrações",
    "airtable": "Integrações",
    "github": "Integrações",
    "stripe": "Integrações",
    "openai": "Integrações",
    "condicao": "Lógica",
    "json": "Dados",
    "espera": "Lógica",
    "log": "Lógica",
    "fim": "Lógica",
    "microsoft_graph_email": "Microsoft 365",
    "microsoft_graph_teams": "Microsoft 365",
    "microsoft_graph_calendar": "Microsoft 365",
    "microsoft_graph_excel": "Microsoft 365",
    "microsoft_graph_onedrive": "Microsoft 365",
    "variavel": "Variáveis",
    "transformar": "Variáveis",
    "gitlab": "Git",
    "bitbucket": "Git",
    "github_issues": "Git",
    "github_actions": "Git",
    "git_release": "Git",
    "jira": "Git",
    "google_drive": "Google Workspace",
    "google_docs": "Google Workspace",
    "google_gmail": "Google Workspace",
    "google_calendar": "Google Workspace",
    "google_tasks": "Google Workspace",
    "google_contacts": "Google Workspace",
    "google_forms": "Google Workspace",
    "google_bigquery": "Google Workspace",
    "microsoft_graph_users": "Microsoft 365",
    "microsoft_graph_groups": "Microsoft 365",
    "microsoft_graph_sharepoint": "Microsoft 365",
    "microsoft_graph_planner": "Microsoft 365",
    "microsoft_graph_todo": "Microsoft 365",
    "microsoft_webhook": "Microsoft 365",
    "zoom": "Produtividade",
    "calendly": "Produtividade",
    "pipedrive": "CRM",
    "hubspot": "CRM",
    "renderizar_template": "Variáveis",
    "validar_variaveis": "Variáveis",
    "mesclar_dados": "Variáveis",
    "mapear_valores": "Variáveis",
    "tabela_decisao": "Variáveis",
    "utilidades_br": "Dados",
    "sap_document_ai": "SAP",
    "oracle_fornecedores": "Oracle",
    "totvs_fornecedores": "TOTVS",
}

LOGOS = {
    "gatilho_manual": "play",
    "gatilho_webhook": "webhook",
    "http": "httpie",
    "email": "email",
    "excel": "microsoftexcel",
    "slack": "slack",
    "teams": "microsoftteams",
    "telegram": "telegram",
    "discord": "discord",
    "whatsapp": "whatsapp",
    "google_sheets": "googlesheets",
    "notion": "notion",
    "airtable": "airtable",
    "github": "github",
    "stripe": "stripe",
    "openai": "openai",
    "condicao": "condicao",
    "json": "json",
    "espera": "clock",
    "log": "log",
    "fim": "stop",
    "microsoft_graph_email": "microsoftoutlook",
    "microsoft_graph_teams": "microsoftteams",
    "microsoft_graph_calendar": "microsoftoutlook",
    "microsoft_graph_excel": "microsoftexcel",
    "microsoft_graph_onedrive": "microsoftonedrive",
    "variavel": "variavel",
    "transformar": "transformar",
    "gitlab": "gitlab",
    "bitbucket": "bitbucket",
    "github_issues": "github",
    "github_actions": "github",
    "git_release": "github",
    "jira": "jira",
    "google_drive": "googledrive",
    "google_docs": "googledocs",
    "google_gmail": "gmail",
    "google_calendar": "googlecalendar",
    "google_tasks": "googletasks",
    "google_contacts": "generico",
    "google_forms": "googleforms",
    "google_bigquery": "googlebigquery",
    "microsoft_graph_users": "microsoftoutlook",
    "microsoft_graph_groups": "microsoftteams",
    "microsoft_graph_sharepoint": "microsoftonedrive",
    "microsoft_graph_planner": "microsoftteams",
    "microsoft_graph_todo": "microsoftoutlook",
    "microsoft_webhook": "microsoftteams",
    "zoom": "zoom",
    "calendly": "calendly",
    "pipedrive": "generico",
    "hubspot": "hubspot",
    "renderizar_template": "transformar",
    "validar_variaveis": "variavel",
    "mesclar_dados": "transformar",
    "mapear_valores": "transformar",
    "tabela_decisao": "condicao",
    "utilidades_br": "generico",
    "sap_document_ai": "generico",
}

CONJUNTOS_ORDEM = [
    "Todos",
    "Gatilhos",
    "Microsoft 365",
    "E-mail",
    "Comunicação",
    "Google Workspace",
    "Dados",
    "Integrações",
    "Web",
    "Lógica",
    "Variáveis",
    "Git",
    "Produtividade",
    "CRM",
    "SAP",
    "Oracle",
    "TOTVS",
    "Pagamentos",
    "Funções Capivara",
]

CATALOGO.extend(nos_extras.CONECTORES)

# Logos que vencem o que o módulo do conector declarou (vários nasceram com o genérico).
# Os de marca vêm do Simple Icons (CC0); os demais são desenhos próprios de traço.
LOGOS_DEDICADOS = {
    "google_contacts": "contatos",
    "pipedrive": "crm",
    "utilidades_br": "utilidades-br",
    "sap_document_ai": "sap",
    "sap_business_partner": "sap",
    "oracle_fornecedores": "oracle",
    "totvs_fornecedores": "totvs",
    "pushinpay": "pix",
    "capivara_datas": "capivara-datas",
    "capivara_numeros": "capivara-numeros",
    "capivara_variaveis": "capivara-variaveis",
    "capivara_texto": "capivara-texto",
    "capivara_documentos": "capivara-documentos",
    "capivara_fiscal": "capivara-fiscal",
    "gatilho_loja": "loja",
}
LOGOS_COLORIDOS = {
    "lagoa": "/static/img/capivara.svg",
    "gatilho_lagoa": "/static/img/capivara.svg",
}

CONJUNTOS_ORDEM[CONJUNTOS_ORDEM.index("Lógica") + 1:CONJUNTOS_ORDEM.index("Lógica") + 1] = [
    "Jornadas", "Marketing",
]
CONJUNTOS_ORDEM.extend(["Lojas", "Capivara"])

_CAMPOS_MARKETING_EMAIL = [
    _campo("marketing", "Mensagem de marketing", "checkbox", padrao=False,
           ajuda="Respeita o descadastro (LGPD), põe o link de saída e mede aberturas e cliques.",
           mostrar_se={"acao": ["enviar"]}),
    _campo("usar_marca", "Montar com a marca", "checkbox", padrao=False,
           ajuda="Usa a marca (Marketing → Marca): título, o texto acima e um botão.",
           mostrar_se={"acao": ["enviar"]}),
    _campo("titulo", "Título do e-mail", mostrar_se={"acao": ["enviar"]}),
    _campo("botao_texto", "Texto do botão", placeholder="Ver meu pedido",
           mostrar_se={"acao": ["enviar"]}),
    _campo("botao_url", "Link do botão", placeholder="https://...",
           mostrar_se={"acao": ["enviar"]}),
]
_CAMPOS_AVANCADOS = [
    _campo("_tentativas", "Tentar de novo se falhar (vezes)", "number", padrao=0,
           ajuda="0 a 5 novas tentativas antes de dar erro."),
    _campo("_intervalo", "Intervalo entre tentativas (s)", "number", padrao=5),
    _campo("_continuar_em_erro", "Continuar o fluxo mesmo se este passo falhar", "checkbox",
           padrao=False),
]
_SEM_AVANCADOS = {"condicao", "escolher", "para_cada", "esperar", "fim", "log", "espera",
                  "verificar_supressao"}

for _item in CATALOGO:
    if _item["tipo"] == "email":
        _item["campos"].extend(_CAMPOS_MARKETING_EMAIL)
    if _item["tipo"] == "whatsapp":
        _item["campos"].append(_campo(
            "marketing", "Mensagem de marketing", "checkbox", padrao=False,
            ajuda="Não envia para quem respondeu SAIR/PARAR ou está na lista de descadastro.",
        ))
    if _item.get("entradas", 1) and _item["tipo"] not in _SEM_AVANCADOS:
        _item["campos"].extend(dict(campo) for campo in _CAMPOS_AVANCADOS)
    _item.setdefault("conjunto", CONJUNTOS.get(_item["tipo"], _item.get("categoria", "Ações")))
    _item.setdefault("logo", f"/static/img/logos/{LOGOS.get(_item['tipo'], 'generico')}.svg")
    if _item["tipo"] in LOGOS_DEDICADOS:
        _item["logo"] = f"/static/img/logos/{LOGOS_DEDICADOS[_item['tipo']]}.svg"
    if _item["tipo"] in LOGOS_COLORIDOS:
        # desenho colorido (a capivara): a tela mostra como imagem, não como máscara de uma cor
        _item["logo"] = LOGOS_COLORIDOS[_item["tipo"]]
        _item["logo_colorido"] = True

CATALOGO_POR_TIPO = {item["tipo"]: item for item in CATALOGO}


def _credencial(nome: str | None) -> dict[str, Any]:
    if not nome:
        return {}
    registro = obter_credencial(nome, mascarar_dados=False)
    from .saas import empresa_da_execucao

    empresa = empresa_da_execucao.get()
    if not registro or (empresa and registro.get("empresa_id") != empresa):
        # No SaaS, um fluxo só usa credenciais da própria empresa.
        raise ValueError(f"Credencial '{nome}' não encontrada.")
    return registro.get("dados", {})


def _timeout(config: dict[str, Any]) -> float:
    try:
        return max(1.0, min(float(config.get("timeout") or 20), 60.0))
    except (TypeError, ValueError):
        return 20.0


def _http(config: dict[str, Any]) -> dict[str, Any]:
    url = str(config.get("url") or "").strip()
    if not url:
        raise ValueError("Informe a URL da requisição.")
    validar_url(url)
    metodo = str(config.get("metodo") or "GET").upper()
    headers = json_ou_texto(config.get("headers"), {}) or {}
    if not isinstance(headers, dict):
        raise ValueError("Headers precisam ser um objeto JSON.")
    corpo = json_ou_texto(config.get("corpo"), None)
    cred = _credencial(config.get("credencial"))
    auth = None
    if cred:
        tipo = str(cred.get("tipo") or "bearer").lower()
        if tipo == "basic":
            auth = (str(cred.get("usuario", "")), str(cred.get("senha", "")))
        elif tipo == "api_key":
            headers[str(cred.get("nome") or "X-API-Key")] = str(cred.get("valor", ""))
        elif cred.get("token"):
            headers.setdefault("Authorization", f"Bearer {cred['token']}")
    kwargs: dict[str, Any] = {
        "method": metodo,
        "url": url,
        "headers": headers,
        "timeout": _timeout(config),
        "follow_redirects": True,
    }
    if auth:
        kwargs["auth"] = auth
    if corpo not in (None, "") and metodo not in {"GET", "HEAD"}:
        if isinstance(corpo, (dict, list)):
            kwargs["json"] = corpo
        else:
            kwargs["content"] = str(corpo)
    with httpx.Client() as cliente:
        resposta = cliente.request(**kwargs)
    texto = resposta.text[:20000]
    try:
        dados = resposta.json()
    except ValueError:
        dados = None
    if resposta.status_code >= 400:
        raise ValueError(f"HTTP {resposta.status_code}: {texto[:800]}")
    return {
        "status": resposta.status_code,
        "content_type": resposta.headers.get("content-type", ""),
        "json": dados,
        "texto": texto,
    }


def _como_lista(valor: Any) -> list[Any]:
    if valor is None or valor == "":
        return []
    if isinstance(valor, list):
        return valor
    if isinstance(valor, str):
        texto = valor.strip()
        if texto.startswith("["):
            try:
                dados = json.loads(texto)
                if isinstance(dados, list):
                    return dados
            except json.JSONDecodeError:
                pass
        return [parte.strip() for parte in re.split(r"[;,]", texto) if parte.strip()]
    return [valor]


def _enderecos(valor: Any) -> list[str]:
    return [str(item).strip() for item in _como_lista(valor) if str(item).strip()]


def _booleano(valor: Any) -> bool:
    if isinstance(valor, bool):
        return valor
    return str(valor).strip().lower() in {"1", "true", "sim", "yes", "s"}


def _nome_seguro(nome: str) -> str:
    limpo = Path(str(nome or "anexo")).name
    limpo = re.sub(r"[^A-Za-z0-9._-]+", "_", limpo).strip("._")
    return limpo or "anexo"


def _anexo_bytes(item: Any) -> tuple[str, str, bytes]:
    if isinstance(item, str):
        texto = item.strip()
        if texto.startswith("data:"):
            cabecalho, _, dados = texto.partition(",")
            mime = cabecalho[5:].split(";")[0] or "application/octet-stream"
            return "anexo", mime, base64.b64decode(dados)
        caminho = _caminho_seguro(texto)
        if not caminho.exists() or not caminho.is_file():
            raise ValueError(f"Anexo não encontrado: {texto}")
        mime = mimetypes.guess_type(caminho.name)[0] or "application/octet-stream"
        return caminho.name, mime, caminho.read_bytes()
    if isinstance(item, dict):
        nome = str(item.get("nome") or "anexo")
        if item.get("base64"):
            mime = str(
                item.get("mime")
                or mimetypes.guess_type(nome)[0]
                or "application/octet-stream"
            )
            return nome, mime, base64.b64decode(str(item["base64"]))
        caminho_bruto = item.get("caminho") or item.get("arquivo")
        if caminho_bruto:
            caminho = _caminho_seguro(str(caminho_bruto))
            if not caminho.exists() or not caminho.is_file():
                raise ValueError(f"Anexo não encontrado: {caminho_bruto}")
            mime = str(
                item.get("mime")
                or mimetypes.guess_type(caminho.name)[0]
                or "application/octet-stream"
            )
            return str(item.get("nome") or caminho.name), mime, caminho.read_bytes()
    raise ValueError(
        "Anexo inválido. Use caminho em data/output ou objeto com base64."
    )


def _email_credencial(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    if not cred:
        raise ValueError("Selecione uma credencial de e-mail.")
    return cred


def _smtp_conectar(cred: dict[str, Any]) -> smtplib.SMTP:
    host = str(cred.get("host") or "")
    porta = int(cred.get("porta") or 587)
    usuario = str(cred.get("usuario") or "")
    senha = str(cred.get("senha") or "")
    if not host or not usuario:
        raise ValueError("Credencial de e-mail precisa de host e usuário.")
    contexto = ssl.create_default_context()
    try:
        if porta == 465 or cred.get("ssl"):
            smtp: smtplib.SMTP = smtplib.SMTP_SSL(host, porta, context=contexto, timeout=20)
        else:
            smtp = smtplib.SMTP(host, porta, timeout=20)
            if cred.get("tls", True):
                smtp.starttls(context=contexto)
    except (OSError, smtplib.SMTPException) as exc:
        motivo = str(exc) or type(exc).__name__
        if isinstance(exc, TimeoutError):
            motivo = "tempo esgotado"
        raise ValueError(
            f"Não foi possível conectar ao servidor de e-mail {host}:{porta} ({motivo}). "
            "Confira host e porta na credencial (ex.: smtp.gmail.com:587)."
        ) from exc
    try:
        smtp.login(usuario, senha)
    except smtplib.SMTPAuthenticationError as exc:
        smtp.close()
        raise ValueError(
            f"O servidor {host} recusou usuário/senha de {usuario}. No Gmail, use uma "
            "senha de app (Conta Google › Segurança › Senhas de app)."
        ) from exc
    return smtp


def _email_enviar(config: dict[str, Any], contexto: dict[str, Any] | None = None) -> dict[str, Any]:
    from . import marketing

    para = _enderecos(config.get("para"))
    if not para:
        raise ValueError("Informe ao menos um destinatário.")
    if _booleano(config.get("marketing")):
        # Marketing: uma mensagem por pessoa (descadastro e métricas individuais), nunca
        # para quem pediu para sair.
        enviados, suprimidos = [], [e for e in para if marketing.suprimido("email", e)]
        for destinatario in [e for e in para if e not in suprimidos]:
            enviados.append(_email_um(config, [destinatario], contexto, marketing=True))
        return {
            "enviado": bool(enviados),
            "para": [e["para"][0] for e in enviados],
            "suprimidos": suprimidos,
            "assunto": str(config.get("assunto") or ""),
            "envios": [e["envio_id"] for e in enviados],
        }
    return _email_um(config, para, contexto, marketing=False)


def _email_um(config: dict[str, Any], para: list[str], contexto: dict[str, Any] | None,
              marketing: bool) -> dict[str, Any]:
    from . import marketing as mkt

    cred = _email_credencial(config)
    usuario = str(cred.get("usuario") or "")
    remetente = str(cred.get("remetente") or usuario)
    assunto = str(config.get("assunto") or "")
    envio_ids = [mkt.criar_envio("email", e, assunto, contexto) for e in para]
    mensagem = EmailMessage()
    mensagem["From"] = remetente
    mensagem["To"] = ", ".join(para)
    if _enderecos(config.get("cc")):
        mensagem["Cc"] = ", ".join(_enderecos(config.get("cc")))
    if _enderecos(config.get("bcc")):
        mensagem["Bcc"] = ", ".join(_enderecos(config.get("bcc")))
    mensagem["Subject"] = str(config.get("assunto") or "")
    corpo = str(config.get("corpo") or "")
    link_sair = mkt.link_descadastro("email", para[0]) if marketing else None
    if link_sair:
        mensagem["List-Unsubscribe"] = f"<{link_sair}>"
        mensagem["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    usar_html = _booleano(config.get("html"))
    if _booleano(config.get("usar_marca")):
        corpo, usar_html = mkt.montar_email_html(config, link_sair=link_sair), True
    elif link_sair:
        corpo += (
            f'<p style="font-size:12px;color:#8A8378"><a href="{link_sair}">Não quero mais receber '
            "estes e-mails</a></p>" if usar_html else f"\n\n--\nPara não receber mais: {link_sair}"
        )
    if usar_html and marketing:
        corpo = mkt.rastrear_html(corpo, envio_ids[0])
    if usar_html:
        mensagem.set_content("Seu cliente de e-mail não suporta HTML.")
        mensagem.add_alternative(corpo, subtype="html")
    else:
        mensagem.set_content(corpo)
    anexos = []
    for item in _como_lista(config.get("anexos")):
        nome, mime, dados = _anexo_bytes(item)
        maintype, _, subtype = mime.partition("/")
        mensagem.add_attachment(
            dados,
            maintype=maintype or "application",
            subtype=subtype or "octet-stream",
            filename=nome,
        )
        anexos.append(nome)
    try:
        with _smtp_conectar(cred) as smtp:
            smtp.send_message(mensagem)
    except Exception as exc:
        for envio_id in envio_ids:
            mkt.atualizar_envio(envio_id, "erro", erro=str(exc))
        raise
    for envio_id in envio_ids:
        mkt.atualizar_envio(envio_id, "enviado")
    return {
        "enviado": True,
        "para": para,
        "assunto": mensagem["Subject"],
        "anexos": anexos,
        "envio_id": envio_ids[0],
    }


def _email_testar(config: dict[str, Any]) -> dict[str, Any]:
    cred = _email_credencial(config)
    resultado: dict[str, Any] = {"smtp": {"ok": False}, "imap": {"ok": False}}
    try:
        with _smtp_conectar(cred) as smtp:
            codigo, mensagem = smtp.noop()
        resultado["smtp"] = {"ok": codigo == 250, "codigo": codigo, "resposta": str(mensagem)}
    except Exception as exc:  # noqa: BLE001 - o teste precisa reportar o erro
        resultado["smtp"] = {"ok": False, "erro": str(exc)}
    try:
        imap = _imap_conectar(cred)
        try:
            status, _ = imap.noop()
            resultado["imap"] = {"ok": status == "OK"}
        finally:
            imap.logout()
    except Exception as exc:  # noqa: BLE001 - o teste precisa reportar o erro
        resultado["imap"] = {"ok": False, "erro": str(exc)}
    return resultado


def _imap_conectar(cred: dict[str, Any]) -> imaplib.IMAP4:
    host = str(cred.get("imap_host") or cred.get("host") or "")
    usuario = str(cred.get("usuario") or "")
    senha = str(cred.get("senha") or "")
    if not host or not usuario:
        raise ValueError("Credencial de e-mail precisa de imap_host, usuário e senha.")
    porta = int(cred.get("imap_porta") or 993)
    try:
        if _booleano(cred.get("imap_ssl", True)):
            imap: imaplib.IMAP4 = imaplib.IMAP4_SSL(host, porta, timeout=20)
        else:
            imap = imaplib.IMAP4(host, porta, timeout=20)
            imap.starttls()
        imap.login(usuario, senha)
    except Exception as exc:
        raise ValueError(f"Falha ao conectar no IMAP: {exc}") from exc
    return imap


def _imap_pasta(imap: imaplib.IMAP4, pasta: Any, readonly: bool = True) -> str:
    nome = str(pasta or "INBOX")
    status, _ = imap.select(nome, readonly=readonly)
    if status != "OK":
        raise ValueError(f"Não foi possível abrir a pasta IMAP '{nome}'.")
    return nome


def _imap_uids(imap: imaplib.IMAP4, limite: int) -> list[int]:
    status, dados = imap.uid("search", None, "ALL")
    if status != "OK":
        raise ValueError("Falha ao pesquisar mensagens no IMAP.")
    uids = sorted(
        {int(parte) for parte in (dados[0] or b"").split() if parte.isdigit()},
        reverse=True,
    )
    return uids[:limite]


def _imap_mensagem(imap: imaplib.IMAP4, uid: Any) -> email.message.Message:
    status, dados = imap.uid("fetch", str(uid), "(RFC822)")
    if status != "OK":
        raise ValueError(f"Mensagem UID {uid} não encontrada.")
    bruto = None
    for item in dados or []:
        if isinstance(item, tuple) and len(item) > 1:
            bruto = item[1]
            break
    if not bruto:
        raise ValueError(f"Mensagem UID {uid} sem conteúdo.")
    return email.message_from_bytes(bruto, policy=policy.default)


def _cabecalho(msg: email.message.Message, nome: str) -> str:
    valor = msg.get(nome, "")
    try:
        return str(make_header(decode_header(str(valor))))
    except Exception:  # noqa: BLE001 - cabeçalho malformado não deve quebrar o fluxo
        return str(valor)


def _corpo_email(msg: email.message.Message) -> dict[str, str]:
    textos: list[str] = []
    htmls: list[str] = []
    for parte in msg.walk():
        if parte.is_multipart():
            continue
        disposicao = str(parte.get("Content-Disposition") or "").lower()
        if "attachment" in disposicao:
            continue
        tipo = parte.get_content_type()
        try:
            conteudo = parte.get_content()
        except Exception:  # noqa: BLE001 - fallback para payload bruto
            bruto = parte.get_payload(decode=True) or b""
            conteudo = bruto.decode(parte.get_content_charset() or "utf-8", errors="replace")
        if tipo == "text/plain":
            textos.append(str(conteudo))
        elif tipo == "text/html":
            htmls.append(str(conteudo))
    return {"texto": "\n".join(textos).strip(), "html": "\n".join(htmls).strip()}


def _anexos_email(msg: email.message.Message) -> list[dict[str, Any]]:
    anexos: list[dict[str, Any]] = []
    for parte in msg.walk():
        if parte.is_multipart():
            continue
        nome = parte.get_filename()
        if not nome:
            continue
        try:
            nome = str(make_header(decode_header(nome)))
        except Exception:  # noqa: BLE001 - nome malformado não deve quebrar o fluxo
            nome = str(nome)
        dados = parte.get_payload(decode=True) or b""
        anexos.append(
            {
                "nome": _nome_seguro(nome),
                "mime": parte.get_content_type(),
                "tamanho": len(dados),
                "dados": dados,
            }
        )
    return anexos


def _email_resumo(msg: email.message.Message, uid: int, tamanho: int, flags: str) -> dict[str, Any]:
    data = _cabecalho(msg, "Date")
    with contextlib.suppress(TypeError, ValueError):
        data = parsedate_to_datetime(data).isoformat(timespec="seconds")
    return {
        "uid": uid,
        "assunto": _cabecalho(msg, "Subject"),
        "de": _cabecalho(msg, "From"),
        "para": _cabecalho(msg, "To"),
        "data": data,
        "lido": "\\Seen" in flags,
        "tamanho": tamanho,
    }


def _email_listar(config: dict[str, Any]) -> dict[str, Any]:
    cred = _email_credencial(config)
    limite = max(1, min(int(config.get("limite") or 10), 50))
    imap = _imap_conectar(cred)
    try:
        pasta = _imap_pasta(imap, config.get("pasta"), readonly=True)
        mensagens = []
        for uid in _imap_uids(imap, limite):
            status, dados = imap.uid("fetch", str(uid), "(FLAGS)")
            flags = ""
            if status == "OK":
                flags = b" ".join(item for item in dados if isinstance(item, bytes)).decode(
                    errors="ignore"
                )
            msg = _imap_mensagem(imap, uid)
            tamanho = len(msg.as_bytes())
            mensagens.append(_email_resumo(msg, uid, tamanho, flags))
        return {"pasta": pasta, "total": len(mensagens), "mensagens": mensagens}
    finally:
        imap.logout()


def _email_ler(config: dict[str, Any]) -> dict[str, Any]:
    cred = _email_credencial(config)
    uid = str(config.get("uid") or "").strip()
    if not uid:
        raise ValueError("Informe o UID da mensagem.")
    imap = _imap_conectar(cred)
    try:
        pasta = _imap_pasta(imap, config.get("pasta"), readonly=True)
        msg = _imap_mensagem(imap, uid)
        corpo = _corpo_email(msg)
        anexos = [
            {chave: valor for chave, valor in anexo.items() if chave != "dados"}
            for anexo in _anexos_email(msg)
        ]
        resumo = _email_resumo(msg, int(uid), len(msg.as_bytes()), "")
        return {
            "pasta": pasta,
            **resumo,
            "cc": _cabecalho(msg, "Cc"),
            "texto": corpo["texto"],
            "html": corpo["html"],
            "anexos": anexos,
        }
    finally:
        imap.logout()


def _email_baixar_anexos(config: dict[str, Any]) -> dict[str, Any]:
    cred = _email_credencial(config)
    uid = str(config.get("uid") or "").strip()
    if not uid:
        raise ValueError("Informe o UID da mensagem.")
    imap = _imap_conectar(cred)
    try:
        _imap_pasta(imap, config.get("pasta"), readonly=False)
        msg = _imap_mensagem(imap, uid)
        pasta_destino = str(config.get("destino") or f"anexos/{uid}").strip()
        salvos = []
        for anexo in _anexos_email(msg):
            destino = _caminho_seguro(f"{pasta_destino}/{anexo['nome']}")
            destino.write_bytes(anexo["dados"])
            salvos.append(str(destino.relative_to(PASTA_SAIDAS.resolve())))
        if _booleano(config.get("marcar_lido")):
            imap.uid("store", uid, "+FLAGS", "(\\Seen)")
        return {"uid": int(uid), "salvos": salvos, "total": len(salvos)}
    finally:
        imap.logout()


def _email_mover(config: dict[str, Any]) -> dict[str, Any]:
    cred = _email_credencial(config)
    uid = str(config.get("uid") or "").strip()
    destino = str(config.get("destino") or "").strip()
    if not uid or not destino:
        raise ValueError("Informe o UID e a pasta de destino.")
    imap = _imap_conectar(cred)
    try:
        _imap_pasta(imap, config.get("pasta"), readonly=False)
        status, _ = imap.uid("copy", uid, destino)
        if status != "OK":
            raise ValueError(f"Não foi possível copiar a mensagem para '{destino}'.")
        imap.uid("store", uid, "+FLAGS", "(\\Deleted)")
        imap.expunge()
        return {"uid": int(uid), "movido_para": destino}
    finally:
        imap.logout()


def _email_marcar(config: dict[str, Any], lido: bool = True) -> dict[str, Any]:
    cred = _email_credencial(config)
    uid = str(config.get("uid") or "").strip()
    if not uid:
        raise ValueError("Informe o UID da mensagem.")
    imap = _imap_conectar(cred)
    try:
        _imap_pasta(imap, config.get("pasta"), readonly=False)
        sinal = "+FLAGS" if lido else "-FLAGS"
        status, _ = imap.uid("store", uid, sinal, "(\\Seen)")
        if status != "OK":
            raise ValueError("Não foi possível alterar o status da mensagem.")
        return {"uid": int(uid), "lido": lido}
    finally:
        imap.logout()


def _email(config: dict[str, Any], contexto: dict[str, Any] | None = None) -> dict[str, Any]:
    acao = str(config.get("acao") or "enviar").lower()
    if acao == "enviar":
        return _email_enviar(config, contexto)
    if acao == "testar_conexao":
        return _email_testar(config)
    if acao == "listar":
        return _email_listar(config)
    if acao == "ler":
        return _email_ler(config)
    if acao == "baixar_anexos":
        return _email_baixar_anexos(config)
    if acao == "mover":
        return _email_mover(config)
    if acao == "marcar_lido":
        return _email_marcar(config, lido=True)
    if acao == "marcar_nao_lido":
        return _email_marcar(config, lido=False)
    raise ValueError(f"Ação de e-mail desconhecida: {acao}")


def _caminho_seguro(caminho: str) -> Path:
    relativo = Path(str(caminho or "").strip())
    if not relativo.name:
        raise ValueError("Informe o arquivo Excel.")
    destino = (PASTA_SAIDAS / relativo).resolve()
    if PASTA_SAIDAS.resolve() not in destino.parents and destino != PASTA_SAIDAS.resolve():
        raise ValueError("O arquivo precisa ficar dentro de data/output.")
    destino.parent.mkdir(parents=True, exist_ok=True)
    return destino


def _excel(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "criar").lower()
    destino = _caminho_seguro(str(config.get("caminho") or "planilha.xlsx"))
    if acao == "ler":
        if not destino.exists():
            raise ValueError(f"Arquivo não encontrado: {destino.name}")
        livro = load_workbook(destino, data_only=True)
        aba = str(config.get("aba") or "").strip()
        planilha = livro[aba] if aba and aba in livro.sheetnames else livro.active
        linhas = list(planilha.iter_rows(values_only=True))
        if not linhas:
            return {"arquivo": destino.name, "linhas": []}
        cabecalho = [str(valor or "") for valor in linhas[0]]
        dados = [
            {cabecalho[i]: linha[i] for i in range(len(cabecalho))}
            for linha in linhas[1:]
        ]
        return {"arquivo": destino.name, "aba": planilha.title, "linhas": dados}
    dados = json_ou_texto(config.get("dados"), [])
    if not isinstance(dados, list):
        raise ValueError("Os dados do Excel precisam ser uma lista de objetos.")
    livro = Workbook()
    planilha = livro.active
    if str(config.get("aba") or "").strip():
        planilha.title = str(config["aba"]).strip()[:31]
    if dados and isinstance(dados[0], dict):
        cabecalho = list(dados[0].keys())
        planilha.append(cabecalho)
        for item in dados:
            planilha.append([item.get(coluna) for coluna in cabecalho])
    else:
        for linha in dados:
            planilha.append(linha if isinstance(linha, list) else [linha])
    livro.save(destino)
    return {"arquivo": destino.name, "aba": planilha.title, "linhas": len(dados)}


def _slack(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    webhook = str(config.get("webhook_url") or cred.get("webhook_url") or "").strip()
    texto = str(config.get("texto") or "")
    if webhook:
        validar_url(webhook)
        resposta = httpx.post(webhook, json={"text": texto}, timeout=20)
        resposta.raise_for_status()
        return {"enviado": True, "via": "webhook", "status": resposta.status_code}
    token = str(cred.get("bot_token") or cred.get("token") or "")
    if not token:
        raise ValueError("Informe webhook_url ou uma credencial com bot_token.")
    resposta = httpx.post(
        "https://slack.com/api/chat.postMessage",
        headers={"Authorization": f"Bearer {token}"},
        json={"channel": str(config.get("canal") or ""), "text": texto},
        timeout=20,
    )
    resposta.raise_for_status()
    dados = resposta.json()
    if not dados.get("ok"):
        raise ValueError(f"Slack recusou: {dados.get('error', 'erro desconhecido')}")
    return {"enviado": True, "via": "api", "ts": dados.get("ts")}


def _teams(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    webhook = str(config.get("webhook_url") or cred.get("webhook_url") or "").strip()
    if not webhook:
        raise ValueError("Informe o webhook do Teams.")
    validar_url(webhook)
    titulo = str(config.get("titulo") or "Capivara Cloud")
    texto = str(config.get("texto") or "")
    resposta = httpx.post(
        webhook,
        json={"text": f"**{titulo}**\n\n{texto}"},
        timeout=20,
    )
    resposta.raise_for_status()
    return {"enviado": True, "status": resposta.status_code}


def _google_sheets(config: dict[str, Any]) -> dict[str, Any]:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    cred = _credencial(config.get("credencial"))
    bruto = cred.get("service_account_json") or cred.get("json") or cred
    info = json.loads(bruto) if isinstance(bruto, str) else bruto
    if not isinstance(info, dict) or not info.get("client_email"):
        raise ValueError("Credencial Google precisa do JSON da conta de serviço.")
    credenciais = service_account.Credentials.from_service_account_info(
        info,
        scopes=["https://www.googleapis.com/auth/spreadsheets"],
    )
    credenciais.refresh(Request())
    headers = {"Authorization": f"Bearer {credenciais.token}"}
    spreadsheet = str(config.get("spreadsheet_id") or "")
    range_ = str(config.get("range") or "")
    if not spreadsheet or not range_:
        raise ValueError("Informe spreadsheet_id e range.")
    valores = quote(range_, safe="")
    base = (
        "https://sheets.googleapis.com/v4/spreadsheets/"
        f"{spreadsheet}/values/{valores}"
    )
    acao = str(config.get("acao") or "append").lower()
    if acao == "read":
        resposta = httpx.get(base, headers=headers, timeout=30)
        resposta.raise_for_status()
        return {"valores": resposta.json().get("values", [])}
    valores = json_ou_texto(config.get("valores"), [])
    if isinstance(valores, list) and valores and isinstance(valores[0], dict):
        cabecalho = list(valores[0].keys())
        valores = [cabecalho] + [[item.get(coluna) for coluna in cabecalho] for item in valores]
    resposta = httpx.post(
        f"{base}:append",
        headers=headers,
        params={"valueInputOption": "USER_ENTERED"},
        json={"values": valores},
        timeout=30,
    )
    resposta.raise_for_status()
    return resposta.json()


def _telegram(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    token = str(cred.get("bot_token") or cred.get("token") or "")
    if not token:
        raise ValueError("Credencial Telegram sem bot_token.")
    resposta = httpx.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": str(config.get("chat_id") or ""), "text": str(config.get("texto") or "")},
        timeout=20,
    )
    resposta.raise_for_status()
    dados = resposta.json()
    if not dados.get("ok"):
        raise ValueError("Telegram recusou a mensagem.")
    return {"enviado": True, "message_id": dados.get("result", {}).get("message_id")}


def _discord(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    webhook = str(config.get("webhook_url") or cred.get("webhook_url") or "").strip()
    if not webhook:
        raise ValueError("Informe o webhook do Discord.")
    validar_url(webhook)
    resposta = httpx.post(
        webhook,
        json={"content": str(config.get("conteudo") or "")},
        timeout=20,
    )
    resposta.raise_for_status()
    return {"enviado": True, "status": resposta.status_code}


def _notion(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    token = str(cred.get("token") or cred.get("api_key") or "")
    if not token:
        raise ValueError("Credencial Notion sem token.")
    propriedades = json_ou_texto(config.get("propriedades"), {})
    resposta = httpx.post(
        "https://api.notion.com/v1/pages",
        headers={
            "Authorization": f"Bearer {token}",
            "Notion-Version": "2022-06-28",
            "Content-Type": "application/json",
        },
        json={
            "parent": {"database_id": str(config.get("database_id") or "")},
            "properties": propriedades,
        },
        timeout=30,
    )
    resposta.raise_for_status()
    dados = resposta.json()
    return {"id": dados.get("id"), "url": dados.get("url")}


def _airtable(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    token = str(cred.get("token") or cred.get("api_key") or "")
    base_id = str(config.get("base_id") or "")
    tabela = str(config.get("tabela") or "")
    if not token or not base_id or not tabela:
        raise ValueError("Informe credencial, base_id e tabela do Airtable.")
    resposta = httpx.post(
        f"https://api.airtable.com/v0/{base_id}/{quote(tabela, safe='')}",
        headers={"Authorization": f"Bearer {token}"},
        json={"fields": json_ou_texto(config.get("campos"), {})},
        timeout=30,
    )
    resposta.raise_for_status()
    dados = resposta.json()
    return {"id": dados.get("id"), "createdTime": dados.get("createdTime")}


def _github(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    token = str(cred.get("token") or cred.get("api_key") or "")
    repo = str(config.get("repo") or "")
    if not token or not repo:
        raise ValueError("Informe credencial e repositório do GitHub.")
    resposta = httpx.post(
        f"https://api.github.com/repos/{repo}/issues",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        json={
            "title": str(config.get("titulo") or ""),
            "body": str(config.get("corpo") or ""),
            "labels": json_ou_texto(config.get("labels"), []),
        },
        timeout=30,
    )
    resposta.raise_for_status()
    dados = resposta.json()
    return {"numero": dados.get("number"), "url": dados.get("html_url")}


def _stripe(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    chave = str(cred.get("secret_key") or cred.get("token") or "")
    if not chave:
        raise ValueError("Credencial Stripe sem secret_key.")
    dados = {
        "amount": int(config.get("valor") or 0),
        "currency": str(config.get("moeda") or "brl"),
        "automatic_payment_methods[enabled]": "true",
    }
    if config.get("descricao"):
        dados["description"] = str(config["descricao"])
    if config.get("email"):
        dados["receipt_email"] = str(config["email"])
    resposta = httpx.post(
        "https://api.stripe.com/v1/payment_intents",
        auth=(chave, ""),
        data=dados,
        timeout=30,
    )
    resposta.raise_for_status()
    retorno = resposta.json()
    return {
        "id": retorno.get("id"),
        "status": retorno.get("status"),
        "valor": retorno.get("amount"),
    }


def _openai(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    chave = str(cred.get("api_key") or cred.get("token") or "")
    if not chave:
        raise ValueError("Credencial OpenAI sem api_key.")
    mensagens = []
    if config.get("system"):
        mensagens.append({"role": "system", "content": str(config["system"])})
    mensagens.append({"role": "user", "content": str(config.get("prompt") or "")})
    resposta = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {chave}"},
        json={"model": str(config.get("modelo") or "gpt-4o-mini"), "messages": mensagens},
        timeout=60,
    )
    resposta.raise_for_status()
    dados = resposta.json()
    return {
        "texto": dados["choices"][0]["message"]["content"],
        "modelo": dados.get("model"),
        "tokens": dados.get("usage", {}).get("total_tokens"),
    }


def numero_whatsapp(valor: Any, normalizar_br: bool = True) -> str:
    """Só dígitos, no formato internacional (55 + DDD + número quando brasileiro)."""
    digitos = re.sub(r"\D", "", str(valor or ""))
    if normalizar_br and len(digitos) in (10, 11) and not digitos.startswith("55"):
        digitos = f"55{digitos}"
    if not 10 <= len(digitos) <= 15:
        raise ValueError(f"Telefone inválido para WhatsApp: '{valor}'.")
    return digitos


def _parametros_template(valor: Any) -> list[str]:
    if isinstance(valor, list):
        itens = valor
    else:
        texto = str(valor or "").strip()
        dados = json_ou_texto(texto, None) if texto.startswith("[") else None
        itens = dados if isinstance(dados, list) else texto.splitlines()
    # A Meta recusa variável vazia; um traço mantém a mensagem legível.
    return [str(item).strip() or "-" for item in itens if item is not None]


def _whatsapp(config: dict[str, Any], contexto: dict[str, Any] | None = None) -> dict[str, Any]:
    from . import marketing as mkt

    if _booleano(config.get("marketing")) and mkt.suprimido("whatsapp", config.get("para")):
        return {"enviado": False, "suprimido": True, "para": str(config.get("para") or "")}
    cred = _credencial(config.get("credencial"))
    token = str(cred.get("token") or cred.get("access_token") or "")
    phone_id = str(config.get("phone_number_id") or cred.get("phone_number_id") or "")
    if not token or not phone_id:
        raise ValueError("Informe token e phone_number_id do WhatsApp.")
    versao = str(cred.get("versao_api") or WHATSAPP_VERSAO_PADRAO).strip()
    if not re.fullmatch(r"v\d+\.\d+", versao):
        raise ValueError("versao_api do WhatsApp deve ser como v23.0.")
    normalizar = config.get("normalizar_br")
    para = numero_whatsapp(
        config.get("para"), True if normalizar in (None, "") else _booleano(normalizar)
    )
    acao = str(config.get("acao") or "texto").lower()
    corpo: dict[str, Any] = {"messaging_product": "whatsapp", "to": para}
    if acao == "template":
        nome = str(config.get("template") or "").strip()
        if not nome:
            raise ValueError("Informe o nome do template aprovado no WhatsApp Manager.")
        template: dict[str, Any] = {
            "name": nome,
            "language": {"code": str(config.get("idioma") or "pt_BR").strip()},
        }
        parametros = _parametros_template(config.get("parametros"))
        if parametros:
            template["components"] = [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": item} for item in parametros],
                }
            ]
        corpo.update(type="template", template=template)
    elif acao == "texto":
        texto = str(config.get("texto") or "").strip()
        if not texto:
            raise ValueError("Informe o texto da mensagem.")
        corpo.update(type="text", text={"body": texto})
    else:
        raise ValueError(f"Tipo de mensagem desconhecido: {acao}")
    envio_id = mkt.criar_envio("whatsapp", para, str(config.get("template") or acao), contexto)
    try:
        resposta = httpx.post(
            f"https://graph.facebook.com/{versao}/{phone_id}/messages",
            headers={"Authorization": f"Bearer {token}"},
            json=corpo,
            timeout=30,
        )
    except httpx.HTTPError as exc:
        mkt.atualizar_envio(envio_id, "erro", erro=str(exc))
        raise
    try:
        dados = resposta.json()
    except ValueError:
        dados = {}
    if resposta.status_code >= 400:
        erro = (dados or {}).get("error") or {}
        codigo = erro.get("code")
        detalhe = (erro.get("error_data") or {}).get("details") or erro.get("message")
        dica = ""
        if codigo == 131047:
            dica = " Passaram 24h da última mensagem do cliente: use um template aprovado."
        elif codigo == 132001:
            dica = " Confira o nome e o idioma do template no WhatsApp Manager."
        mkt.atualizar_envio(envio_id, "erro", erro=f"{codigo} {detalhe}")
        raise ValueError(
            f"WhatsApp recusou ({codigo or resposta.status_code}): "
            f"{detalhe or resposta.text[:300]}.{dica}"
        )
    mensagens = dados.get("messages", [])
    provedor_id = mensagens[0].get("id") if mensagens else None
    mkt.atualizar_envio(envio_id, "enviado", provedor_id=provedor_id)
    return {
        "envio_id": envio_id,
        "enviado": True,
        "id": mensagens[0].get("id") if mensagens else None,
        "status": mensagens[0].get("message_status") if mensagens else None,
        "para": para,
        "tipo": acao,
    }


def _condicao(config: dict[str, Any]) -> dict[str, Any]:
    campo = config.get("campo")
    valor = config.get("valor")
    operador = str(config.get("operador") or "==").lower()
    if operador == "vazio":
        resultado = campo in (None, "", [], {})
    elif operador == "nao_vazio":
        resultado = campo not in (None, "", [], {})
    elif operador == "contem":
        resultado = str(valor).lower() in str(campo).lower()
    else:
        try:
            esquerda = float(campo)  # type: ignore[arg-type]
            direita = float(valor)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            esquerda, direita = str(campo), str(valor)
        resultado = {
            "==": esquerda == direita,
            "!=": esquerda != direita,
            ">": esquerda > direita,
            "<": esquerda < direita,
            ">=": esquerda >= direita,
            "<=": esquerda <= direita,
        }.get(operador, False)
    return {"resultado": bool(resultado), "campo": campo, "valor": valor, "operador": operador}


def _json(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "extrair").lower()
    texto = config.get("texto")
    if acao == "parse":
        return {"resultado": json_ou_texto(texto, texto)}
    if acao == "stringify":
        return {"resultado": json.dumps(texto, ensure_ascii=False)}
    caminho = str(config.get("caminho") or "")
    atual = json_ou_texto(texto, texto)
    for parte in caminho.split("."):
        if not parte:
            continue
        if isinstance(atual, dict):
            atual = atual.get(parte)
        elif isinstance(atual, list) and parte.isdigit():
            atual = atual[int(parte)] if int(parte) < len(atual) else None
        else:
            atual = None
    return {"resultado": atual}


GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_LOGIN = "https://login.microsoftonline.com"


def _graph_credencial(config: dict[str, Any]) -> dict[str, Any]:
    cred = _credencial(config.get("credencial"))
    if not cred:
        raise ValueError("Selecione uma credencial Microsoft 365.")
    return cred


def _graph_token(cred: dict[str, Any]) -> str:
    token = str(cred.get("access_token") or cred.get("token") or "")
    if token:
        return token
    tenant = str(cred.get("tenant_id") or cred.get("tenant") or "")
    client_id = str(cred.get("client_id") or "")
    client_secret = str(cred.get("client_secret") or cred.get("secret") or "")
    if not tenant or not client_id or not client_secret:
        raise ValueError(
            "Credencial Microsoft 365 precisa de tenant_id, client_id e client_secret."
        )
    resposta = httpx.post(
        f"{GRAPH_LOGIN}/{tenant}/oauth2/v2.0/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": "https://graph.microsoft.com/.default",
            "grant_type": "client_credentials",
        },
        timeout=30,
    )
    if resposta.status_code >= 400:
        raise ValueError(f"Falha ao autenticar no Microsoft Graph: {resposta.text[:800]}")
    dados = resposta.json()
    token = str(dados.get("access_token") or "")
    if not token:
        raise ValueError("Microsoft Graph não devolveu access_token.")
    return token


def _graph_usuario(config: dict[str, Any], cred: dict[str, Any]) -> str:
    usuario = str(config.get("usuario") or cred.get("usuario") or "").strip()
    if usuario:
        return f"/users/{quote(usuario, safe='@.')}"
    return "/me"


def _graph_pedido(
    metodo: str,
    caminho: str,
    token: str,
    **kwargs: Any,
) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"}

    headers.update(kwargs.pop("headers", {}))
    url = caminho if caminho.startswith("http") else f"{GRAPH}{caminho}"
    resposta = httpx.request(
        metodo,
        url,
        headers=headers,
        timeout=kwargs.pop("timeout", 30),
        **kwargs,
    )
    if resposta.status_code >= 400:
        raise ValueError(f"Microsoft Graph {resposta.status_code}: {resposta.text[:800]}")
    return resposta


def _destinatarios(valor: Any) -> list[dict[str, Any]]:
    return [{"emailAddress": {"address": endereco}} for endereco in _enderecos(valor)]


def _graph_email(config: dict[str, Any]) -> dict[str, Any]:
    cred = _graph_credencial(config)
    token = _graph_token(cred)
    base = _graph_usuario(config, cred)
    para = _enderecos(config.get("para"))
    if not para:
        raise ValueError("Informe ao menos um destinatário.")
    corpo = str(config.get("corpo") or "")
    mensagem: dict[str, Any] = {
        "subject": str(config.get("assunto") or ""),
        "body": {
            "contentType": "HTML" if _booleano(config.get("html")) else "Text",
            "content": corpo,
        },
        "toRecipients": _destinatarios(para),
    }
    if _enderecos(config.get("cc")):
        mensagem["ccRecipients"] = _destinatarios(config.get("cc"))
    if _enderecos(config.get("bcc")):
        mensagem["bccRecipients"] = _destinatarios(config.get("bcc"))
    anexos = []
    for item in _como_lista(config.get("anexos")):
        nome, mime, dados = _anexo_bytes(item)
        anexos.append(
            {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "name": nome,
                "contentType": mime,
                "contentBytes": base64.b64encode(dados).decode("ascii"),
            }
        )
    if anexos:
        mensagem["attachments"] = anexos
    resposta = _graph_pedido(
        "POST",
        f"{base}/sendMail",
        token,
        json={"message": mensagem, "saveToSentItems": True},
    )
    return {
        "enviado": True,
        "para": para,
        "anexos": [anexo["name"] for anexo in anexos],
        "status": resposta.status_code,
    }


def _graph_teams(config: dict[str, Any]) -> dict[str, Any]:
    cred = _graph_credencial(config)
    token = _graph_token(cred)
    team_id = str(config.get("team_id") or "").strip()
    channel_id = str(config.get("channel_id") or "").strip()
    if not team_id or not channel_id:
        raise ValueError("Informe team_id e channel_id.")
    resposta = _graph_pedido(
        "POST",
        f"/teams/{quote(team_id, safe='')}/channels/{quote(channel_id, safe='')}/messages",
        token,
        json={
            "body": {
                "contentType": "html" if _booleano(config.get("html")) else "text",
                "content": str(config.get("texto") or ""),
            }
        },
    )
    dados = resposta.json()
    return {"id": dados.get("id"), "webUrl": dados.get("webUrl")}


def _data_hora_graph(valor: Any, timezone: str) -> dict[str, str]:
    texto = str(valor or "").strip()
    if not texto:
        raise ValueError("Informe data e hora no formato ISO.")
    return {"dateTime": texto, "timeZone": timezone}


def _graph_calendar(config: dict[str, Any]) -> dict[str, Any]:
    cred = _graph_credencial(config)
    token = _graph_token(cred)
    base = _graph_usuario(config, cred)
    timezone = str(config.get("timezone") or "America/Sao_Paulo")
    evento: dict[str, Any] = {
        "subject": str(config.get("assunto") or ""),
        "start": _data_hora_graph(config.get("inicio"), timezone),
        "end": _data_hora_graph(config.get("fim"), timezone),
    }
    if config.get("corpo"):
        evento["body"] = {
            "contentType": "HTML" if _booleano(config.get("html")) else "Text",
            "content": str(config.get("corpo")),
        }
    if config.get("local"):
        evento["location"] = {"displayName": str(config.get("local"))}
    participantes = _enderecos(config.get("participantes"))
    if participantes:
        evento["attendees"] = [
            {"emailAddress": {"address": endereco}, "type": "required"}
            for endereco in participantes
        ]
    resposta = _graph_pedido("POST", f"{base}/events", token, json=evento)
    dados = resposta.json()
    return {"id": dados.get("id"), "webLink": dados.get("webLink")}


def _graph_workbook(config: dict[str, Any], cred: dict[str, Any]) -> str:
    base = _graph_usuario(config, cred)
    item_id = str(config.get("item_id") or "").strip()
    caminho = str(config.get("caminho") or "").strip()
    if item_id:
        return f"{base}/drive/items/{quote(item_id, safe='')}/workbook"
    if caminho:
        return f"{base}/drive/root:/{quote(caminho, safe='/')}:/workbook"
    raise ValueError("Informe item_id ou o caminho do arquivo Excel no OneDrive.")


def _graph_worksheet(config: dict[str, Any], token: str, workbook: str) -> str:
    aba = str(config.get("aba") or "").strip()
    if aba:
        return f"{workbook}/worksheets/{quote(aba, safe='')}"
    resposta = _graph_pedido(
        "GET",
        f"{workbook}/worksheets",
        token,
        params={"$select": "id,name"},
    )
    abas = resposta.json().get("value") or []
    if not abas:
        raise ValueError("A pasta do Excel não tem abas.")
    nome = str(abas[0].get("name") or abas[0].get("id") or "")
    return f"{workbook}/worksheets/{quote(nome, safe='')}"


def _graph_valores(valor: Any) -> list[list[Any]]:
    dados = json_ou_texto(valor, [])
    if not isinstance(dados, list):
        raise ValueError("Os valores precisam ser uma lista.")
    if dados and isinstance(dados[0], dict):
        cabecalho = list(dados[0].keys())
        return [cabecalho] + [
            [item.get(coluna) for coluna in cabecalho] for item in dados
        ]
    return [linha if isinstance(linha, list) else [linha] for linha in dados]


def _proxima_linha(address: Any) -> int:
    final = str(address or "").split("!")[-1].split(":")[-1]
    numeros = re.findall(r"\d+", final)
    return int(numeros[-1]) + 1 if numeros else 1


def _graph_excel(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "ler").lower()
    cred = _graph_credencial(config)
    token = _graph_token(cred)
    workbook = _graph_workbook(config, cred)
    worksheet = _graph_worksheet(config, token, workbook)
    if acao == "ler":
        range_ = str(config.get("range") or "").strip()
        if not range_:
            raise ValueError("Informe o range para ler o Excel.")
        resposta = _graph_pedido(
            "GET",
            f"{worksheet}/range(address='{quote(range_, safe='')}')",
            token,
        )
        dados = resposta.json()
        return {"address": dados.get("address"), "valores": dados.get("values", [])}
    valores = _graph_valores(config.get("valores"))
    if not valores:
        raise ValueError("Informe os valores para escrever no Excel.")
    if acao == "escrever":
        range_ = str(config.get("range") or "").strip()
        if not range_:
            raise ValueError("Informe o range para escrever no Excel.")
        resposta = _graph_pedido(
            "PATCH",
            f"{worksheet}/range(address='{quote(range_, safe='')}')",
            token,
            json={"values": valores},
        )
        dados = resposta.json()
        return {"address": dados.get("address"), "linhas": len(valores)}
    if acao == "adicionar":
        usado = _graph_pedido(
            "GET",
            f"{worksheet}/usedRange",
            token,
            params={"$select": "address,values"},
        )
        dados = usado.json()
        linha = _proxima_linha(dados.get("address"))
        range_ = f"A{linha}"
        resposta = _graph_pedido(
            "PATCH",
            f"{worksheet}/range(address='{quote(range_, safe='')}')",
            token,
            json={"values": valores},
        )
        return {"address": resposta.json().get("address"), "linhas": len(valores)}
    raise ValueError(f"Ação de Excel Online desconhecida: {acao}")


def _conteudo_bytes(config: dict[str, Any]) -> bytes:
    if config.get("base64"):
        return base64.b64decode(str(config.get("base64")))
    if config.get("arquivo"):
        caminho = _caminho_seguro(str(config.get("arquivo")))
        if not caminho.exists() or not caminho.is_file():
            raise ValueError(f"Arquivo não encontrado: {config.get('arquivo')}")
        return caminho.read_bytes()
    return str(config.get("conteudo") or "").encode("utf-8")


def _graph_onedrive(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "listar").lower()
    cred = _graph_credencial(config)
    token = _graph_token(cred)
    base = _graph_usuario(config, cred)
    caminho = str(config.get("caminho") or "").strip().strip("/")
    if acao == "listar":
        alvo = (
            f"{base}/drive/root:/{quote(caminho, safe='/')}:/children"
            if caminho
            else f"{base}/drive/root/children"
        )
        resposta = _graph_pedido("GET", alvo, token)
        itens = []
        for item in resposta.json().get("value", []):
            itens.append(
                {
                    "id": item.get("id"),
                    "nome": item.get("name"),
                    "tamanho": item.get("size"),
                    "pasta": "folder" in item,
                    "webUrl": item.get("webUrl"),
                }
            )
        return {"caminho": caminho or "/", "itens": itens}
    if not caminho:
        raise ValueError("Informe o caminho do arquivo no OneDrive.")
    if acao == "enviar":
        dados = _conteudo_bytes(config)
        resposta = _graph_pedido(
            "PUT",
            f"{base}/drive/root:/{quote(caminho, safe='/')}:/content",
            token,
            content=dados,
            headers={"Content-Type": "application/octet-stream"},
        )
        item = resposta.json()
        return {
            "id": item.get("id"),
            "nome": item.get("name"),
            "webUrl": item.get("webUrl"),
            "tamanho": len(dados),
        }
    if acao == "baixar":
        resposta = _graph_pedido(
            "GET",
            f"{base}/drive/root:/{quote(caminho, safe='/')}:/content",
            token,
        )
        destino = _caminho_seguro(f"downloads/{_nome_seguro(Path(caminho).name)}")
        destino.write_bytes(resposta.content)
        return {
            "arquivo": str(destino.relative_to(PASTA_SAIDAS.resolve())),
            "tamanho": len(resposta.content),
        }
    raise ValueError(f"Ação do OneDrive desconhecida: {acao}")


def _microsoft(config: dict[str, Any], tipo: str) -> dict[str, Any]:
    if tipo == "microsoft_graph_email":
        return _graph_email(config)
    if tipo == "microsoft_graph_teams":
        return _graph_teams(config)
    if tipo == "microsoft_graph_calendar":
        return _graph_calendar(config)
    if tipo == "microsoft_graph_excel":
        return _graph_excel(config)
    if tipo == "microsoft_graph_onedrive":
        return _graph_onedrive(config)
    raise ValueError(f"Conector Microsoft desconhecido: {tipo}")


def _texto(valor: Any) -> str:
    if valor is None:
        return ""
    if isinstance(valor, (dict, list)):
        return json.dumps(valor, ensure_ascii=False)
    return str(valor)


def _sem_acentos(texto: str) -> str:
    return "".join(
        caractere
        for caractere in unicodedata.normalize("NFKD", texto)
        if not unicodedata.combining(caractere)
    )


def _slug(texto: str) -> str:
    limpo = _sem_acentos(texto).lower()
    limpo = re.sub(r"[^a-z0-9]+", "-", limpo)
    return limpo.strip("-")


def _lista(valor: Any) -> list[Any]:
    dados = json_ou_texto(valor, valor)
    if isinstance(dados, list):
        return dados
    if isinstance(dados, str):
        if not dados.strip():
            return []
        return [parte.strip() for parte in dados.split(",") if parte.strip()]
    return [dados]


def _valor_caminho(item: Any, caminho: str) -> Any:
    return obter_caminho(item, caminho) if caminho else item


def _data(valor: Any) -> datetime:
    if isinstance(valor, datetime):
        return valor
    texto = _texto(valor).strip()
    if not texto:
        raise ValueError("Informe uma data.")
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        pass
    for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto, formato)
        except ValueError:
            continue
    raise ValueError(f"Data inválida: {texto}")


def _formatar_numero(valor: Any, casas: Any = 2) -> str:
    casas = max(0, min(int(casas or 0), 6))
    texto = f"{float(valor):,.{casas}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _transformar(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "").lower()
    entrada = config.get("entrada")
    if acao == "texto_limpar":
        resultado = " ".join(_texto(entrada).split())
    elif acao == "texto_acentos":
        resultado = _sem_acentos(_texto(entrada))
    elif acao == "texto_maiusculo":
        resultado = _texto(entrada).upper()
    elif acao == "texto_minusculo":
        resultado = _texto(entrada).lower()
    elif acao == "texto_titulo":
        resultado = _texto(entrada).title()
    elif acao == "texto_slug":
        resultado = _slug(_texto(entrada))
    elif acao == "texto_substituir":
        resultado = _texto(entrada).replace(
            _texto(config.get("valor")),
            _texto(config.get("valor2")),
        )
    elif acao == "texto_regex":
        padrao = _texto(config.get("valor"))
        if not padrao:
            raise ValueError("Informe a expressão regular em 'Valor / parâmetro'.")
        flags = re.IGNORECASE if _booleano(config.get("ignorar_caso", True)) else 0
        achados = re.findall(padrao, _texto(entrada), flags)
        return {
            "acao": acao,
            "resultado": achados[0] if achados else None,
            "achados": achados,
        }
    elif acao == "texto_dividir":
        separador = _texto(config.get("separador")) or ","
        resultado = [parte.strip() for parte in _texto(entrada).split(separador)]
    elif acao == "texto_juntar":
        separador = _texto(config.get("separador")) or ","
        resultado = separador.join(_texto(item) for item in _lista(entrada))
    elif acao == "texto_truncar":
        limite = max(0, int(config.get("quantidade") or 0))
        resultado = _texto(entrada)[:limite]
    elif acao.startswith("lista_"):
        itens = _lista(entrada)
        caminho = str(config.get("caminho") or "")
        if acao == "lista_filtrar":
            operador = str(config.get("operador") or "==")
            alvo = config.get("valor")
            resultado = [
                item
                for item in itens
                if _condicao(
                    {"campo": _valor_caminho(item, caminho), "operador": operador, "valor": alvo}
                )["resultado"]
            ]
        elif acao == "lista_mapear":
            resultado = [_valor_caminho(item, caminho) for item in itens]
        elif acao == "lista_ordenar":
            reverso = str(config.get("valor") or "asc").lower() in {"desc", "decrescente"}
            resultado = sorted(
                itens,
                key=lambda item: _valor_caminho(item, caminho),
                reverse=reverso,
            )
        elif acao == "lista_agrupar":
            resultado = {}
            for item in itens:
                chave = _texto(_valor_caminho(item, caminho))
                resultado[chave] = resultado.get(chave, 0) + 1
        elif acao == "lista_somar":
            resultado = sum(
                float(_valor_caminho(item, caminho) or 0) for item in itens
            )
        elif acao == "lista_contar":
            resultado = len(itens)
        elif acao == "lista_distintos":
            vistos = set()
            resultado = []
            for item in itens:
                valor = _valor_caminho(item, caminho)
                chave = json.dumps(valor, ensure_ascii=False, sort_keys=True, default=str)
                if chave not in vistos:
                    vistos.add(chave)
                    resultado.append(valor)
        elif acao == "lista_primeiro":
            resultado = itens[0] if itens else None
        elif acao == "lista_ultimo":
            resultado = itens[-1] if itens else None
        else:
            raise ValueError(f"Ação de lista desconhecida: {acao}")
    elif acao == "data_agora":
        agora = datetime.now(UTC)
        formato = _texto(config.get("formato"))
        resultado = agora.strftime(formato) if formato else agora.isoformat(timespec="seconds")
    elif acao == "data_formatar":
        formato = _texto(config.get("formato")) or "%d/%m/%Y"
        resultado = _data(entrada).strftime(formato)
    elif acao == "data_adicionar":
        unidade = str(config.get("unidade") or "dias")
        chave = {
            "dias": "days",
            "horas": "hours",
            "minutos": "minutes",
            "segundos": "seconds",
        }.get(unidade, "days")
        quantidade = float(config.get("quantidade") or 0)
        nova = _data(entrada) + timedelta(**{chave: quantidade})
        formato = _texto(config.get("formato"))
        resultado = nova.strftime(formato) if formato else nova.isoformat(timespec="seconds")
    elif acao == "data_diferenca":
        dias = (_data(config.get("valor")) - _data(entrada)).total_seconds() / 86400
        resultado = int(dias) if dias.is_integer() else round(dias, 2)
    elif acao == "numero_arredondar":
        resultado = round(float(entrada), int(config.get("quantidade") or 0))
    elif acao == "numero_formatar":
        resultado = _formatar_numero(entrada, config.get("quantidade") or 2)
    elif acao == "json_parse":
        resultado = (
            entrada
            if isinstance(entrada, (dict, list))
            else json.loads(_texto(entrada))
        )
    elif acao == "json_stringify":
        resultado = json.dumps(entrada, ensure_ascii=False)
    elif acao == "json_extrair":
        resultado = obter_caminho(
            json_ou_texto(entrada, entrada),
            str(config.get("caminho") or ""),
        )
    elif acao == "base64_codificar":
        resultado = base64.b64encode(_texto(entrada).encode("utf-8")).decode("ascii")
    elif acao == "base64_decodificar":
        resultado = base64.b64decode(_texto(entrada)).decode("utf-8", errors="replace")
    elif acao == "hash_sha256":
        resultado = hashlib.sha256(_texto(entrada).encode("utf-8")).hexdigest()
    elif acao == "uuid":
        resultado = str(uuid.uuid4())
    elif acao == "converter_texto":
        resultado = _texto(entrada)
    elif acao == "converter_numero":
        numero = float(_texto(entrada).replace(",", "."))
        resultado = int(numero) if numero.is_integer() else numero
    elif acao == "converter_booleano":
        resultado = _booleano(entrada)
    else:
        raise ValueError(f"Ação de transformação desconhecida: {acao}")
    return {"acao": acao, "resultado": resultado}


def _variavel(config: dict[str, Any], contexto: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "definir").lower()
    variaveis = contexto.setdefault("vars", {})
    nome = str(config.get("nome") or "").strip()
    if acao == "listar":
        return {"variaveis": dict(variaveis)}
    if not nome:
        raise ValueError("Informe o nome da variável.")
    if acao == "definir":
        valor = config.get("valor")
        variaveis[nome] = valor
        return {"nome": nome, "valor": valor}
    if acao == "obter":
        return {"nome": nome, "valor": variaveis.get(nome)}
    if acao == "remover":
        return {"nome": nome, "removido": variaveis.pop(nome, None) is not None}
    raise ValueError(f"Ação de variável desconhecida: {acao}")


REST_PERFIS: dict[str, dict[str, Any]] = {
    "gitlab": {
        "base": "https://gitlab.com/api/v4",
        "caminhos": {
            "listar_projetos": "projects",
            "criar_issue": "projects/{projeto}/issues",
            "listar_issues": "projects/{projeto}/issues",
            "criar_merge_request": "projects/{projeto}/merge_requests",
            "listar_merge_requests": "projects/{projeto}/merge_requests",
            "criar_tag": "projects/{projeto}/repository/tags",
        },
        "metodos": {"criar_issue": "POST", "criar_merge_request": "POST", "criar_tag": "POST"},
        "obrigatorios": ["projeto"],
        "exigir_token": True,
    },
    "bitbucket": {
        "base": "https://api.bitbucket.org/2.0",
        "caminhos": {
            "listar_repositorios": "repositories/{workspace}",
            "criar_pull_request": "repositories/{workspace}/{repositorio}/pullrequests",
            "listar_pull_requests": "repositories/{workspace}/{repositorio}/pullrequests",
        },
        "metodos": {"criar_pull_request": "POST"},
        "obrigatorios": ["workspace"],
        "auth": "basic",
    },
    "github_issues": {
        "base": "https://api.github.com",
        "caminhos": {
            "listar": "repos/{repositorio}/issues",
            "criar": "repos/{repositorio}/issues",
            "comentar": "repos/{repositorio}/issues/{numero}/comments",
            "fechar": "repos/{repositorio}/issues/{numero}",
        },
        "metodos": {"criar": "POST", "comentar": "POST", "fechar": "PATCH"},
        "obrigatorios": ["repositorio"],
        "exigir_token": True,
    },
    "github_actions": {
        "base": "https://api.github.com",
        "caminhos": {
            "listar_runs": "repos/{repositorio}/actions/runs",
            "disparar": "repos/{repositorio}/actions/workflows/{workflow}/dispatches",
            "obter_run": "repos/{repositorio}/actions/runs/{run_id}",
            "cancelar_run": "repos/{repositorio}/actions/runs/{run_id}/cancel",
        },
        "metodos": {"disparar": "POST", "cancelar_run": "POST"},
        "obrigatorios": ["repositorio"],
        "exigir_token": True,
    },
    "git_release": {
        "base": "https://api.github.com",
        "caminhos": {
            "listar": "repos/{repositorio}/releases",
            "criar": "repos/{repositorio}/releases",
            "obter_por_tag": "repos/{repositorio}/releases/tags/{tag}",
            "excluir": "repos/{repositorio}/releases/{id}",
        },
        "metodos": {"criar": "POST", "excluir": "DELETE"},
        "obrigatorios": ["repositorio"],
        "exigir_token": True,
    },
    "jira": {
        "base": "",
        "caminhos": {
            "criar_issue": "issue",
            "buscar": "search/jql",
            "obter": "issue/{chave}",
            "transicionar": "issue/{chave}/transitions",
            "comentar": "issue/{chave}/comment",
        },
        "metodos": {
            "criar_issue": "POST",
            "buscar": "POST",
            "transicionar": "POST",
            "comentar": "POST",
        },
        "obrigatorios": ["base_url"],
        "auth": "basic",
    },
    "google_drive": {
        "base": "https://www.googleapis.com/drive/v3",
        "caminhos": {
            "listar": "files",
            "buscar": "files",
            "criar_pasta": "files",
            "obter": "files/{id}",
            "excluir": "files/{id}",
        },
        "metodos": {"criar_pasta": "POST", "excluir": "DELETE"},
        "escopo": "https://www.googleapis.com/auth/drive",
        "exigir_token": True,
    },
    "google_docs": {
        "base": "https://docs.googleapis.com/v1",
        "caminhos": {
            "criar": "documents",
            "ler": "documents/{documento_id}",
            "substituir": "documents/{documento_id}:batchUpdate",
        },
        "metodos": {"criar": "POST", "substituir": "POST"},
        "escopo": "https://www.googleapis.com/auth/documents",
        "exigir_token": True,
    },
    "google_gmail": {
        "base": "https://gmail.googleapis.com/gmail/v1/users/me",
        "caminhos": {
            "listar": "messages",
            "ler": "messages/{mensagem_id}",
            "enviar": "messages/send",
            "listar_labels": "labels",
            "criar_rascunho": "drafts",
        },
        "metodos": {"enviar": "POST", "criar_rascunho": "POST"},
        "escopo": "https://www.googleapis.com/auth/gmail.modify",
        "exigir_token": True,
    },
    "google_calendar": {
        "base": "https://www.googleapis.com/calendar/v3",
        "caminhos": {
            "listar": "calendars/{calendario}/events",
            "criar": "calendars/{calendario}/events",
            "obter": "calendars/{calendario}/events/{evento_id}",
            "excluir": "calendars/{calendario}/events/{evento_id}",
        },
        "metodos": {"criar": "POST", "excluir": "DELETE"},
        "escopo": "https://www.googleapis.com/auth/calendar",
        "exigir_token": True,
    },
    "google_tasks": {
        "base": "https://tasks.googleapis.com/tasks/v1",
        "caminhos": {
            "listar_listas": "users/@me/lists",
            "listar_tarefas": "lists/{lista}/tasks",
            "criar": "lists/{lista}/tasks",
            "concluir": "lists/{lista}/tasks/{tarefa_id}",
            "excluir": "lists/{lista}/tasks/{tarefa_id}",
        },
        "metodos": {"criar": "POST", "concluir": "PATCH", "excluir": "DELETE"},
        "escopo": "https://www.googleapis.com/auth/tasks",
        "exigir_token": True,
    },
    "google_contacts": {
        "base": "https://people.googleapis.com/v1",
        "caminhos": {
            "listar": "people/me/connections",
            "obter": "people/{pessoa}",
            "criar": "people:createContact",
        },
        "metodos": {"criar": "POST"},
        "escopo": "https://www.googleapis.com/auth/contacts",
        "exigir_token": True,
    },
    "google_forms": {
        "base": "https://forms.googleapis.com/v1/forms",
        "caminhos": {
            "criar": "",
            "obter": "{formulario_id}",
            "listar_respostas": "{formulario_id}/responses",
        },
        "metodos": {"criar": "POST"},
        "escopo": "https://www.googleapis.com/auth/forms.body.readonly",
        "exigir_token": True,
    },
    "google_bigquery": {
        "base": "https://bigquery.googleapis.com/bigquery/v2/projects/{projeto}",
        "caminhos": {
            "consultar": "queries",
            "listar_datasets": "datasets",
            "obter_job": "jobs/{job_id}",
        },
        "metodos": {"consultar": "POST"},
        "obrigatorios": ["projeto"],
        "escopo": "https://www.googleapis.com/auth/bigquery",
        "exigir_token": True,
    },
    "microsoft_graph_users": {
        "base": GRAPH,
        "caminhos": {
            "listar": "users",
            "obter": "users/{usuario_id}",
            "criar": "users",
        },
        "metodos": {"criar": "POST"},
        "auth": "graph",
    },
    "microsoft_graph_groups": {
        "base": GRAPH,
        "caminhos": {
            "listar": "groups",
            "obter": "groups/{grupo_id}",
            "criar": "groups",
            "listar_membros": "groups/{grupo_id}/members",
            "adicionar_membro": "groups/{grupo_id}/members/$ref",
        },
        "metodos": {"criar": "POST", "adicionar_membro": "POST"},
        "auth": "graph",
    },
    "microsoft_graph_sharepoint": {
        "base": GRAPH,
        "caminhos": {
            "buscar_sites": "sites",
            "listar_unidades": "drives",
            "listar_arquivos": "drives/{drive_id}/items/{item_id}/children",
            "obter_arquivo": "drives/{drive_id}/items/{item_id}",
        },
        "auth": "graph",
    },
    "microsoft_graph_planner": {
        "base": GRAPH,
        "caminhos": {
            "listar_tarefas_usuario": "users/{usuario_id}/planner/tasks",
            "listar_tarefas_plano": "plans/{plano_id}/tasks",
            "criar": "tasks",
            "obter": "tasks/{tarefa_id}",
        },
        "metodos": {"criar": "POST"},
        "auth": "graph",
    },
    "microsoft_graph_todo": {
        "base": GRAPH,
        "caminhos": {
            "listar_listas": "me/todo/lists",
            "criar_lista": "me/todo/lists",
            "listar_tarefas": "me/todo/lists/{lista_id}/tasks",
            "criar_tarefa": "me/todo/lists/{lista_id}/tasks",
        },
        "metodos": {"criar_lista": "POST", "criar_tarefa": "POST"},
        "auth": "graph",
    },
    "microsoft_webhook": {
        "base": "",
        "caminhos": {"enviar": ""},
        "metodos": {"enviar": "POST"},
        "obrigatorios": ["base_url"],
    },
    "zoom": {
        "base": "https://api.zoom.us/v2",
        "caminhos": {
            "listar_usuarios": "users",
            "criar_reuniao": "users/{usuario_id}/meetings",
            "listar_reunioes": "users/{usuario_id}/meetings",
            "obter_reuniao": "meetings/{reuniao_id}",
        },
        "metodos": {"criar_reuniao": "POST"},
        "exigir_token": True,
    },
    "calendly": {
        "base": "https://api.calendly.com",
        "caminhos": {
            "listar_eventos": "scheduled_events",
            "obter_evento": "scheduled_events/{evento_id}",
            "criar_evento": "scheduled_events",
        },
        "metodos": {"criar_evento": "POST"},
        "exigir_token": True,
    },
    "pipedrive": {
        "base": "https://api.pipedrive.com/v1",
        "caminhos": {
            "listar_pessoas": "persons",
            "criar_pessoa": "persons",
            "listar_deals": "deals",
            "criar_deal": "deals",
            "obter_deal": "deals/{id}",
        },
        "metodos": {"criar_pessoa": "POST", "criar_deal": "POST"},
        "token_no_query": "api_token",
    },
    "hubspot": {
        "base": "https://api.hubapi.com",
        "caminhos": {
            "listar_contatos": "crm/v3/objects/contacts",
            "criar_contato": "crm/v3/objects/contacts",
            "listar_deals": "crm/v3/objects/deals",
            "criar_deal": "crm/v3/objects/deals",
            "obter": "crm/v3/objects/deals/{id}",
        },
        "metodos": {"criar_contato": "POST", "criar_deal": "POST"},
        "exigir_token": True,
    },
}


def _resposta_api(resposta: httpx.Response) -> dict[str, Any]:
    texto = resposta.text[:20000]
    try:
        dados = resposta.json()
    except ValueError:
        dados = None
    if resposta.status_code >= 400:
        raise ValueError(f"HTTP {resposta.status_code}: {texto[:800]}")
    return {
        "status": resposta.status_code,
        "content_type": resposta.headers.get("content-type", ""),
        "json": dados,
        "texto": texto,
    }


def _token_api(cred: dict[str, Any], escopo: str) -> str:
    for chave in ("access_token", "token", "api_key", "chave_api"):
        if cred.get(chave):
            return str(cred[chave])
    for chave in ("service_account_json", "service_account", "json"):
        if not cred.get(chave):
            continue
        from google.auth.transport.requests import Request as GoogleRequest
        from google.oauth2.service_account import Credentials as GoogleCredentials

        info = json_ou_texto(cred[chave], {})
        if not isinstance(info, dict):
            raise ValueError("Credencial de conta de serviço precisa ser um JSON.")
        credenciais = GoogleCredentials.from_service_account_info(info, scopes=[escopo])
        return str(credenciais.refresh(GoogleRequest()).token or "")
    return ""


def _interpolar_caminho(caminho: str, config: dict[str, Any]) -> str:
    try:
        return caminho.format(**config)
    except (KeyError, IndexError) as exc:
        raise ValueError(f"Configure o campo '{exc}' para esta ação.") from exc


def _corpo_api(tipo: str, acao: str, config: dict[str, Any]) -> Any:
    if config.get("corpo") not in (None, ""):
        return json_ou_texto(config["corpo"], config["corpo"])
    if tipo == "google_gmail" and acao == "enviar":
        mensagem = EmailMessage()
        mensagem["To"] = str(config.get("para") or "")
        mensagem["Subject"] = str(config.get("assunto") or "")
        mensagem.set_content(str(config.get("texto") or ""))
        return {
            "raw": base64.urlsafe_b64encode(mensagem.as_bytes()).decode("ascii").rstrip("=")
        }
    if tipo == "google_bigquery" and acao == "consultar":
        return {"query": str(config.get("sql") or ""), "useLegacySql": False}
    if tipo == "github_actions" and acao == "disparar":
        return {
            "event_type": str(config.get("evento") or "capivara"),
            "client_payload": json_ou_texto(config.get("corpo"), {}) or {},
        }
    if tipo == "jira" and acao == "criar_issue":
        return {
            "fields": {
                "project": {"key": str(config.get("projeto") or "")},
                "summary": str(config.get("resumo") or ""),
                "description": str(config.get("texto") or ""),
                "issuetype": {"name": "Task"},
            }
        }
    if tipo in {"google_calendar", "google_tasks", "zoom", "calendly"} and acao.startswith(
        "criar"
    ):
        return {
            chave: config[chave]
            for chave in ("titulo", "topico", "resumo", "nome", "email", "url", "valor")
            if config.get(chave) not in (None, "")
        }
    if tipo == "microsoft_webhook":
        return {
            "@type": "MessageCard",
            "@context": "http://schema.org/extensions",
            "title": str(config.get("titulo") or "Capivara Cloud"),
            "text": str(config.get("texto") or ""),
        }
    return None


def _api_rest(tipo: str, config: dict[str, Any]) -> dict[str, Any]:
    perfil = REST_PERFIS[tipo]
    acao = str(config.get("acao") or next(iter(perfil["caminhos"]))).lower()
    if acao not in perfil["caminhos"]:
        raise ValueError(f"Ação desconhecida para {tipo}: {acao}")
    for nome in perfil.get("obrigatorios", []):
        if not config.get(nome):
            raise ValueError(f"Configure o campo '{nome}'.")
    base = str(config.get("base_url") or perfil.get("base") or "").rstrip("/")
    if not base:
        raise ValueError(f"Configure a URL base do conector {tipo}.")
    validar_url(base)
    caminho = str(config.get("caminho") or perfil["caminhos"][acao])
    caminho = _interpolar_caminho(caminho, config).strip("/")
    url = f"{base}/{caminho}" if caminho else base
    metodo = str(config.get("metodo") or perfil.get("metodos", {}).get(acao) or "GET").upper()
    headers = {"Accept": "application/json"}
    cred = _credencial(config.get("credencial"))
    params = json_ou_texto(config.get("consulta"), {}) or {}
    if not isinstance(params, dict):
        raise ValueError("Parâmetros de consulta precisam ser um objeto JSON.")
    auth = None
    if perfil.get("auth") == "graph":
        headers["Authorization"] = f"Bearer {_graph_token(cred)}"
    else:
        token = _token_api(cred, str(perfil.get("escopo") or "https://www.googleapis.com/auth/cloud-platform"))
        if token:
            headers["Authorization"] = f"Bearer {token}"
        elif perfil.get("exigir_token"):
            raise ValueError(f"Selecione uma credencial com token para {tipo}.")
        if cred.get("usuario") and cred.get("senha"):
            auth = (str(cred["usuario"]), str(cred["senha"]))
        elif perfil.get("auth") == "basic":
            raise ValueError(f"Selecione uma credencial com usuário e senha para {tipo}.")
    if perfil.get("token_no_query") and cred.get("api_token"):
        params[perfil["token_no_query"]] = str(cred["api_token"])
    corpo = _corpo_api(tipo, acao, config)
    kwargs: dict[str, Any] = {
        "method": metodo,
        "url": url,
        "headers": headers,
        "params": params,
        "timeout": _timeout(config),
        "follow_redirects": True,
    }
    if auth:
        kwargs["auth"] = auth
    if corpo not in (None, "") and metodo not in {"GET", "HEAD"}:
        if isinstance(corpo, (dict, list)):
            kwargs["json"] = corpo
        else:
            kwargs["content"] = str(corpo)
    with httpx.Client() as cliente:
        return _resposta_api(cliente.request(**kwargs))


def _renderizar_template(config: dict[str, Any], contexto: dict[str, Any]) -> dict[str, Any]:
    modelo = config.get("modelo")
    if modelo in (None, ""):
        raise ValueError("Informe o modelo de texto.")
    return {"modelo": modelo, "resultado": resolver_template(modelo, contexto)}


def _validar_variaveis(config: dict[str, Any], contexto: dict[str, Any]) -> dict[str, Any]:
    variaveis = contexto.setdefault("vars", {})
    nomes = [str(nome).strip() for nome in _como_lista(config.get("nomes")) if str(nome).strip()]
    faltando = [nome for nome in nomes if variaveis.get(nome) in (None, "")]
    if faltando and _booleano(config.get("falhar", True)):
        raise ValueError(f"Variáveis obrigatórias não definidas: {', '.join(faltando)}.")
    return {
        "nomes": nomes,
        "faltando": faltando,
        "presentes": [nome for nome in nomes if nome not in faltando],
        "ok": not faltando,
    }


def _mesclar_dados(config: dict[str, Any]) -> dict[str, Any]:
    destino = json_ou_texto(config.get("destino"), {})
    origem = json_ou_texto(config.get("origem"), {})
    if isinstance(destino, dict) and isinstance(origem, dict):
        resultado = dict(destino)
        for chave, valor in origem.items():
            if isinstance(resultado.get(chave), dict) and isinstance(valor, dict):
                resultado[chave] = {**resultado[chave], **valor}
            else:
                resultado[chave] = valor
    elif isinstance(destino, list) and isinstance(origem, list):
        resultado = [*destino, *origem]
    else:
        resultado = origem if origem not in (None, "") else destino
    return {"resultado": resultado}


def _mapear_valores(config: dict[str, Any]) -> dict[str, Any]:
    mapeamento = json_ou_texto(config.get("mapeamento"), {}) or {}
    if not isinstance(mapeamento, dict):
        raise ValueError("Mapeamento precisa ser um objeto JSON.")
    valor = config.get("valor")
    chave = str(valor)
    return {
        "valor": valor,
        "resultado": mapeamento.get(chave, config.get("padrao")),
        "encontrado": chave in mapeamento,
    }


def _tabela_decisao(config: dict[str, Any]) -> dict[str, Any]:
    entrada = json_ou_texto(config.get("entrada"), {}) or {}
    regras = json_ou_texto(config.get("regras"), []) or []
    if not isinstance(regras, list):
        raise ValueError("Regras precisam ser uma lista JSON.")
    for indice, regra in enumerate(regras):
        if not isinstance(regra, dict):
            continue
        condicoes = regra.get("quando") or regra.get("condicoes") or {}
        if not isinstance(condicoes, dict):
            continue
        ok = all(
            _condicao(
                {
                    "campo": obter_caminho(entrada, str(campo)),
                    "operador": str(regra.get("operador") or "=="),
                    "valor": alvo,
                }
            )["resultado"]
            for campo, alvo in condicoes.items()
        )
        if ok:
            return {
                "regra": indice,
                "resultado": regra.get("entao", regra.get("resultado")),
                "descricao": regra.get("descricao", ""),
            }
    return {"regra": None, "resultado": config.get("padrao"), "descricao": "Padrão"}


def _digitos_cpf_cnpj(valor: Any) -> str:
    return re.sub(r"\D", "", _texto(valor))


def _digito_verificador(numeros: list[int], pesos: list[int]) -> int:
    resto = sum(numero * peso for numero, peso in zip(numeros, pesos, strict=True)) % 11
    return 0 if resto < 2 else 11 - resto


def _validar_documento(valor: Any, tamanho: int) -> bool:
    digitos = _digitos_cpf_cnpj(valor)
    if len(digitos) != tamanho or len(set(digitos)) == 1:
        return False
    numeros = [int(digito) for digito in digitos]
    if tamanho == 11:
        pesos1 = list(range(10, 1, -1))
        pesos2 = list(range(11, 1, -1))
        tamanho_base = 9
    else:
        pesos1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        pesos2 = [6, *pesos1]
        tamanho_base = 12
    return numeros[:tamanho_base] + [
        _digito_verificador(numeros[:tamanho_base], pesos1),
        _digito_verificador(numeros[: tamanho_base + 1], pesos2),
    ] == numeros


def _utilidades_br(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "cpf_validar").lower()
    valor = config.get("valor")
    digitos = _digitos_cpf_cnpj(valor)
    if acao == "cpf_validar":
        resultado: Any = _validar_documento(valor, 11)
    elif acao == "cpf_formatar":
        resultado = (
            f"{digitos[0:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:11]}"
            if len(digitos) == 11
            else _texto(valor)
        )
    elif acao == "cnpj_validar":
        resultado = _validar_documento(valor, 14)
    elif acao == "cnpj_formatar":
        resultado = (
            f"{digitos[0:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:14]}"
            if len(digitos) == 14
            else _texto(valor)
        )
    elif acao == "cep_formatar":
        resultado = f"{digitos[:5]}-{digitos[5:8]}" if len(digitos) == 8 else _texto(valor)
    elif acao == "telefone_formatar":
        if len(digitos) == 11:
            resultado = f"({digitos[:2]}) {digitos[2:7]}-{digitos[7:]}"
        elif len(digitos) == 10:
            resultado = f"({digitos[:2]}) {digitos[2:6]}-{digitos[6:]}"
        else:
            resultado = _texto(valor)
    elif acao == "moeda":
        resultado = _formatar_numero(float(_texto(valor).replace(",", ".")))
    elif acao == "data_br":
        resultado = _data(valor).strftime("%d/%m/%Y")
    else:
        raise ValueError(f"Ação desconhecida nas utilidades BR: {acao}")
    return {"acao": acao, "resultado": resultado}


_SAP_PREFIXO_API = "/document-information-extraction/v1"


def _sap_lista(valor: Any) -> list[str]:
    if isinstance(valor, list):
        return [str(item).strip() for item in valor if str(item).strip()]
    if valor in (None, ""):
        return []
    dados = json_ou_texto(valor, None)
    if isinstance(dados, list):
        return [str(item).strip() for item in dados if str(item).strip()]
    return [parte.strip() for parte in str(valor).split(",") if parte.strip()]


def _sap_opcoes(config: dict[str, Any]) -> dict[str, Any]:
    opcoes: dict[str, Any] = {}
    if config.get("cliente_id"):
        opcoes["clientId"] = str(config["cliente_id"])
    if config.get("tipo_documento"):
        opcoes["documentType"] = str(config["tipo_documento"])
    extracao: dict[str, Any] = {}
    campos_cabecalho = _sap_lista(config.get("campos_cabecalho"))
    campos_linha = _sap_lista(config.get("campos_linha"))
    if campos_cabecalho:
        extracao["headerFields"] = campos_cabecalho
    if campos_linha:
        extracao["lineItemFields"] = campos_linha
    if config.get("schema_name"):
        extracao["schemaName"] = str(config["schema_name"])
    if config.get("schema_version"):
        extracao["schemaVersion"] = str(config["schema_version"])
    if extracao:
        opcoes["extraction"] = extracao
    enriquecimento = json_ou_texto(config.get("enriquecimento"), None)
    if isinstance(enriquecimento, dict) and enriquecimento:
        opcoes["enrichment"] = enriquecimento
    opcoes_usuario = json_ou_texto(config.get("opcoes"), None)
    if isinstance(opcoes_usuario, dict) and opcoes_usuario:
        opcoes.update(opcoes_usuario)
    return opcoes


def _sap_arquivo(config: dict[str, Any]) -> tuple[str, bytes]:
    nome = str(config.get("arquivo_nome") or "documento.pdf").strip()
    conteudo_base64 = config.get("arquivo_base64")
    if conteudo_base64:
        texto = str(conteudo_base64).strip()
        if texto.startswith("data:") and "," in texto:
            texto = texto.split(",", 1)[1]
        try:
            return nome, base64.b64decode(texto, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("arquivo_base64 não é um Base64 válido.") from exc
    caminho_texto = str(config.get("arquivo") or "").strip()
    if not caminho_texto:
        raise ValueError("Informe 'arquivo' ou 'arquivo_base64' para o SAP Document AI.")
    caminho = Path(caminho_texto).expanduser()
    candidatos = [caminho] if caminho.is_absolute() else [
        RAIZ / caminho,
        PASTA_DADOS / caminho,
        PASTA_SAIDAS / caminho,
    ]
    resolvido = next((item.resolve() for item in candidatos if item.is_file()), None)
    if resolvido is None:
        raise ValueError(f"Arquivo não encontrado para o SAP Document AI: {caminho_texto}")
    permitido = resolvido.is_relative_to(RAIZ.resolve()) or resolvido.is_relative_to(
        PASTA_DADOS.resolve()
    )
    if not permitido:
        raise ValueError("O arquivo precisa estar dentro do projeto ou da pasta de dados do Cloud.")
    return resolvido.name, resolvido.read_bytes()


def _sap_base_url(cred: dict[str, Any], config: dict[str, Any]) -> str:
    valor = (
        config.get("api_url")
        or cred.get("api_url")
        or cred.get("url")
        or cred.get("base_url")
        or cred.get("tenantuiurl")
    )
    base = str(valor or "").strip().rstrip("/")
    if not base:
        raise ValueError("Configure a URL da API do SAP Document AI na credencial ou no nó.")
    validar_url(base)
    if not base.endswith(_SAP_PREFIXO_API):
        base = f"{base}{_SAP_PREFIXO_API}"
    return base


def _sap_token_url(cred: dict[str, Any], config: dict[str, Any]) -> str:
    valor = config.get("token_url") or cred.get("token_url") or cred.get("uaa_url")
    url = str(valor or "").strip()
    if not url:
        return ""
    if urlparse(url).path in {"", "/"}:
        url = f"{url}/oauth/token"
    validar_url(url)
    return url


def _sap_token(cred: dict[str, Any], config: dict[str, Any]) -> str:
    for chave in ("access_token", "token"):
        if cred.get(chave):
            return str(cred[chave])
    client_id = cred.get("client_id") or cred.get("clientid") or cred.get("usuario")
    client_secret = cred.get("client_secret") or cred.get("clientsecret") or cred.get("senha")
    token_url = _sap_token_url(cred, config)
    if not all([client_id, client_secret, token_url]):
        raise ValueError(
            "Configure client_id, client_secret e token_url na credencial do SAP Document AI."
        )
    parametros = {}
    if "grant_type=" not in token_url:
        parametros["grant_type"] = "client_credentials"
    resposta = httpx.get(
        token_url,
        auth=(str(client_id), str(client_secret)),
        params=parametros,
        timeout=_timeout(config),
        follow_redirects=True,
    )
    dados = _resposta_api(resposta).get("json") or {}
    token = dados.get("access_token") or dados.get("token")
    if not token:
        raise ValueError("SAP Document AI não devolveu access_token.")
    return str(token)


def _sap_pedido(
    metodo: str,
    url: str,
    token: str,
    config: dict[str, Any],
    **kwargs: Any,
) -> dict[str, Any]:
    validar_url(url)
    resposta = httpx.request(
        metodo,
        url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=max(_timeout(config), 60.0),
        follow_redirects=True,
        **kwargs,
    )
    return _resposta_api(resposta)


def _sap_document_ai(config: dict[str, Any]) -> dict[str, Any]:
    acao = str(config.get("acao") or "extrair_documento").lower()
    cred = _credencial(config.get("credencial"))
    base = _sap_base_url(cred, config)
    token = _sap_token(cred, config)
    if acao == "token":
        return {"acao": acao, "token_configurado": True, "token": "********"}
    headers = {"Authorization": f"Bearer {token}"}
    if acao == "capacidades":
        resposta = httpx.get(
            f"{base}/capabilities",
            headers=headers,
            timeout=_timeout(config),
            follow_redirects=True,
        )
        return {"acao": acao, **_resposta_api(resposta)}
    if acao == "listar_clientes":
        return {
            "acao": acao,
            **_sap_pedido(
                "GET",
                f"{base}/clients",
                token,
                config,
                params={"limit": int(config.get("limite") or 100)},
            ),
        }
    if acao == "criar_cliente":
        cliente_id = str(config.get("cliente_id") or "").strip()
        if not cliente_id:
            raise ValueError("Configure o cliente lógico para criar o cliente.")
        return {
            "acao": acao,
            **_sap_pedido(
                "POST",
                f"{base}/clients",
                token,
                config,
                json={
                    "clientId": cliente_id,
                    "clientName": str(config.get("nome_cliente") or cliente_id),
                },
            ),
        }
    if acao == "remover_cliente":
        cliente_id = str(config.get("id_cliente_remover") or config.get("cliente_id") or "").strip()
        if not cliente_id:
            raise ValueError("Configure o ID do cliente a remover.")
        return {
            "acao": acao,
            **_sap_pedido(
                "DELETE",
                f"{base}/clients/{quote(cliente_id, safe='')}",
                token,
                config,
            ),
        }
    if acao in {"enviar_documento", "extrair_documento"}:
        nome, conteudo = _sap_arquivo(config)
        mime = mimetypes.guess_type(nome)[0] or "application/octet-stream"
        resposta = _sap_pedido(
            "POST",
            f"{base}/document/jobs",
            token,
            config,
            files={"file": (nome, conteudo, mime)},
            data={"options": json.dumps(_sap_opcoes(config), ensure_ascii=False)},
        )
        if acao == "enviar_documento":
            return {"acao": acao, **resposta}
        dados = resposta.get("json") or {}
        id_job = dados.get("id") or dados.get("jobId")
        if not id_job:
            raise ValueError("SAP Document AI não devolveu o id do job de extração.")
        url_job = f"{base}/document/jobs/{quote(str(id_job), safe='')}"
        tentativas = max(1, min(int(config.get("tentativas") or 20), 60))
        intervalo = max(0, min(float(config.get("intervalo") or 3), 60.0))
        ultimo: dict[str, Any] = resposta
        for _ in range(tentativas):
            consulta = _sap_pedido(
                "GET",
                url_job,
                token,
                config,
                params={"extractedValues": str(bool(config.get("esperar", True))).lower()},
            )
            ultimo = consulta
            resultado = consulta.get("json") or {}
            status = str(resultado.get("status") or "").upper()
            if status == "DONE":
                return {
                    **consulta,
                    "acao": acao,
                    "id_job": str(id_job),
                    "http_status": consulta.get("status"),
                    "status": status,
                }
            if status in {"FAILED", "ERROR", "CANCELLED"}:
                raise ValueError(f"SAP Document AI: job {id_job} falhou — {status}")
            if not config.get("esperar", True):
                break
            if tentativas > 1:
                time.sleep(intervalo)
        raise ValueError(
            f"SAP Document AI: job {id_job} não concluiu após {tentativas} consultas. "
            f"Último status: {(ultimo.get('json') or {}).get('status', 'desconhecido')}."
        )
    if acao == "consultar_job":
        id_job = str(config.get("id_job") or "").strip()
        if not id_job:
            raise ValueError("Configure o ID do job a consultar.")
        return {
            "acao": acao,
            **_sap_pedido(
                "GET",
                f"{base}/document/jobs/{quote(id_job, safe='')}",
                token,
                config,
                params={"extractedValues": str(bool(config.get("esperar", True))).lower()},
            ),
        }
    raise ValueError(f"Ação desconhecida no SAP Document AI: {acao}")


def executar(tipo: str, config: dict[str, Any], contexto: dict[str, Any]) -> dict[str, Any]:
    config = resolver_template(config, contexto)
    if tipo in {"gatilho_manual", "gatilho_webhook"}:
        return {"gatilho": tipo, "entrada": contexto.get("entrada", {})}
    if tipo in TIPOS_SENTINELA:
        entrada = contexto.get("entrada") or {}
        if entrada:
            return {"gatilho": tipo, "entrada": entrada}
        # Rodado à mão: usa o registro mais recente como amostra para testar o fluxo.
        return {"gatilho": tipo, "entrada": amostra_gatilho(tipo, config), "amostra": True}
    if tipo == "banco_dados":
        return executar_banco(config, _credencial(config.get("credencial")))
    if tipo == "http":
        return _http(config)
    if tipo == "email":
        return _email(config, contexto)
    if tipo == "excel":
        return _excel(config)
    if tipo == "slack":
        return _slack(config)
    if tipo == "teams":
        return _teams(config)
    if tipo == "google_sheets":
        return _google_sheets(config)
    if tipo == "telegram":
        return _telegram(config)
    if tipo == "discord":
        return _discord(config)
    if tipo == "notion":
        return _notion(config)
    if tipo == "airtable":
        return _airtable(config)
    if tipo == "github":
        return _github(config)
    if tipo == "stripe":
        return _stripe(config)
    if tipo == "openai":
        return _openai(config)
    if tipo == "whatsapp":
        return _whatsapp(config, contexto)
    if tipo == "sap_document_ai":
        return _sap_document_ai(config)
    if tipo == "oracle_fornecedores":
        return executar_oracle(config)
    if tipo == "totvs_fornecedores":
        return executar_totvs(config)
    if tipo == "sap_business_partner":
        return executar_sap_s4(config)
    if tipo == "pushinpay":
        return executar_pushinpay(config)
    if tipo in TIPOS_FUNCOES:
        return executar_funcao(tipo, config)
    if tipo in REST_PERFIS:
        return _api_rest(tipo, config)
    if tipo in nos_extras.TIPOS:
        return nos_extras.executar(tipo, config, contexto, _credencial)
    if tipo == "renderizar_template":
        return _renderizar_template(config, contexto)
    if tipo == "validar_variaveis":
        return _validar_variaveis(config, contexto)
    if tipo == "mesclar_dados":
        return _mesclar_dados(config)
    if tipo == "mapear_valores":
        return _mapear_valores(config)
    if tipo == "tabela_decisao":
        return _tabela_decisao(config)
    if tipo == "utilidades_br":
        return _utilidades_br(config)
    if tipo.startswith("microsoft_graph_"):
        return _microsoft(config, tipo)
    if tipo == "variavel":
        return _variavel(config, contexto)
    if tipo == "transformar":
        return _transformar(config)
    if tipo == "condicao":
        return _condicao(config)
    if tipo == "json":
        return _json(config)
    if tipo == "espera":
        segundos = max(0, min(float(config.get("segundos") or 0), 30))
        time.sleep(segundos)
        return {"segundos": segundos}
    if tipo == "log":
        return {"mensagem": str(config.get("mensagem") or "")}
    if tipo == "fim":
        return {"fim": True}
    raise ValueError(f"Tipo de nó desconhecido: {tipo}")
