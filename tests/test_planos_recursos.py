"""Recursos por plano no Cloud SaaS (comercial/08): o Grátis vê tudo e usa o essencial."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import db, modelos_prontos, saas
from app.main import app


@pytest.fixture
def modo_saas(monkeypatch):
    monkeypatch.setenv("CAPIVARA_CLOUD_SAAS", "true")
    yield
    # o banco dos testes é compartilhado: empresa pagante daqui entraria na cobrança
    # mensal de outros testes (test_saas.py)
    with db.conectar() as conn:
        conn.execute("UPDATE assinaturas SET plano_id = 'gratis'")


def _cliente(nome: str) -> tuple[TestClient, str]:
    empresa = db.criar_empresa(nome)
    email = f"dono@{nome.lower().replace(' ', '')}.com"
    db.criar_usuario("Dono", email, "senha-123456", admin=True, empresa_id=empresa["id"])
    cliente = TestClient(app)
    resposta = cliente.post("/api/auth/login", json={"email": email, "senha": "senha-123456"})
    assert resposta.status_code == 200
    return cliente, empresa["id"]


def _valores(id_modelo: str) -> dict:
    """Preenche os parâmetros obrigatórios com valores de teste."""
    valores = {}
    for parametro in modelos_prontos.MODELOS_POR_ID[id_modelo]["parametros"]:
        if parametro.get("padrao") not in (None, ""):
            continue
        tipo = parametro.get("tipo")
        valores[parametro["nome"]] = 1 if tipo == "number" else "teste_x"
    return valores


def _usar(cliente: TestClient, id_modelo: str):
    return cliente.post(f"/api/modelos/{id_modelo}/usar", json={"parametros": _valores(id_modelo)})


def _grafo_whats(grafo):
    nos = [(1, "gatilho_manual", {}), (2, "whatsapp", {"acao": "enviar_texto"})]
    return grafo(nos, [(1, 1, 2)])


def _criar(cliente: TestClient, grafo_fluxo) -> int:
    return cliente.post("/api/workflows", json={"nome": "F", "grafo": grafo_fluxo}).status_code


def test_essenciais_existem_e_sao_vinte():
    ids = {modelo["id"] for modelo in modelos_prontos.MODELOS}
    assert ids >= saas.MODELOS_ESSENCIAIS
    assert len(saas.MODELOS_ESSENCIAIS) == 20


@pytest.mark.parametrize("id_modelo", sorted(saas.MODELOS_ESSENCIAIS))
def test_modelo_essencial_nao_usa_conector_pago(id_modelo):
    grafo = modelos_prontos.montar(id_modelo, _valores(id_modelo))
    pagos = [t for t in saas._tipos_do_grafo(grafo) if saas.nivel_minimo_do_tipo(t) > 1]
    assert not pagos, f"{id_modelo} usa conector pago: {pagos}"


def test_gratis_lista_todos_os_modelos_com_o_plano_minimo(modo_saas):
    cliente, _ = _cliente("Vitrine")
    modelos = cliente.get("/api/modelos").json()
    assert len(modelos) == len(modelos_prontos.MODELOS)
    essenciais = [m for m in modelos if m["plano_minimo"] is None]
    assert len(essenciais) == 20
    assert sum(1 for m in modelos if not m["bloqueado"]) == 20
    assert {m["plano_minimo"] for m in modelos} == {None, "Essencial"}


def test_gratis_usa_essencial_e_nao_usa_pacote_de_setor(modo_saas):
    cliente, empresa = _cliente("Clinica Gratis")
    ok = _usar(cliente, "conta-a-vencer-email")
    assert ok.status_code == 201, ok.text
    negado = _usar(cliente, "exame-pronto-email")
    assert negado.status_code == 402
    assert "Essencial" in negado.json()["detail"]

    saas.mudar_plano(empresa, "essencial")
    liberado = _usar(cliente, "exame-pronto-email")
    assert liberado.status_code == 201


def test_gratis_nao_salva_fluxo_com_whatsapp(modo_saas, grafo):
    cliente, empresa = _cliente("Loja Zap")
    com_whats = _grafo_whats(grafo)
    resposta = cliente.post("/api/workflows", json={"nome": "Zap", "grafo": com_whats})
    assert resposta.status_code == 402
    assert "WhatsApp" in resposta.json()["detail"] or "whatsapp" in resposta.json()["detail"]

    fluxo = cliente.post("/api/workflows", json={"nome": "Simples"}).json()
    editar = cliente.put(f"/api/workflows/{fluxo['id']}", json={"grafo": com_whats})
    assert editar.status_code == 402

    saas.mudar_plano(empresa, "essencial")
    editar = cliente.put(f"/api/workflows/{fluxo['id']}", json={"grafo": com_whats})
    assert editar.status_code == 200


def test_jornadas_sao_do_profissional(modo_saas, grafo):
    cliente, empresa = _cliente("Marketing Ltda")
    saas.mudar_plano(empresa, "essencial")
    com_espera = grafo([(1, "gatilho_manual", {}), (2, "esperar", {})], [(1, 1, 2)])
    assert _criar(cliente, com_espera) == 402
    saas.mudar_plano(empresa, "profissional")
    assert _criar(cliente, com_espera) == 201


def test_fora_do_modo_saas_nada_bloqueia(grafo, cliente):
    com_whats = _grafo_whats(grafo)
    assert _criar(cliente, com_whats) == 201
    assert _usar(cliente, "exame-pronto-email").status_code == 201
