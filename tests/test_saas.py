"""Cloud como SaaS (C12): isolamento por empresa, limites do plano e cobrança recorrente."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import db, saas
from app.main import app


@pytest.fixture
def modo_saas(monkeypatch):
    monkeypatch.setenv("CAPIVARA_CLOUD_SAAS", "true")


def _cliente_da_empresa(empresa_nome: str) -> tuple[TestClient, str]:
    empresa = db.criar_empresa(empresa_nome)
    email = f"dono@{empresa_nome.lower().replace(' ', '')}.com"
    db.criar_usuario("Dono", email, "senha-123456", admin=True, empresa_id=empresa["id"])
    cliente = TestClient(app)
    assert (
        cliente.post("/api/auth/login", json={"email": email, "senha": "senha-123456"}).status_code
        == 200
    )
    return cliente, empresa["id"]


def test_empresas_nao_se_enxergam(modo_saas, grafo):
    cliente_a, empresa_a = _cliente_da_empresa("Padaria A")
    cliente_b, _ = _cliente_da_empresa("Oficina B")
    fluxo = cliente_a.post("/api/workflows", json={"nome": "Da padaria"}).json()
    assert fluxo["empresa_id"] == empresa_a
    assert all(w["id"] != fluxo["id"] for w in cliente_b.get("/api/workflows").json())
    assert cliente_b.get(f"/api/workflows/{fluxo['id']}").status_code == 404
    assert cliente_b.post(f"/api/workflows/{fluxo['id']}/executar").status_code == 404
    cliente_a.post(
        "/api/credenciais", json={"nome": "smtp-padaria", "tipo": "smtp", "dados": {"x": 1}}
    )
    assert all(c["nome"] != "smtp-padaria" for c in cliente_b.get("/api/credenciais").json())

    # um fluxo da empresa B não usa a credencial da empresa A, mesmo sabendo o nome
    fluxo_b = cliente_b.post(
        "/api/workflows",
        json={
            "nome": "Espião",
            "grafo": grafo(
                [
                    (1, "gatilho_manual", {}),
                    (
                        2,
                        "email",
                        {
                            "acao": "enviar",
                            "credencial": "smtp-padaria",
                            "para": "a@x.com",
                            "assunto": "x",
                        },
                    ),
                ],
                [(1, 1, 2)],
            ),
        },
    ).json()
    execucao = cliente_b.post(f"/api/workflows/{fluxo_b['id']}/executar").json()
    assert execucao["status"] == "erro" and "não encontrada" in execucao["erro"]


def test_limites_do_plano_gratis(modo_saas, grafo):
    cliente, empresa = _cliente_da_empresa("Loja Limite")
    for numero in range(3):
        assert cliente.post("/api/workflows", json={"nome": f"F{numero}"}).status_code == 201
    quarto = cliente.post("/api/workflows", json={"nome": "F4"})
    assert quarto.status_code == 402 and "plano Grátis" in quarto.json()["detail"]

    saas.atualizar_plano("gratis", {"limite_execucoes": 2})
    try:
        fluxo = db.listar_workflows(empresa)[0]
        db.atualizar_workflow(fluxo["id"], grafo=grafo([(1, "gatilho_manual", {})], []))
        assert cliente.post(f"/api/workflows/{fluxo['id']}/executar").status_code == 200
        assert cliente.post(f"/api/workflows/{fluxo['id']}/executar").status_code == 200
        bloqueado = cliente.post(f"/api/workflows/{fluxo['id']}/executar")
        assert bloqueado.status_code == 400 and "execuções do mês" in bloqueado.json()["detail"]
        # simulação não gasta o plano
        assert cliente.post(f"/api/workflows/{fluxo['id']}/simular").status_code == 200
        uso = cliente.get("/api/saas/minha-empresa").json()
        assert uso["uso"]["execucoes_mes"] == 2 and uso["limites"]["fluxos"] == 3
    finally:
        saas.atualizar_plano("gratis", {"limite_execucoes": 300})


def test_cobranca_mensal_inadimplencia_e_pagamento(modo_saas, cliente, monkeypatch):
    empresa = db.criar_empresa("Cliente Pagante")
    resposta = cliente.post(
        f"/api/saas/empresas/{empresa['id']}/plano", json={"plano_id": "essencial"}
    )
    assert resposta.json()["plano"]["preco_mensal"] == 97.0
    monkeypatch.setattr(
        saas, "_criar_cobranca_pix", lambda cobranca: {"provedor_id": "pp-1", "qr_code": "000201"}
    )
    assert saas.cobrar_assinaturas()["geradas"] >= 1
    assert saas.cobrar_assinaturas()["geradas"] == 0  # mesma referência não duplica
    uso = saas.uso(empresa["id"])
    assert uso["cobrancas"][0]["qr_code"] == "000201"
    proxima = date.fromisoformat(uso["assinatura"]["proxima_cobranca"])
    assert proxima.month == (date.today().month % 12) + 1

    with db.conectar() as conn:
        conn.execute(
            "UPDATE cobrancas SET criado_em = '2020-01-01T00:00:00+00:00' WHERE empresa_id = ?",
            (empresa["id"],),
        )
    saas.cobrar_assinaturas()
    assert saas.obter_assinatura(empresa["id"])["status"] == "inadimplente"

    # aviso falso (transação não paga na PushinPay) não libera
    assert saas.confirmar_pagamento("pp-1", consultar=lambda i: False)["status"] == "pendente"
    assert saas.confirmar_pagamento("pp-1", consultar=lambda i: True)["status"] == "paga"
    assert saas.obter_assinatura(empresa["id"])["status"] == "ativa"


def test_sem_modo_saas_nada_bloqueia(cliente):
    assert saas.ativo() is False
    assert cliente.get("/api/saas/planos").json()["ativo"] is False
