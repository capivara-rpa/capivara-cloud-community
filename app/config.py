from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

NOME = "Capivara Cloud"
VERSAO = "0.1.0"
DESCRICAO = (
    "Automação de APIs em português, com workflows visuais, conectores, "
    "credenciais cifradas e execução observável."
)

PASTA_DADOS = Path(os.getenv("CAPIVARA_CLOUD_DATA", RAIZ / "data")).resolve()
PASTA_DADOS.mkdir(parents=True, exist_ok=True)
PASTA_SAIDAS = PASTA_DADOS / "output"
PASTA_SAIDAS.mkdir(parents=True, exist_ok=True)

BANCO = Path(os.getenv("CAPIVARA_CLOUD_BANCO", PASTA_DADOS / "cloud.db"))
CHAVE_ARQUIVO = Path(os.getenv("CAPIVARA_CLOUD_CHAVE", PASTA_DADOS / "cloud.key"))
PASTA_ESTATICOS = RAIZ / "app" / "static"

HOST = os.getenv("CAPIVARA_CLOUD_HOST", "127.0.0.1")
PORTA = int(os.getenv("CAPIVARA_CLOUD_PORTA", "8787"))
PERMITIR_REDE_LOCAL = os.getenv(
    "CAPIVARA_CLOUD_PERMITIR_REDE_LOCAL", "false"
).strip().lower() in {"1", "true", "sim", "yes"}

FUSO = os.getenv("CAPIVARA_CLOUD_FUSO", "America/Sao_Paulo")
AGENDADOR_ATIVO = os.getenv(
    "CAPIVARA_CLOUD_AGENDADOR", "true"
).strip().lower() in {"1", "true", "sim", "yes"}
INTERVALO_AGENDADOR = max(
    30, int(os.getenv("CAPIVARA_CLOUD_INTERVALO_AGENDADOR", "60"))
)

AUTH_ATIVO = os.getenv("CAPIVARA_CLOUD_AUTH", "true").strip().lower() in {
    "1",
    "true",
    "sim",
    "yes",
}
ADMIN_EMAIL = os.getenv("CAPIVARA_CLOUD_ADMIN_EMAIL", "admin@capivara.local")
ADMIN_SENHA = os.getenv("CAPIVARA_CLOUD_ADMIN_SENHA", "admin")
SESSAO_HORAS = max(1, int(os.getenv("CAPIVARA_CLOUD_SESSAO_HORAS", "12")))
COOKIE_SESSAO = "capivara_cloud_sessao"
