from __future__ import annotations

from app.security import conferir_senha, gerar_token, hash_senha, hash_token, token_confere

ADMIN_EMAIL = "admin@teste.local"
ADMIN_SENHA = "senha-teste-123"


def _cliente_limitado():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def test_rotas_publicas_sem_login(cliente_anonimo):
    for rota in (
        "/",
        "/docs",
        "/api/health",
        "/api/config",
        "/api/conectores",
        "/api/credenciais/modelos",
    ):
        resposta = cliente_anonimo.get(rota)
        assert resposta.status_code == 200, rota

    assert cliente_anonimo.get("/api/workflows").status_code == 401
    assert cliente_anonimo.get("/api/estatisticas").status_code == 401
    assert cliente_anonimo.get("/api/auditoria").status_code == 401


def test_login_senha_errada_e_sucesso(cliente_anonimo):
    errada = cliente_anonimo.post(
        "/api/auth/login",
        json={"email": ADMIN_EMAIL, "senha": "errada"},
    )
    assert errada.status_code == 401

    correta = cliente_anonimo.post(
        "/api/auth/login",
        json={"email": ADMIN_EMAIL, "senha": ADMIN_SENHA},
    )
    assert correta.status_code == 200
    assert "token" in correta.json()
    assert cliente_anonimo.cookies.get("capivara_cloud_sessao")

    eu = cliente_anonimo.get("/api/auth/me")
    assert eu.status_code == 200
    assert eu.json()["admin"] is True
    assert len(eu.json()["permissoes"]) == 16


def test_admin_tem_acesso_a_rotas_protegidas(cliente):
    assert cliente.get("/api/workflows").status_code == 200
    assert cliente.get("/api/estatisticas").status_code == 200
    assert cliente.get("/api/usuarios").status_code == 200
    assert cliente.get("/api/papeis").status_code == 200
    assert cliente.get("/api/permissoes").status_code == 200
    assert cliente.get("/api/empresas").status_code == 200
    assert cliente.get("/api/auditoria").status_code == 200


def test_usuario_com_papel_limitado(cliente):
    papel = cliente.post("/api/papeis", json={"nome": "Leitor", "descricao": "Só leitura"})
    assert papel.status_code == 201, papel.text
    papel_id = papel.json()["id"]

    permissoes = cliente.post(
        f"/api/papeis/{papel_id}/permissoes",
        json={"permissoes": ["workflows.ver"]},
    )
    assert permissoes.status_code == 200, permissoes.text
    assert permissoes.json()["permissoes"] == ["workflows.ver"]

    usuario = cliente.post(
        "/api/usuarios",
        json={
            "nome": "Leitor",
            "email": "leitor@teste.local",
            "senha": "senha-leitor-123",
            "papeis": [papel_id],
        },
    )
    assert usuario.status_code == 201, usuario.text
    assert usuario.json()["permissoes"] == ["workflows.ver"]

    with _cliente_limitado() as limitado:
        entrada = limitado.post(
            "/api/auth/login",
            json={"email": "leitor@teste.local", "senha": "senha-leitor-123"},
        )
        assert entrada.status_code == 200, entrada.text
        assert limitado.get("/api/workflows").status_code == 200
        assert limitado.get("/api/estatisticas").status_code == 403
        assert limitado.get("/api/auditoria").status_code == 403
        assert limitado.post("/api/workflows", json={"nome": "Bloqueado"}).status_code == 403


def test_logout_invalida_sessao(cliente):
    assert cliente.get("/api/workflows").status_code == 200
    saida = cliente.post("/api/auth/logout")
    assert saida.status_code == 204
    assert cliente.get("/api/workflows").status_code == 401


def test_auditoria_registra_login(cliente):
    entradas = cliente.get("/api/auditoria").json()
    assert any(item["acao"] == "login" and item["ator"] == ADMIN_EMAIL for item in entradas)


def test_permissao_desconhecida_returns_400(cliente):
    papel = cliente.post("/api/papeis", json={"nome": "Inválido"}).json()
    resposta = cliente.post(
        f"/api/papeis/{papel['id']}/permissoes",
        json={"permissoes": ["nao.existe"]},
    )
    assert resposta.status_code == 400
    assert "Permissões desconhecidas" in resposta.json()["detail"]


def test_usuario_duplicado_returns_409(cliente):
    dados = {
        "nome": "Duplicado",
        "email": "duplicado@teste.local",
        "senha": "senha-duplicado-123",
    }
    assert cliente.post("/api/usuarios", json=dados).status_code == 201
    assert cliente.post("/api/usuarios", json=dados).status_code == 409


def test_usuario_inativo_nao_loga(cliente, cliente_anonimo):
    usuario = cliente.post(
        "/api/usuarios",
        json={
            "nome": "Inativo",
            "email": "inativo@teste.local",
            "senha": "senha-inativo-123",
        },
    ).json()
    desativado = cliente.post(
        f"/api/usuarios/{usuario['id']}/acao", json={"ativo": False}
    )
    assert desativado.status_code == 200

    entrada = cliente_anonimo.post(
        "/api/auth/login",
        json={"email": "inativo@teste.local", "senha": "senha-inativo-123"},
    )
    assert entrada.status_code == 401


def test_hash_de_senha_e_token():
    senha = "senha-segura-123"
    hash_guardado = hash_senha(senha)
    assert hash_guardado != senha
    assert hash_guardado.startswith("pbkdf2_sha256$")
    assert conferir_senha(senha, hash_guardado)
    assert not conferir_senha("outra", hash_guardado)
    assert not conferir_senha(senha, None)

    token = gerar_token()
    hash_guardado = hash_token(token)
    assert token_confere(token, hash_guardado)
    assert not token_confere("outro", hash_guardado)
    assert not token_confere(None, hash_guardado)


def test_senha_nao_vaza_em_auditoria(cliente):
    novo = cliente.post(
        "/api/usuarios",
        json={
            "nome": "Senha Auditada",
            "email": "auditoria@teste.local",
            "senha": "senha-original-123",
        },
    )
    assert novo.status_code == 201, novo.text
    resposta = cliente.post(
        f"/api/usuarios/{novo.json()['id']}/acao",
        json={"senha": "senha-nova-123456"},
    )
    assert resposta.status_code == 200
    entradas = cliente.get("/api/auditoria").json()
    assert all("senha-nova-123456" not in str(item) for item in entradas)
