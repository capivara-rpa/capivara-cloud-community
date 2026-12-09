"""Motor de intenção: frases reais → modelo certo, canal certo e prazo preenchido."""

from __future__ import annotations

import pytest

from app import db, intencao

FRASES = [
    (
        "quero mandar um whatsapp pro cliente quando a fatura estiver vencida há 5 dias",
        "inadimplencia",
        "whatsapp",
        {"dias": 5},
    ),
    (
        "lembrar o cliente por e-mail 3 dias antes do boleto vencer",
        "conta-a-vencer",
        "email",
        {"dias": 3},
    ),
    (
        "avisar no teams quando um chamado ficar 4 horas sem resposta",
        "chamado-sem-resposta",
        "teams",
        {"quantidade": 4},
    ),
    (
        "mandar o código de rastreio por email quando o pedido for enviado",
        "pedido-enviado",
        "email",
        {},
    ),
    (
        "lembrar o paciente um dia antes da consulta pelo whatsapp",
        "lembrete-horario",
        "whatsapp",
        {"horas": 24},
    ),
    ("dar boas vindas quando um cliente novo se cadastrar", "novo-cliente", None, {}),
    ("confirmar a compra por whatsapp quando entrar um pedido novo", "nova-compra", "whatsapp", {}),
    ("cliente que não compra há 3 meses receber um cupom", "sem-comprar", None, {"meses": 3}),
    (
        "gerar pix e mandar o código para o cliente quando o pedido for criado",
        "cobranca-pix",
        None,
        {},
    ),
    ("pedir avaliação 7 dias depois da entrega", "avaliacao-pos-entrega", None, {"dias": 7}),
    ("carrinho abandonado lembrar o cliente no zap", "carrinho-abandonado", "whatsapp", {}),
    ("avisar o comercial no slack quando chegar um lead novo", "novo-lead-equipe", "slack", {}),
    ("quando o exame ficar pronto avisar o paciente", "exame-pronto", None, {}),
    ("avisar o responsável quando o aluno faltar", "falta-aluno", None, {}),
    ("enviar a nota fiscal para o cliente quando for emitida", "nota-fiscal-emitida", None, {}),
    ("copiar cada linha nova da planilha para o banco de dados", "planilha-para-banco", None, {}),
    (
        "quando entrar registro novo no banco adicionar na planilha do google",
        "banco-para-planilha",
        None,
        {},
    ),
    ("avisar o TI no teams quando der erro no sistema", "erro-sistema", "teams", {}),
    (
        "lembrar o inquilino do aluguel 5 dias antes do vencimento",
        "aluguel-vencendo",
        None,
        {"quantidade": 5},
    ),
    (
        "mandar pesquisa de satisfação quando o chamado for resolvido",
        "chamado-resolvido-nps",
        None,
        {},
    ),
    (
        "avisar o colaborador 30 dias antes do ASO vencer",
        "documento-vencendo",
        None,
        {"quantidade": 30},
    ),
    ("confirmar a inscrição no evento por email", "inscricao-evento", "email", {}),
    (
        "lembrete da entrevista para o candidato no dia anterior",
        "entrevista-lembrete",
        None,
        {"quantidade": 24},
    ),
    (
        "avisar o financeiro no teams quando o pagamento for recebido",
        "pagamento-recebido-equipe",
        "teams",
        {},
    ),
    ("cobrança vence hoje mandar whatsapp", "cobranca-vence-hoje", "whatsapp", {"quantidade": 0}),
    ("produto esgotou avisar compras no slack", "estoque-esgotado", "slack", {}),
    ("quando o pedido ficar pronto para retirada avisar o cliente", "pedido-retirada", None, {}),
    (
        "admissão de funcionário nova linha na planilha boas vindas e avisar TI",
        "admissao",
        None,
        {},
    ),
    ("lembrar a revisão do carro 10 dias antes", "revisao-veiculo", None, {"quantidade": 10}),
    ("pedido sem pagamento há 2 horas mandar lembrete", "pedido-nao-pago", None, {"horas": 2}),
    (
        "orçamento sem resposta há 3 dias fazer follow up",
        "orcamento-sem-resposta",
        None,
        {"quantidade": 3},
    ),
    ("avisar quando o pedido for cancelado", "pedido-cancelado", None, {}),
]

FRASES_NOVAS = [
    ("cobrar quem está devendo há uma semana pelo zap", "inadimplencia", "whatsapp", {"dias": 7}),
    (
        "mandar email avisando que a mensalidade vai vencer em 2 dias",
        "conta-a-vencer",
        "email",
        {"dias": 2},
    ),
    (
        "quando o ticket for aberto com prioridade alta chamar o suporte no teams",
        "chamado-urgente",
        "teams",
        {},
    ),
    (
        "assim que despachar a encomenda mandar o rastreio no whatsapp",
        "pedido-enviado",
        "whatsapp",
        {},
    ),
    ("na véspera do horário marcado lembrar o cliente", "lembrete-horario", None, {"horas": 24}),
    ("quando alguém comprar mandar email de confirmação", "nova-compra", "email", {}),
    ("recuperar clientes sumidos que não compram faz 6 meses", "sem-comprar", None, {"meses": 6}),
    ("quando o pagamento cair confirmar para o cliente", "pagamento-confirmado", None, {}),
    ("lembrar da vacina do pet uma semana antes", "vacina-proxima-dose", None, {"quantidade": 7}),
    ("matrícula nova mandar boas vindas no whatsapp", "matricula-confirmada", "whatsapp", {}),
    ("visita ao apartamento agendada confirmar com o interessado", "visita-confirmada", None, {}),
    ("entrega atrasou avisar o cliente", "entrega-atrasada", None, {}),
    ("férias aprovadas avisar o funcionário", "ferias-aprovadas", None, {}),
    ("candidato se inscreveu na vaga confirmar recebimento", "candidato-inscrito", None, {}),
    (
        "lembrar participantes do workshop no dia anterior",
        "lembrete-evento",
        None,
        {"quantidade": 24},
    ),
    ("avaliação com uma estrela avisar a equipe no slack", "avaliacao-negativa", "slack", {}),
    (
        "pedido parado na separação faz 2 dias alertar a operação",
        "pedido-parado",
        None,
        {"quantidade": 2},
    ),
    (
        "orçamento vai expirar em 2 dias lembrar o cliente",
        "orcamento-vencendo",
        None,
        {"quantidade": 2},
    ),
    ("certificado do curso emitido mandar link pro aluno", "certificado-disponivel", None, {}),
    ("reembolso feito avisar o cliente por email", "reembolso-processado", "email", {}),
]


@pytest.mark.parametrize("frase,situacao,canal,preenchimento", FRASES + FRASES_NOVAS)
def test_frase_vira_o_modelo_certo(frase, situacao, canal, preenchimento):
    resultado = intencao.sugerir(frase)
    melhor = resultado["sugestoes"][0]
    assert melhor["situacao"] == situacao, [s["situacao"] for s in resultado["sugestoes"]]
    if canal:
        assert melhor["recomendado"].endswith(f"-{canal}")
    for chave, valor in preenchimento.items():
        assert melhor["preenchimento"].get(chave) == valor


def test_extrai_canal_prazo_status_e_publico():
    dados = intencao.extrair("avisar a equipe no Slack quando o status virar enviado há 2 horas")
    assert dados["canal"] == "slack" and dados["publico"] == "equipe"
    assert dados["prazo"] == {"quantidade": 2, "unidade": "horas", "quando": "depois"}
    assert dados["status"] == "enviado"
    assert intencao.extrair("quando a fatura estiver vencida")["status"] is None
    preenchido = intencao.sugerir("avisar quando o status do exame virar liberado")
    assert preenchido["sugestoes"][0]["situacao"] == "exame-pronto"
    assert preenchido["sugestoes"][0]["preenchimento"] == {"status_alvo": "liberado"}
    assert intencao.extrair("lembrar uma semana antes")["prazo"] == {
        "quantidade": 1,
        "unidade": "semanas",
        "quando": "antes",
    }


@pytest.mark.parametrize(
    "frase,modelo,preenchimento",
    [
        (
            "todo dia 5 quero enviar informativos por email",
            "informativo-mensal-email",
            {"dia_mes": 5},
        ),
        (
            "toda segunda às 8h mandar as ofertas da semana no whatsapp",
            "informativo-semanal-whatsapp",
            {"dia_semana": "seg", "hora": "08:00"},
        ),
        (
            "mandar a newsletter dia 10 de cada mês às 14:30",
            "informativo-mensal-email",
            {"dia_mes": 10, "hora": "14:30"},
        ),
    ],
)
def test_entende_envio_agendado(frase, modelo, preenchimento):
    melhor = intencao.sugerir(frase)["sugestoes"][0]
    assert melhor["recomendado"] == modelo
    assert melhor["preenchimento"] == preenchimento


def test_horario_nao_vira_prazo():
    dados = intencao.extrair("toda sexta às 9h avisar a equipe")
    assert dados["prazo"] is None and dados["agenda"]["hora"] == "09:00"


def test_admite_quando_nao_entende():
    for frase in ("fazer backup do servidor toda noite", "oi", "relatório de vendas do mês"):
        assert intencao.sugerir(frase)["confianca"] == "baixa", frase


def test_api_registra_a_descricao(cliente):
    resposta = cliente.post("/api/intencao", json={"texto": "cobrar fatura vencida no zap"})
    assert resposta.status_code == 200
    assert resposta.json()["sugestoes"][0]["recomendado"] == "inadimplencia-whatsapp"
    cliente.post("/api/intencao", json={"texto": "fazer backup do servidor"})
    baixas = cliente.get("/api/intencoes", params={"confianca": "baixa"}).json()
    assert any(item["texto"] == "fazer backup do servidor" for item in baixas)
    assert db.listar_intencoes(1)[0]["texto"] == "fazer backup do servidor"


def test_vocabulario_cobre_todos_os_modelos():
    from app import modelos_prontos
    from app.intencao_frases import FRASES

    situacoes = {modelo["situacao"] for modelo in modelos_prontos.MODELOS}
    assert set(FRASES) == situacoes
    assert all(len(frases) >= 7 for frases in FRASES.values())
    assert sum(len(frases) for frases in FRASES.values()) >= 490


def test_acerto_em_frases_nunca_vistas():
    """Deixa-um-de-fora: cada frase é testada com um índice que não a contém."""
    from app.intencao_frases import FRASES

    total = primeiro = entre_tres = 0
    for situacao, frases in FRASES.items():
        for frase in frases:
            indice = intencao.construir_indice(excluir=(situacao, frase))
            ids = [s["situacao"] for s in intencao.sugerir(frase, indice=indice)["sugestoes"]]
            total += 1
            primeiro += bool(ids) and ids[0] == situacao
            entre_tres += situacao in ids
    # Era 83,6% / 95,3% só com as frases escritas; as variações levaram a 89,6% / 97,8%.
    assert primeiro / total >= 0.88, f"top-1 caiu para {primeiro / total:.1%}"
    assert entre_tres / total >= 0.97, f"top-3 caiu para {entre_tres / total:.1%}"


def test_sentido_da_copia_entre_planilha_e_banco():
    assert intencao.sugerir("copiar da planilha para o banco")["sugestoes"][0]["situacao"] == (
        "planilha-para-banco"
    )
    assert intencao.sugerir("copiar do banco para a planilha")["sugestoes"][0]["situacao"] == (
        "banco-para-planilha"
    )


def test_variacoes_somam_mais_de_dez_mil_frases_sem_repetir():
    from app import modelos_prontos
    from app.intencao_variacoes import POR_SITUACAO, gerar_frases

    geradas = gerar_frases()
    assert set(geradas) == {modelo["situacao"] for modelo in modelos_prontos.MODELOS}
    assert all(len(frases) == POR_SITUACAO for frases in geradas.values())
    todas = [frase for frases in geradas.values() for frase in frases]
    assert len(todas) >= 10_000
    assert len(set(todas)) == len(todas)


def test_frases_geradas_voltam_para_o_proprio_modelo():
    from app.intencao_variacoes import gerar_frases

    total = certos = 0
    for situacao, frases in gerar_frases().items():
        for frase in frases[::10]:
            ids = [s["situacao"] for s in intencao.sugerir(frase)["sugestoes"]]
            total += 1
            certos += bool(ids) and ids[0] == situacao
    assert certos / total >= 0.92, f"só {certos / total:.1%} das frases geradas voltam"


def test_acerto_com_um_gatilho_nunca_visto():
    """Tira do índice todas as frases de um gatilho e pergunta com uma delas."""
    from app.intencao_variacoes import VARIACOES, gerar_frases

    geradas = gerar_frases()
    total = primeiro = entre_tres = 0
    for situacao, (gatilhos, _acoes) in VARIACOES.items():
        for gatilho in gatilhos[::2]:
            fora = frozenset(frase for frase in geradas[situacao] if gatilho in frase)
            indice = intencao.construir_indice(excluir_variacoes=fora)
            ids = [s["situacao"] for s in intencao.sugerir(min(fora), indice=indice)["sugestoes"]]
            total += 1
            primeiro += bool(ids) and ids[0] == situacao
            entre_tres += situacao in ids
    assert primeiro / total >= 0.80, f"top-1 caiu para {primeiro / total:.1%}"
    assert entre_tres / total >= 0.93, f"top-3 caiu para {entre_tres / total:.1%}"
