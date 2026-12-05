from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import pytest
from openpyxl import Workbook, load_workbook

from app import bancos, db, gatilhos
from app.config import PASTA_DADOS, PASTA_SAIDAS
from app.exemplos import _no
from app.gatilhos import agora_local


def _agora(dias: float = 0) -> str:
    momento = agora_local() - timedelta(days=dias)
    return momento.strftime("%Y-%m-%d %H:%M:%S")


@pytest.fixture
def loja():
    """SQLite de teste dentro da pasta de dados, com credencial do tipo banco."""
    arquivo = PASTA_DADOS / "bancos" / "teste-gatilhos.db"
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.unlink(missing_ok=True)
    conexao = sqlite3.connect(arquivo)
    conexao.executescript(
        """
        CREATE TABLE clientes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT, email TEXT, telefone TEXT
        );
        CREATE TABLE pedidos (
            id INTEGER PRIMARY KEY AUTOINCREMENT, cliente_id INTEGER, status TEXT,
            criado_em TEXT, atualizado_em TEXT
        );
        """
    )
    conexao.executemany(
        "INSERT INTO clientes (nome, email, telefone) VALUES (?, ?, ?)",
        [("Ana", "ana@ex.com", "11988887777"), ("Bia", "bia@ex.com", "21977776666")],
    )
    conexao.commit()
    conexao.close()
    if not db.obter_credencial("banco_teste"):
        db.criar_credencial(
            "banco_teste", "banco", {"tipo": "sqlite", "arquivo": "bancos/teste-gatilhos.db"}
        )

    def sql(comando: str, parametros: tuple = ()) -> None:
        with sqlite3.connect(arquivo) as conn:
            conn.execute(comando, parametros)

    return sql


def _fluxo(config: dict, tipo: str = "gatilho_banco", ativo: bool = True) -> dict:
    grafo = {
        "drawflow": {
            "Home": {
                "data": {
                    "1": _no(
                        1,
                        tipo,
                        "Gatilho",
                        config,
                        100,
                        100,
                        categoria="gatilho",
                        icone="⛁",
                        entradas=0,
                        conexoes_saida=[("2", "output_1")],
                    ),
                    "2": _no(
                        2,
                        "log",
                        "Log",
                        {"mensagem": "Oi {{ entrada.nome }}"},
                        400,
                        100,
                        categoria="logica",
                        icone="≡",
                        conexoes_entrada=[("1", "input_1")],
                        saidas=0,
                    ),
                }
            }
        }
    }
    return db.criar_workflow("Fluxo de teste", "", grafo, ativo=ativo)


def _mensagens(workflow_id: str) -> list[str]:
    mensagens = []
    for execucao in db.listar_execucoes(200):
        if execucao["workflow_id"] != workflow_id:
            continue
        detalhe = db.obter_execucao(execucao["id"])
        mensagens += [p["saida"].get("mensagem") for p in detalhe["passos"] if p["tipo"] == "log"]
    return sorted(m for m in mensagens if m)


def _entradas(workflow_id: str) -> list[dict]:
    return [
        db.obter_execucao(execucao["id"])["entrada"]
        for execucao in db.listar_execucoes(200)
        if execucao["workflow_id"] == workflow_id
    ]


def _verificar(workflow_id: str) -> dict:
    return gatilhos.verificar_gatilhos(workflow_id)


# --------------------------------------------------------------------------- bancos


def test_citar_e_adaptar_por_dialeto():
    assert bancos.citar("vendas.pedidos", "postgresql") == '"vendas"."pedidos"'
    assert bancos.citar("pedidos", "mysql") == "`pedidos`"
    assert bancos.citar("dbo.pedidos", "sqlserver") == "[dbo].[pedidos]"
    with pytest.raises(ValueError):
        bancos.citar("pedidos; DROP TABLE x", "sqlite")
    assert bancos.adaptar_sql("a = ? AND b LIKE '10%'", "postgresql", True) == (
        "a = %s AND b LIKE '10%%'"
    )
    assert bancos.adaptar_sql("a = ?", "sqlite", True) == "a = ?"


def test_selecionar_usa_top_no_sql_server_e_limit_nos_demais():
    assert bancos.selecionar("sqlserver", "*", "[t]", ordem="[id]", limite=5) == (
        "SELECT TOP 5 * FROM [t] ORDER BY [id]"
    )
    assert bancos.selecionar("mysql", "*", "`t`", onde="`id` > ?", limite=5) == (
        "SELECT * FROM `t` WHERE `id` > ? LIMIT 5"
    )


def test_consulta_so_aceita_select_unico():
    assert bancos.consulta_somente_leitura("select 1;") == "select 1"
    for ruim in ("DELETE FROM clientes", "SELECT 1; DROP TABLE x", ""):
        with pytest.raises(ValueError):
            bancos.consulta_somente_leitura(ruim)


def test_sqlite_fora_da_pasta_de_dados_e_host_privado_sao_bloqueados():
    sqlite_fora = {"tipo": "sqlite", "arquivo": "../../etc/passwd"}
    with pytest.raises(ValueError, match="pasta de dados"), bancos.conectar(sqlite_fora):
        pass
    privado = {"tipo": "postgresql", "host": "10.0.0.5"}
    with pytest.raises(ValueError, match="bloque"), bancos.conectar(privado):
        pass


def test_no_banco_lista_tabelas_colunas_e_busca_registro(loja):
    from app.connectors import executar

    cred = {"credencial": "banco_teste"}
    tabelas = executar("banco_dados", {**cred, "acao": "listar_tabelas"}, {})
    assert {"clientes", "pedidos"} <= set(tabelas["tabelas"])
    colunas = executar("banco_dados", {**cred, "acao": "listar_colunas", "tabela": "clientes"}, {})
    assert [c["nome"] for c in colunas["colunas"]] == ["id", "nome", "email", "telefone"]
    achado = executar(
        "banco_dados",
        {**cred, "acao": "buscar_registro", "tabela": "clientes", "valor": "{{ entrada.id }}"},
        {"entrada": {"id": 2}},
    )
    assert achado["registro"]["nome"] == "Bia" and "fim" not in achado
    vazio = executar(
        "banco_dados", {**cred, "acao": "buscar_registro", "tabela": "clientes", "valor": 99}, {}
    )
    assert vazio["fim"] is True and vazio["encontrado"] is False
    consulta = executar(
        "banco_dados",
        {
            **cred,
            "acao": "consultar",
            "sql": "SELECT nome FROM clientes WHERE id = ?",
            "parametros": "[1]",
        },
        {},
    )
    assert consulta["primeira"] == {"nome": "Ana"}


# --------------------------------------------------------------------------- gatilho de banco


def test_novo_registro_marca_ponto_de_partida_e_dispara_so_o_que_chega_depois(loja):
    workflow = _fluxo({"credencial": "banco_teste", "modo": "novo_registro", "tabela": "clientes"})
    primeira = _verificar(workflow["id"])
    assert primeira["disparos"] == 0
    loja("INSERT INTO clientes (nome, email) VALUES ('Caio', 'caio@ex.com')")
    loja("INSERT INTO clientes (nome, email) VALUES ('Duda', 'duda@ex.com')")
    assert _verificar(workflow["id"])["disparos"] == 2
    assert _verificar(workflow["id"])["disparos"] == 0
    assert _mensagens(workflow["id"]) == ["Oi Caio", "Oi Duda"]
    estado = db.obter_gatilho(workflow["id"])
    assert estado["disparos"] == 2 and estado["cursor"] == 4


def test_processar_existentes_e_ignorar_sem(loja):
    loja("INSERT INTO clientes (nome, email) VALUES ('Sem Email', NULL)")
    workflow = _fluxo(
        {
            "credencial": "banco_teste",
            "modo": "novo_registro",
            "tabela": "clientes",
            "processar_existentes": True,
            "ignorar_sem": "email",
        }
    )
    resultado = _verificar(workflow["id"])
    assert resultado["disparos"] == 2
    assert _mensagens(workflow["id"]) == ["Oi Ana", "Oi Bia"]


def test_registro_alterado_so_dispara_quando_a_coluna_observada_muda(loja):
    loja(
        "INSERT INTO pedidos (cliente_id, status, criado_em, atualizado_em) "
        "VALUES (1, 'pago', ?, ?)",
        (_agora(1), _agora(1)),
    )
    workflow = _fluxo(
        {
            "credencial": "banco_teste",
            "modo": "registro_alterado",
            "tabela": "pedidos",
            "coluna_data": "atualizado_em",
            "chave": "id",
            "coluna_observada": "status",
        }
    )
    assert _verificar(workflow["id"])["disparos"] == 0
    loja("UPDATE pedidos SET status = 'enviado', atualizado_em = ? WHERE id = 1", (_agora(0.5),))
    assert _verificar(workflow["id"])["disparos"] == 1
    loja("UPDATE pedidos SET atualizado_em = ? WHERE id = 1", (_agora(0.4),))
    assert _verificar(workflow["id"])["disparos"] == 0
    loja("UPDATE pedidos SET status = 'entregue', atualizado_em = ? WHERE id = 1", (_agora(0.3),))
    assert _verificar(workflow["id"])["disparos"] == 1
    mudancas = sorted((e["_anterior"], e["status"]) for e in _entradas(workflow["id"]))
    assert mudancas == [("enviado", "entregue"), ("pago", "enviado")]
    # Pedido novo não é mudança de status; a mudança seguinte dele é.
    loja(
        "INSERT INTO pedidos (cliente_id, status, criado_em, atualizado_em) "
        "VALUES (2, 'pago', ?, ?)",
        (_agora(0.2), _agora(0.2)),
    )
    assert _verificar(workflow["id"])["disparos"] == 0
    loja("UPDATE pedidos SET status = 'enviado', atualizado_em = ? WHERE id = 2", (_agora(0.1),))
    assert _verificar(workflow["id"])["disparos"] == 1


def test_sem_atividade_dispara_uma_vez_para_quem_acabou_de_virar_inativo(loja):
    pedidos = [(1, 200), (1, 95), (2, 92)]  # Ana parou há 95 dias, Bia há 92
    for cliente, dias in pedidos:
        loja(
            "INSERT INTO pedidos (cliente_id, status, criado_em, atualizado_em) "
            "VALUES (?, 'entregue', ?, ?)",
            (cliente, _agora(dias), _agora(dias)),
        )
    config = {
        "credencial": "banco_teste",
        "modo": "sem_atividade",
        "tabela": "pedidos",
        "coluna_referencia": "cliente_id",
        "coluna_data": "criado_em",
        "dias_sem_atividade": 90,
        "tabela_detalhes": "clientes",
        "coluna_detalhes": "id",
    }
    workflow = _fluxo(config)
    assert _verificar(workflow["id"])["disparos"] == 2
    assert _verificar(workflow["id"])["disparos"] == 0
    assert _mensagens(workflow["id"]) == ["Oi Ana", "Oi Bia"]
    entrada = _entradas(workflow["id"])[0]
    assert entrada["dias_sem_atividade"] == 90 and entrada["ultima_atividade"]

    # Fora da janela de 7 dias (parou há 200 dias) só entra com processar_existentes.
    antigo = _fluxo({**config, "dias_sem_atividade": 150})
    assert _verificar(antigo["id"])["disparos"] == 0
    todos = _fluxo({**config, "dias_sem_atividade": 150, "processar_existentes": True})
    assert _verificar(todos["id"])["disparos"] == 0  # Ana comprou de novo há 95 dias
    loja("DELETE FROM pedidos WHERE id = 2")
    assert _verificar(todos["id"])["disparos"] == 1


def test_consulta_personalizada_dispara_para_linhas_novas_ou_alteradas(loja):
    workflow = _fluxo(
        {
            "credencial": "banco_teste",
            "modo": "consulta",
            "sql": "SELECT id, nome, email FROM clientes WHERE email LIKE '%@ex.com'",
            "chave": "id",
        }
    )
    assert _verificar(workflow["id"])["disparos"] == 0
    loja("INSERT INTO clientes (nome, email) VALUES ('Caio', 'caio@ex.com')")
    loja("UPDATE clientes SET nome = 'Ana Maria' WHERE id = 1")
    assert _verificar(workflow["id"])["disparos"] == 2
    assert _mensagens(workflow["id"]) == ["Oi Ana Maria", "Oi Caio"]


def test_mudar_configuracao_recomeca_e_fluxo_pausado_nao_e_vigiado(loja):
    workflow = _fluxo(
        {"credencial": "banco_teste", "modo": "novo_registro", "tabela": "clientes"},
        ativo=False,
    )
    assert gatilhos.verificar_gatilhos()["verificados"] == 0
    _verificar(workflow["id"])
    antes = db.obter_gatilho(workflow["id"])
    grafo = workflow["grafo"]
    grafo["drawflow"]["Home"]["data"]["1"]["data"]["config"]["processar_existentes"] = True
    db.atualizar_workflow(workflow["id"], grafo=grafo)
    assert _verificar(workflow["id"])["disparos"] == 2
    assert antes["assinatura"] != db.obter_gatilho(workflow["id"])["assinatura"]
    # Intervalo e janela não mudam o que é vigiado: o progresso continua.
    grafo["drawflow"]["Home"]["data"]["1"]["data"]["config"]["intervalo_minutos"] = 30
    db.atualizar_workflow(workflow["id"], grafo=grafo)
    assert _verificar(workflow["id"])["disparos"] == 0


def test_janela_de_envio(monkeypatch):
    dez_da_noite = datetime(2026, 12, 4, 1, 0)  # 22h em São Paulo (UTC-3)
    from datetime import UTC

    quando = dez_da_noite.replace(tzinfo=UTC)
    assert gatilhos.dentro_da_janela({"janela_envio": ""}, quando)
    assert not gatilhos.dentro_da_janela({"janela_envio": "09:00-20:00"}, quando)
    assert gatilhos.dentro_da_janela({"janela_envio": "21:00-06:00"}, quando)
    with pytest.raises(ValueError):
        gatilhos.dentro_da_janela({"janela_envio": "nove-dez"}, quando)


def test_rodar_a_mao_usa_o_registro_mais_recente_como_amostra(loja):
    from app.engine import executar_workflow

    loja("INSERT INTO clientes (nome, email) VALUES ('Sem Email', '')")
    workflow = _fluxo(
        {
            "credencial": "banco_teste",
            "modo": "novo_registro",
            "tabela": "clientes",
            "ignorar_sem": "email",
        }
    )
    execucao = executar_workflow(workflow, {}, "manual")
    assert execucao["status"] == "concluido"
    assert execucao["passos"][0]["saida"]["amostra"] is True
    assert execucao["passos"][1]["saida"]["mensagem"] == "Oi Bia"


# --------------------------------------------------------------------------- planilha


def test_planilha_excel_nova_linha_e_linha_alterada():
    arquivo = PASTA_SAIDAS / "planilhas" / "clientes.xlsx"
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    livro = Workbook()
    aba = livro.active
    aba.append(["email", "nome"])
    aba.append(["ana@ex.com", "Ana"])
    livro.save(arquivo)

    base = {"fonte": "excel", "arquivo": "planilhas/clientes.xlsx"}
    nova = _fluxo({**base, "modo": "nova_linha"}, tipo="gatilho_planilha")
    alterada = _fluxo({**base, "modo": "linha_alterada", "chave": "email"}, tipo="gatilho_planilha")
    assert _verificar(nova["id"])["disparos"] == 0
    assert _verificar(alterada["id"])["disparos"] == 0

    livro = load_workbook(arquivo)
    livro.active.append(["bia@ex.com", "Bia"])
    livro.active["B2"] = "Ana Paula"
    livro.save(arquivo)
    assert _verificar(nova["id"])["disparos"] == 1
    assert _mensagens(nova["id"]) == ["Oi Bia"]
    assert _verificar(alterada["id"])["disparos"] == 2
    assert _mensagens(alterada["id"]) == ["Oi Ana Paula", "Oi Bia"]


def test_erro_do_gatilho_fica_registrado_no_estado():
    workflow = _fluxo({"credencial": "nao_existe", "modo": "novo_registro", "tabela": "x"})
    assert _verificar(workflow["id"])["erros"] == 1
    assert "não encontrada" in db.obter_gatilho(workflow["id"])["ultimo_erro"]
    status = {item["workflow_id"]: item for item in gatilhos.listar_status()}
    assert status[workflow["id"]]["resumo"] == "novo registro em x"


def test_prazo_antes_e_depois_com_filtro_dispara_uma_vez_por_data(loja):
    loja("CREATE TABLE faturas (id INTEGER PRIMARY KEY, nome TEXT, vence TEXT, status TEXT)")
    hoje = agora_local()

    def dia(deslocamento: int) -> str:
        return (hoje + timedelta(days=deslocamento)).strftime("%Y-%m-%d")

    loja(
        "INSERT INTO faturas (nome, vence, status) VALUES "
        "('Ana', ?, 'aberto'), ('Bia', ?, 'pago'), ('Caio', ?, 'aberto'), ('Duda', ?, 'aberto')",
        (dia(2), dia(1), dia(-3), dia(-60)),
    )
    base = {
        "credencial": "banco_teste",
        "modo": "prazo",
        "tabela": "faturas",
        "coluna_data": "vence",
        "chave": "id",
        "prazo_unidade": "dias",
        "filtro_coluna": "status",
        "filtro_valor": "aberto",
    }
    a_vencer = _fluxo({**base, "prazo_quando": "antes", "prazo_quantidade": 3})
    vencidas = _fluxo({**base, "prazo_quando": "depois", "prazo_quantidade": 1})
    assert _verificar(a_vencer["id"])["disparos"] == 1  # Ana (Bia já pagou)
    assert _verificar(a_vencer["id"])["disparos"] == 0  # não repete
    assert _verificar(vencidas["id"])["disparos"] == 1  # Caio (Duda venceu há muito)
    assert _mensagens(a_vencer["id"]) == ["Oi Ana"]
    assert _mensagens(vencidas["id"]) == ["Oi Caio"]
    assert _entradas(a_vencer["id"])[0]["data_prazo"] == (hoje + timedelta(days=2)).strftime(
        "%d/%m/%Y"
    )
    # Mudou o vencimento: é uma nova data, dispara de novo.
    loja("UPDATE faturas SET vence = ? WHERE nome = 'Ana'", (dia(1),))
    assert _verificar(a_vencer["id"])["disparos"] == 1


def test_novo_registro_com_filtro(loja):
    workflow = _fluxo(
        {
            "credencial": "banco_teste",
            "modo": "novo_registro",
            "tabela": "clientes",
            "filtro_coluna": "telefone",
            "filtro_valor": "11",
        }
    )
    _verificar(workflow["id"])
    loja("INSERT INTO clientes (nome, telefone) VALUES ('Caio', '11'), ('Duda', '21')")
    assert _verificar(workflow["id"])["disparos"] == 1
    assert _mensagens(workflow["id"]) == ["Oi Caio"]


def test_registro_alterado_com_filtro_so_dispara_no_valor_escolhido(loja):
    loja(
        "INSERT INTO pedidos (cliente_id, status, criado_em, atualizado_em) "
        "VALUES (1, 'pago', ?, ?)",
        (_agora(1), _agora(1)),
    )
    workflow = _fluxo(
        {
            "credencial": "banco_teste",
            "modo": "registro_alterado",
            "tabela": "pedidos",
            "coluna_data": "atualizado_em",
            "chave": "id",
            "coluna_observada": "status",
            "filtro_coluna": "status",
            "filtro_valor": "enviado",
        }
    )
    _verificar(workflow["id"])
    # Pedido novo nasce "pago" e depois vira "enviado": a mudança é vista mesmo fora do filtro.
    loja(
        "INSERT INTO pedidos (cliente_id, status, criado_em, atualizado_em) "
        "VALUES (2, 'pago', ?, ?)",
        (_agora(0.5), _agora(0.5)),
    )
    assert _verificar(workflow["id"])["disparos"] == 0
    loja("UPDATE pedidos SET status = 'enviado', atualizado_em = ? WHERE id = 2", (_agora(0.4),))
    assert _verificar(workflow["id"])["disparos"] == 1
    loja("UPDATE pedidos SET status = 'entregue', atualizado_em = ? WHERE id = 2", (_agora(0.3),))
    assert _verificar(workflow["id"])["disparos"] == 0


def test_prazo_antes_pega_data_sem_horario_que_vence_hoje(loja):
    loja("CREATE TABLE contas (id INTEGER PRIMARY KEY, nome TEXT, vence TEXT)")
    loja(
        "INSERT INTO contas (nome, vence) VALUES ('Ana', ?)", (agora_local().strftime("%Y-%m-%d"),)
    )
    workflow = _fluxo(
        {
            "credencial": "banco_teste",
            "modo": "prazo",
            "tabela": "contas",
            "coluna_data": "vence",
            "chave": "id",
            "prazo_quando": "antes",
            "prazo_quantidade": 0,
            "prazo_unidade": "dias",
        }
    )
    assert _verificar(workflow["id"])["disparos"] == 1


def test_agenda_dispara_para_a_lista_em_lotes_uma_vez_por_periodo(loja):
    loja("ALTER TABLE clientes ADD COLUMN aceita TEXT")
    loja("UPDATE clientes SET aceita = 'sim'")
    loja("INSERT INTO clientes (nome, email, aceita) VALUES ('Caio', 'c@ex.com', 'sim')")
    loja("INSERT INTO clientes (nome, email, aceita) VALUES ('Duda', 'd@ex.com', 'nao')")
    workflow = _fluxo(
        {
            "credencial": "banco_teste",
            "modo": "agenda",
            "tabela": "clientes",
            "chave": "id",
            "expressao_cron": "0 9 5 * *",
            "filtro_coluna": "aceita",
            "filtro_valor": "sim",
            "limite": 2,
        }
    )
    assert _verificar(workflow["id"])["disparos"] == 0  # só agenda o próximo dia 5
    assert db.obter_gatilho(workflow["id"])["cursor"]["proxima"]
    assert _verificar(workflow["id"])["disparos"] == 0  # ainda não chegou a hora
    # Chegou a hora: simula o horário vencido.
    db.salvar_cursor_gatilho(workflow["id"], {"proxima": "2020-01-05T12:00:00+00:00"})
    assert _verificar(workflow["id"])["disparos"] == 2  # 1º lote (limite 2)
    assert _verificar(workflow["id"])["disparos"] == 1  # resto da lista
    assert _verificar(workflow["id"])["disparos"] == 0  # período encerrado
    assert _mensagens(workflow["id"]) == ["Oi Ana", "Oi Bia", "Oi Caio"]  # Duda não aceitou
    cursor = db.obter_gatilho(workflow["id"])["cursor"]
    assert cursor["pendente"] is False and cursor["proxima"] > "2026"
