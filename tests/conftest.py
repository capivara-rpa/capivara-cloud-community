from __future__ import annotations

import base64
import os
import tempfile
from pathlib import Path

import pytest

PASTA_TESTE = Path(tempfile.mkdtemp(prefix="capivara-cloud-test-"))
os.environ["CAPIVARA_CLOUD_DATA"] = str(PASTA_TESTE)
os.environ["CAPIVARA_CLOUD_BANCO"] = str(PASTA_TESTE / "cloud.db")
os.environ["CAPIVARA_CLOUD_CHAVE"] = str(PASTA_TESTE / "cloud.key")
os.environ["CAPIVARA_CLOUD_KEY"] = base64.urlsafe_b64encode(os.urandom(32)).decode()
os.environ["CAPIVARA_CLOUD_PERMITIR_REDE_LOCAL"] = "false"
os.environ["CAPIVARA_CLOUD_AGENDADOR"] = "false"
os.environ["CAPIVARA_CLOUD_AUTH"] = "true"
os.environ["CAPIVARA_CLOUD_ADMIN_EMAIL"] = "admin@teste.local"
os.environ["CAPIVARA_CLOUD_ADMIN_SENHA"] = "senha-teste-123"
os.environ["CAPIVARA_CLOUD_SESSAO_HORAS"] = "1"


@pytest.fixture(autouse=True)
def banco_iniciado():
    from app import db

    db.iniciar_banco()
    yield


@pytest.fixture
def cliente():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        resposta = test_client.post(
            "/api/auth/login",
            json={
                "email": "admin@teste.local",
                "senha": "senha-teste-123",
            },
        )
        assert resposta.status_code == 200, resposta.text
        yield test_client


@pytest.fixture
def cliente_anonimo():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def montar_grafo(nos: list[tuple], ligacoes: list[tuple]) -> dict:
    """Grafo completo do Drawflow: nós ``(id, tipo, config)`` e ligações ``(de, saída, para)``."""
    from app.connectors import CATALOGO_POR_TIPO

    dados = {}
    for posicao, (id_no, tipo, config) in enumerate(nos):
        conector = CATALOGO_POR_TIPO.get(tipo, {})
        dados[str(id_no)] = {
            "id": int(id_no), "name": tipo, "class": "wf-acao", "html": "", "typenode": False,
            "data": {"tipo": tipo, "nome": conector.get("nome", tipo), "config": config},
            "inputs": {
                f"input_{n + 1}": {"connections": []} for n in range(conector.get("entradas", 1))
            },
            "outputs": {
                f"output_{n + 1}": {"connections": []} for n in range(conector.get("saidas", 1))
            },
            "pos_x": 60 + posicao * 250, "pos_y": 120 + (posicao % 2) * 90,
        }
    for origem, saida, destino in ligacoes:
        saidas = dados[str(origem)]["outputs"].setdefault(f"output_{saida}", {"connections": []})
        saidas["connections"].append({"node": str(destino), "output": "input_1"})
        entradas = dados[str(destino)]["inputs"].setdefault("input_1", {"connections": []})
        entradas["connections"].append({"node": str(origem), "input": f"output_{saida}"})
    return {"drawflow": {"Home": {"data": dados}}}


@pytest.fixture
def grafo():
    return montar_grafo
