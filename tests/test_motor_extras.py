"""Motor: para cada item (C1), tentativas/reprocessar (C2), jornadas (C6), simulação (C10),
versões (C11), escolher caminho e iniciar outro fluxo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app import connectors, db, jornadas, marketing
from app.engine import executar_workflow


def _fluxo(grafo, nos, ligacoes, nome="teste"):
    return db.criar_workflow(nome, "", grafo(nos, ligacoes))


def test_para_cada_roda_o_corpo_por_item_e_continua(grafo):
    fluxo = _fluxo(
        grafo,
        [
            (1, "gatilho_manual", {}),
            (2, "para_cada", {"lista": "{{ entrada.clientes }}"}),
            (3, "variavel", {"acao": "definir", "nome": "ultimo_nome", "valor": "{{ item.nome }}"}),
            (4, "log", {"mensagem": "{{ indice }}: oi {{ item.nome }}"}),
            (5, "log", {"mensagem": "depois: {{ passos.2.itens }} itens"}),
        ],
        [(1, 1, 2), (2, 1, 3), (3, 1, 4), (2, 2, 5)],
    )
    execucao = executar_workflow(
        fluxo, {"clientes": [{"nome": "Ana"}, {"nome": "Bia"}, {"nome": "Caio"}]}
    )
    assert execucao["status"] == "concluido", execucao["erro"]
    nomes = [p["node_nome"] for p in execucao["passos"]]
    assert nomes.count("Log · item 1") == 1 and "Log · item 3" in nomes
    logs = [p["saida"]["mensagem"] for p in execucao["passos"] if p["tipo"] == "log"]
    assert logs == ["0: oi Ana", "1: oi Bia", "2: oi Caio", "depois: 3 itens"]


def test_escolher_caminho(grafo):
    fluxo = _fluxo(
        grafo,
        [
            (1, "gatilho_manual", {}),
            (2, "escolher", {"valor": "{{ entrada.status }}", "casos": "pago, enviado"}),
            (3, "log", {"mensagem": "pago"}),
            (4, "log", {"mensagem": "enviado"}),
            (5, "log", {"mensagem": "senão"}),
        ],
        [(1, 1, 2), (2, 1, 3), (2, 2, 4), (2, 5, 5)],
    )
    for status, esperado in (("Enviado", "enviado"), ("cancelado", "senão")):
        execucao = executar_workflow(fluxo, {"status": status})
        assert execucao["passos"][-1]["saida"]["mensagem"] == esperado


def test_tentativas_e_continuar_em_erro(grafo, monkeypatch):
    chamadas = []

    def instavel(config):
        chamadas.append(1)
        if len(chamadas) < 3:
            raise ValueError("servidor fora")
        return {"status": 200}

    monkeypatch.setattr(connectors, "_http", instavel)
    fluxo = _fluxo(
        grafo,
        [
            (1, "gatilho_manual", {}),
            (2, "http", {"url": "https://x.com", "_tentativas": 2, "_intervalo": 0}),
        ],
        [(1, 1, 2)],
    )
    execucao = executar_workflow(fluxo, {})
    assert execucao["status"] == "concluido" and len(chamadas) == 3
    assert execucao["passos"][-1]["saida"]["_tentativas_usadas"] == 3

    monkeypatch.setattr(connectors, "_http", lambda c: (_ for _ in ()).throw(ValueError("caiu")))
    fluxo = _fluxo(
        grafo,
        [
            (1, "gatilho_manual", {}),
            (2, "http", {"url": "https://x.com", "_continuar_em_erro": True}),
            (3, "log", {"mensagem": "seguiu: {{ ultimo.erro }}"}),
        ],
        [(1, 1, 2), (2, 1, 3)],
    )
    execucao = executar_workflow(fluxo, {})
    assert execucao["status"] == "concluido"
    assert execucao["passos"][-1]["saida"]["mensagem"] == "seguiu: caiu"


def test_reprocessar_execucao_com_erro(grafo, cliente, monkeypatch):
    monkeypatch.setattr(connectors, "_http", lambda c: (_ for _ in ()).throw(ValueError("fora")))
    fluxo = _fluxo(
        grafo, [(1, "gatilho_manual", {}), (2, "http", {"url": "https://x.com"})], [(1, 1, 2)]
    )
    falha = executar_workflow(fluxo, {"pedido": 7})
    assert falha["status"] == "erro"
    monkeypatch.setattr(connectors, "_http", lambda c: {"status": 200})
    nova = cliente.post(f"/api/execucoes/{falha['id']}/reprocessar").json()
    assert nova["status"] == "concluido" and nova["reprocessada_de"] == falha["id"]
    assert nova["entrada"] == {"pedido": 7}
    # em lote: a que já foi reprocessada não entra de novo
    outra = executar_workflow(fluxo | {"grafo": fluxo["grafo"]}, {"pedido": 8})
    db.finalizar_execucao(outra["id"], "erro", "simulado")
    lote = cliente.post(
        "/api/execucoes/reprocessar-erros", json={"workflow_id": fluxo["id"]}
    ).json()
    assert lote["reprocessadas"] == 1


def test_simulacao_nao_envia(grafo, cliente, monkeypatch):
    enviados = []
    monkeypatch.setattr(connectors, "_email_enviar", lambda *a: enviados.append(a) or {"ok": 1})
    fluxo = _fluxo(
        grafo,
        [
            (1, "gatilho_manual", {}),
            (
                2,
                "email",
                {
                    "acao": "enviar",
                    "para": "{{ entrada.email }}",
                    "assunto": "Oi {{ entrada.nome }}",
                    "credencial": "nao-existe",
                },
            ),
        ],
        [(1, 1, 2)],
    )
    resposta = cliente.post(
        f"/api/workflows/{fluxo['id']}/simular",
        json={"entrada": {"email": "ana@x.com", "nome": "Ana"}},
    ).json()
    assert resposta["status"] == "concluido" and resposta["simulacao"] is True
    assert resposta["gatilho"] == "simulacao" and enviados == []
    assert resposta["passos"][-1]["saida"]["config"]["assunto"] == "Oi Ana"


def test_versoes_e_restaurar(cliente, grafo):
    criado = cliente.post(
        "/api/workflows",
        json={"nome": "Versionado", "grafo": grafo([(1, "gatilho_manual", {})], [])},
    ).json()
    cliente.put(f"/api/workflows/{criado['id']}", json={"nome": "Versionado 2"})
    cliente.put(f"/api/workflows/{criado['id']}", json={"ativo": False})  # só ativo: não versiona
    versoes = cliente.get(f"/api/workflows/{criado['id']}/versoes").json()
    assert [v["versao"] for v in versoes["versoes"]] == [2, 1] and versoes["atual"] == 2
    restaurado = cliente.post(f"/api/workflows/{criado['id']}/versoes/1/restaurar").json()
    assert restaurado["nome"] == "Versionado" and restaurado["versao"] == 3
    assert (
        "restaurou v1"
        in cliente.get(f"/api/workflows/{criado['id']}/versoes").json()["versoes"][0]["autor"]
    )


def test_jornada_espera_retoma_e_sai_ao_comprar(grafo, cliente):
    fluxo = _fluxo(
        grafo,
        [
            (1, "gatilho_manual", {}),
            (2, "log", {"mensagem": "boas-vindas {{ entrada.email }}"}),
            (
                3,
                "esperar",
                {
                    "quantidade": 3,
                    "unidade": "dias",
                    "contato": "{{ entrada.email }}",
                    "sair_se_converteu": True,
                },
            ),
            (4, "log", {"mensagem": "lembrete {{ entrada.email }}"}),
        ],
        [(1, 1, 2), (2, 1, 3), (3, 1, 4)],
    )
    ana = executar_workflow(fluxo, {"email": "Ana@x.com"})
    bia = executar_workflow(fluxo, {"email": "bia@x.com"})
    assert ana["status"] == bia["status"] == "aguardando"
    assert len(jornadas.listar(workflow_id=fluxo["id"])) == 2
    assert jornadas.retomar_vencidas()["retomadas"] == 0  # ainda não venceu

    marketing.registrar_conversao("bia@x.com", 99.9)
    daqui_4_dias = datetime.now(UTC) + timedelta(days=4)
    resultado = jornadas.retomar_vencidas(daqui_4_dias)
    assert resultado == {"retomadas": 1, "sairam": 1, "erros": 0}
    ana = db.obter_execucao(ana["id"])
    assert (
        ana["status"] == "concluido"
        and ana["passos"][-1]["saida"]["mensagem"] == "lembrete Ana@x.com"
    )
    bia = db.obter_execucao(bia["id"])
    assert bia["status"] == "concluido" and bia["passos"][-1]["node_nome"] == "Jornada encerrada"

    terceira = executar_workflow(fluxo, {"email": "caio@x.com"})
    assert cliente.post("/api/jornadas/sair", json={"contato": "caio@x.com"}).json() == {
        "encerradas": 1
    }
    assert db.obter_execucao(terceira["id"])["status"] == "cancelado"


def test_esperar_dentro_de_para_cada_e_iniciar_fluxo(grafo):
    jornada = _fluxo(
        grafo,
        [
            (1, "gatilho_manual", {}),
            (2, "esperar", {"quantidade": 1, "unidade": "dias", "contato": "{{ entrada.email }}"}),
        ],
        [(1, 1, 2)],
        nome="jornada",
    )
    errado = _fluxo(
        grafo,
        [
            (1, "gatilho_manual", {}),
            (2, "para_cada", {"lista": "a,b"}),
            (3, "esperar", {"quantidade": 1, "unidade": "dias"}),
        ],
        [(1, 1, 2), (2, 1, 3)],
    )
    assert "Iniciar outro fluxo" in executar_workflow(errado, {})["erro"]
    certo = _fluxo(
        grafo,
        [
            (1, "gatilho_manual", {}),
            (2, "para_cada", {"lista": "{{ entrada.emails }}"}),
            (
                3,
                "iniciar_fluxo",
                {"workflow_id": jornada["id"], "entrada": '{"email": "{{ item }}"}'},
            ),
        ],
        [(1, 1, 2), (2, 1, 3)],
    )
    execucao = executar_workflow(certo, {"emails": ["a@x.com", "b@x.com"]})
    assert execucao["status"] == "concluido"
    assert {e["contato"] for e in jornadas.listar(workflow_id=jornada["id"])} >= {
        "a@x.com",
        "b@x.com",
    }
