"""Marketing: descadastro (C5), WhatsApp oficial (C3), métricas (C7) e e-mail com marca (C8)."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from urllib.parse import parse_qs, urlparse

import pytest

from app import connectors, db, marketing
from app.engine import executar_workflow


@pytest.fixture
def smtp_falso(monkeypatch):
    enviados = []

    class Smtp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send_message(self, mensagem):
            enviados.append(mensagem)

    monkeypatch.setattr(connectors, "_smtp_conectar", lambda cred: Smtp())
    if not db.obter_credencial("smtp_mkt"):
        db.criar_credencial("smtp_mkt", "smtp", {"usuario": "loja@x.com", "senha": "s"})
    return enviados


def _corpo_html(mensagem) -> str:
    return mensagem.get_body(preferencelist=("html",)).get_content()


def test_email_de_marketing_com_marca_rastreio_e_descadastro(grafo, smtp_falso, cliente):
    marketing.salvar_marca({"nome": "Loja Capi", "cor": "#123456", "rodape": "Loja Capi Ltda"})
    fluxo = db.criar_workflow(
        "Informativo",
        "",
        grafo(
            [
                (1, "gatilho_manual", {}),
                (
                    2,
                    "email",
                    {
                        "acao": "enviar",
                        "credencial": "smtp_mkt",
                        "para": "{{ entrada.emails }}",
                        "assunto": "Novidades",
                        "corpo": "Olá!\n\nVeja https://loja.com/ofertas",
                        "marketing": True,
                        "usar_marca": True,
                        "titulo": "Novidades da semana",
                        "botao_texto": "Ver ofertas",
                        "botao_url": "https://loja.com/ofertas",
                    },
                ),
            ],
            [(1, 1, 2)],
        ),
    )
    marketing.suprimir("email", "Saiu@X.com", "teste")
    execucao = executar_workflow(fluxo, {"emails": "ana@x.com, saiu@x.com"})
    saida = execucao["passos"][-1]["saida"]
    assert saida["para"] == ["ana@x.com"] and saida["suprimidos"] == ["saiu@x.com"]
    assert len(smtp_falso) == 1
    mensagem = smtp_falso[0]
    assert mensagem["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    html = _corpo_html(mensagem)
    assert "#123456" in html and "Novidades da semana" in html and "Loja Capi Ltda" in html
    envio_id = saida["envios"][0]
    assert f"/t/a/{envio_id}.gif" in html

    # clique rastreado redireciona e conta; link adulterado é recusado
    link = re.search(r'href="([^"]*/t/c/[^"]+)"', html).group(1).replace("&amp;", "&")
    caminho = urlparse(link)
    resposta = cliente.get(f"{caminho.path}?{caminho.query}", follow_redirects=False)
    assert (
        resposta.status_code == 302 and resposta.headers["location"] == "https://loja.com/ofertas"
    )
    adulterado = cliente.get(f"/t/c/{envio_id}?u=https://golpe.com&t=x", follow_redirects=False)
    assert adulterado.status_code == 400
    assert cliente.get(f"/t/a/{envio_id}.gif").headers["content-type"] == "image/gif"

    # descadastro pelo link do e-mail (um clique)
    sair = mensagem["List-Unsubscribe"].strip("<>")
    q = parse_qs(urlparse(sair).query)
    assert "Confirmar" in cliente.get(f"/descadastro?{urlparse(sair).query}").text
    cliente.post("/descadastro", params={k: v[0] for k, v in q.items()})
    assert marketing.suprimido("email", "ANA@x.com")
    assert cliente.get("/descadastro?canal=email&c=bia@x.com&t=errado").status_code == 400

    metricas = cliente.get("/api/metricas?dias=7").json()
    item = next(f for f in metricas["fluxos"] if f["workflow_id"] == fluxo["id"])
    assert item["email"] == {
        "enviados": 1,
        "abertos": 1,
        "clicados": 1,
        "falhas": 0,
        "taxa_abertura": 100.0,
        "taxa_clique": 100.0,
    }


def test_email_transacional_ignora_lista_e_registra_envio(grafo, smtp_falso):
    marketing.suprimir("email", "cliente@x.com")
    fluxo = db.criar_workflow(
        "Recibo",
        "",
        grafo(
            [
                (1, "gatilho_manual", {}),
                (
                    2,
                    "email",
                    {
                        "acao": "enviar",
                        "credencial": "smtp_mkt",
                        "para": "cliente@x.com",
                        "assunto": "Recibo",
                        "corpo": "Segue o recibo.",
                    },
                ),
            ],
            [(1, 1, 2)],
        ),
    )
    execucao = executar_workflow(fluxo, {})
    assert execucao["status"] == "concluido" and len(smtp_falso) == 1
    assert "List-Unsubscribe" not in smtp_falso[0]


def _assinar(corpo: bytes, segredo: str = "segredo-app") -> str:
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def test_whatsapp_status_respostas_e_sair(grafo, cliente_anonimo, monkeypatch):
    monkeypatch.setenv("CAPIVARA_CLOUD_WHATSAPP_APP_SECRET", "segredo-app")
    monkeypatch.setenv("CAPIVARA_CLOUD_WHATSAPP_VERIFY_TOKEN", "verifica")
    assert (
        cliente_anonimo.get(
            "/api/whatsapp/webhook",
            params={"hub.mode": "subscribe", "hub.verify_token": "verifica", "hub.challenge": "42"},
        ).text
        == "42"
    )
    assert (
        cliente_anonimo.get(
            "/api/whatsapp/webhook",
            params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "42"},
        ).status_code
        == 403
    )

    envio = marketing.criar_envio(
        "whatsapp", "11 98888-7777", "pedido", {"workflow": {"id": "wf-wa"}}
    )
    marketing.atualizar_envio(envio, "enviado", provedor_id="wamid.ABC")
    db.criar_workflow(
        "Responde",
        "",
        grafo(
            [
                (1, "gatilho_whatsapp", {"palavra_chave": "orçamento"}),
                (2, "log", {"mensagem": "{{ entrada.texto }} de {{ entrada.de }}"}),
            ],
            [(1, 1, 2)],
        ),
    )

    def enviar(payload):
        corpo = json.dumps(payload).encode()
        return cliente_anonimo.post(
            "/api/whatsapp/webhook",
            content=corpo,
            headers={"X-Hub-Signature-256": _assinar(corpo), "Content-Type": "application/json"},
        )

    status = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "statuses": [
                                {"id": "wamid.ABC", "status": "read"},
                                {"id": "wamid.ABC", "status": "delivered"},
                            ]
                        }
                    }
                ]
            }
        ]
    }
    assert enviar(status).json()["status"] == 1  # 'entregue' depois de 'lido' não rebaixa
    with db.conectar() as conn:
        assert (
            conn.execute("SELECT status FROM envios WHERE id = ?", (envio,)).fetchone()[0] == "lido"
        )

    mensagens = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "contacts": [{"wa_id": "5511988887777", "profile": {"name": "Ana"}}],
                            "messages": [
                                {
                                    "id": "wamid.R1",
                                    "from": "5511988887777",
                                    "type": "text",
                                    "text": {"body": "Quero um orçamento"},
                                },
                                {
                                    "id": "wamid.R2",
                                    "from": "5511988887777",
                                    "type": "text",
                                    "text": {"body": "SAIR"},
                                },
                            ],
                        }
                    }
                ]
            }
        ]
    }
    resultado = enviar(mensagens).json()
    assert resultado == {"status": 0, "mensagens": 2, "descadastros": 1, "fluxos": 1}
    assert marketing.suprimido("whatsapp", "(11) 98888-7777")
    assert enviar(mensagens).json()["fluxos"] == 0  # reenvio da Meta não roda de novo
    assert (
        cliente_anonimo.post(
            "/api/whatsapp/webhook", content=b"{}", headers={"X-Hub-Signature-256": "sha256=errada"}
        ).status_code
        == 401
    )


def test_whatsapp_marketing_respeita_supressao(grafo, monkeypatch):
    chamadas = []
    monkeypatch.setattr(connectors.httpx, "post", lambda *a, **k: chamadas.append(a))
    marketing.suprimir("whatsapp", "11977776666")
    saida = connectors._whatsapp(
        {"para": "(11) 97777-6666", "marketing": True, "acao": "texto", "texto": "promo"}, {}
    )
    assert saida == {"enviado": False, "suprimido": True, "para": "(11) 97777-6666"}
    assert chamadas == []


def test_previa_e_marca_pela_api(cliente):
    assert cliente.put("/api/marca", json={"nome": "X", "cor": "verde"}).status_code == 400
    cliente.put(
        "/api/marca",
        json={"nome": "Capi Store", "cor": "#1FA463", "rodape": "CNPJ 00", "endereco": "Rua A, 1"},
    )
    previa = cliente.post(
        "/api/email/previa",
        json={
            "config": {
                "assunto": "Oi {{ entrada.nome }}",
                "corpo": "Seu pedido **{{ entrada.id }}** saiu.",
                "usar_marca": True,
                "marketing": True,
                "titulo": "Pedido a caminho",
            },
            "entrada": {"nome": "Ana"},
        },
    ).json()
    assert previa["assunto"] == "Oi Ana"
    assert (
        "<strong>{{ entrada.id }}</strong>" in previa["html"]
    )  # variável sem exemplo fica visível
    assert "Capi Store" in previa["html"] and "Rua A, 1" in previa["html"]
    assert "Não quero mais receber" in previa["html"]


def test_supressoes_e_conversoes_pela_api(cliente):
    cliente.post("/api/supressoes", json={"canal": "email", "contato": "Zed@X.com"})
    assert any(s["contato"] == "zed@x.com" for s in cliente.get("/api/supressoes?busca=zed").json())
    assert cliente.delete("/api/supressoes/email/zed@x.com").json() == {"removido": True}
    conversao = cliente.post("/api/conversoes", json={"contato": "Zed@X.com", "valor": 50}).json()
    assert conversao["contato"] == "zed@x.com" and conversao["valor"] == 50
