"""Modelos prontos (templates): o usuário preenche parâmetros e ganha um fluxo funcionando.

Cada modelo parte de um gatilho de dados (banco ou planilha) e faz uma ação: avisar o
cliente por e-mail ou WhatsApp, gerar um PIX, sincronizar planilha e banco. O fluxo nasce
**pausado**: a pessoa revisa, testa com "Rodar" (usa o registro mais recente como amostra)
e ativa quando estiver tudo certo.

Organização:

- ``_SITUACOES``: situações com duas versões (e-mail e WhatsApp);
- ``_UNICOS``: modelos com um canal só (admissão, planilha → banco, banco → planilha).
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from . import db
from .config import PASTA_DADOS
from .exemplos import _no

_COLUNA = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CABECALHO_PROIBIDO = re.compile(r"[{}.\n]")

BANCO_EXEMPLO = "bancos/loja-exemplo.db"
CREDENCIAL_EXEMPLO = "banco_loja_exemplo"

AREAS = [
    "Vendas e e-commerce",
    "Marketing e comunicação",
    "Financeiro",
    "Atendimento",
    "Saúde e serviços",
    "Educação",
    "Imobiliário",
    "Logística",
    "RH e pessoas",
    "Eventos",
    "Operação e dados",
]

CLIENTE = "passos.2.registro"  # onde fica o cliente quando o fluxo busca na outra tabela


def _p(nome: str, rotulo: str, tipo: str = "text", **extra: Any) -> dict[str, Any]:
    return {
        "nome": nome,
        "rotulo": rotulo,
        "tipo": tipo,
        "padrao": extra.get("padrao", ""),
        "ajuda": extra.get("ajuda", ""),
        "obrigatorio": extra.get("obrigatorio", True),
        "grupo": extra.get("grupo", "Mensagem"),
        "credencial_tipo": extra.get("credencial_tipo", ""),
        "coluna": extra.get("coluna", False),
        "cabecalho": extra.get("cabecalho", False),
        # Dicas para a tela sugerir nomes reais do banco (lista de tabelas ou de colunas).
        "lista": extra.get("lista", ""),
        "tabela_param": extra.get("tabela_param", ""),
    }


# --------------------------------------------------------------------------- parâmetros


def _cred(nome: str, rotulo: str, tipo: str, ajuda: str, grupo: str = "Mensagem") -> dict:
    return _p(nome, rotulo, "credencial", credencial_tipo=tipo, ajuda=ajuda, grupo=grupo)


_CRED_BANCO = _cred(
    "credencial_banco",
    "Conexão do banco",
    "banco",
    "Credencial do tipo banco (PostgreSQL, MySQL, SQL Server ou SQLite).",
    grupo="Banco de dados",
)


def _col(
    nome: str, rotulo: str, padrao: str, ajuda: str = "", tabela: str = "tabela_clientes"
) -> dict[str, Any]:
    return _p(
        nome,
        rotulo,
        padrao=padrao,
        ajuda=ajuda,
        grupo="Banco de dados",
        coluna=True,
        lista="colunas",
        tabela_param=tabela,
    )


def _tab(nome: str, rotulo: str, padrao: str) -> dict[str, Any]:
    return _p(nome, rotulo, padrao=padrao, grupo="Banco de dados", coluna=True, lista="tabelas")


def _valor(nome: str, rotulo: str, padrao: str, ajuda: str = "") -> dict[str, Any]:
    return _p(nome, rotulo, padrao=padrao, ajuda=ajuda, grupo="Regra")


def _numero(nome: str, rotulo: str, padrao: float, ajuda: str = "") -> dict[str, Any]:
    return _p(nome, rotulo, "number", padrao=padrao, ajuda=ajuda, grupo="Regra")


_JANELA = _p(
    "janela_envio",
    "Enviar só entre",
    padrao="09:00-18:00",
    grupo="Regra",
    obrigatorio=False,
    ajuda="Evita mensagem de madrugada. Vazio = qualquer hora.",
)

_CLIENTES = [
    _tab("tabela_clientes", "Tabela de clientes", "clientes"),
    _col("coluna_id_cliente", "Id do cliente", "id"),
    _col("coluna_nome", "Coluna do nome", "nome"),
]
_PEDIDOS = [
    _tab("tabela_pedidos", "Tabela de pedidos", "pedidos"),
    _col("coluna_id_pedido", "Id do pedido", "id", tabela="tabela_pedidos"),
    _col(
        "coluna_cliente_pedido",
        "Cliente no pedido",
        "cliente_id",
        "Coluna que liga ao cliente.",
        tabela="tabela_pedidos",
    ),
]
_COBRANCAS = [
    _tab("tabela_cobrancas", "Tabela de cobranças", "cobrancas"),
    _col("coluna_id_cobranca", "Id da cobrança", "id", tabela="tabela_cobrancas"),
    _col(
        "coluna_cliente_cobranca",
        "Cliente na cobrança",
        "cliente_id",
        "Coluna que liga ao cliente.",
        tabela="tabela_cobrancas",
    ),
    _col("coluna_vencimento", "Coluna do vencimento", "vencimento", tabela="tabela_cobrancas"),
    _col("coluna_valor_cobranca", "Coluna do valor", "valor", tabela="tabela_cobrancas"),
    _col("coluna_status_cobranca", "Coluna do status", "status", tabela="tabela_cobrancas"),
]
_LOJA = _p("nome_loja", "Nome da empresa", padrao="Minha Loja")


def _contato_email(tabela: str = "tabela_clientes") -> list[dict[str, Any]]:
    return [
        _col("coluna_email", "Coluna do e-mail", "email", tabela=tabela),
        _cred(
            "credencial_email",
            "Conta de e-mail (SMTP)",
            "smtp",
            "Credencial do tipo smtp com host, usuário, senha e remetente.",
        ),
    ]


def _contato_whats(tabela: str = "tabela_clientes") -> list[dict[str, Any]]:
    return [
        _col("coluna_telefone", "Coluna do telefone", "telefone", "Com DDD.", tabela=tabela),
        _cred(
            "credencial_whatsapp",
            "Conta WhatsApp (API oficial)",
            "whatsapp",
            "Token e Phone Number ID da WhatsApp Cloud API (Meta).",
        ),
    ]


def _template_whats(nome: str) -> list[dict[str, Any]]:
    return [
        _p(
            "template_whatsapp",
            "Nome do template aprovado",
            padrao=nome,
            ajuda="Crie no WhatsApp Manager com o texto sugerido abaixo.",
        ),
        _p("idioma_whatsapp", "Idioma do template", padrao="pt_BR"),
    ]


def _mensagem_email(assunto: str, corpo: str) -> list[dict[str, Any]]:
    return [
        _p("assunto", "Assunto", padrao=assunto),
        _p("mensagem", "Mensagem", "textarea", padrao=corpo, ajuda="Aceita {{ variáveis }}."),
    ]


# --------------------------------------------------------------------------- nós


def _e(coluna: str, base: str = "entrada") -> str:
    return "{{ " + f"{base}.{coluna}" + " }}"


def _passo(tipo: str, nome: str, icone: str, config: dict[str, Any]) -> dict[str, Any]:
    return {"tipo": tipo, "nome": nome, "icone": icone, "config": config}


def _gatilho(config: dict[str, Any], nome: str) -> dict[str, Any]:
    return _passo("gatilho_banco", nome, "⛁", config)


def _gatilho_config(p: dict[str, Any], **campos: Any) -> dict[str, Any]:
    config = {
        "credencial": p["credencial_banco"],
        "ignorar_sem": "",
        "processar_existentes": False,
        "intervalo_minutos": 5,
        "janela_envio": "",
        "limite": 50,
    }
    config.update(campos)
    return config


def _buscar_cliente(p: dict[str, Any], coluna_ligacao: str, exigir: str) -> dict[str, Any]:
    return _passo(
        "banco_dados",
        "Buscar cliente",
        "⛁",
        {
            "acao": "buscar_registro",
            "credencial": p["credencial_banco"],
            "tabela": p["tabela_clientes"],
            "coluna": p["coluna_id_cliente"],
            "valor": _e(coluna_ligacao),
            "parar_se_vazio": exigir,
        },
    )


def _email(p: dict[str, Any], para: str, nome: str) -> dict[str, Any]:
    return _passo(
        "email",
        nome,
        "✉",
        {
            "acao": "enviar",
            "credencial": p["credencial_email"],
            "para": para,
            "assunto": p["assunto"],
            "corpo": p["mensagem"],
            "html": "não",
        },
    )


def _whatsapp(p: dict[str, Any], para: str, variaveis: list[str], nome: str) -> dict[str, Any]:
    return _passo(
        "whatsapp",
        nome,
        "W",
        {
            "acao": "template",
            "credencial": p["credencial_whatsapp"],
            "para": para,
            "normalizar_br": True,
            "template": p["template_whatsapp"],
            "idioma": p["idioma_whatsapp"],
            "parametros": "\n".join(variaveis),
        },
    )


def _enviar(
    p: dict[str, Any], canal: str, base: str, variaveis: list[str], nome: str
) -> dict[str, Any]:
    """Último passo: e-mail ou WhatsApp para o contato que está em ``base``."""
    if canal == "email":
        return _email(p, _e(p["coluna_email"], base), f"{nome} por e-mail")
    return _whatsapp(p, _e(p["coluna_telefone"], base), variaveis, f"{nome} no WhatsApp")


def _contato(p: dict[str, Any], canal: str) -> str:
    return p["coluna_email"] if canal == "email" else p["coluna_telefone"]


def _grafo(passos: list[dict[str, Any]]) -> dict[str, Any]:
    dados = {}
    total = len(passos)
    for indice, passo in enumerate(passos, start=1):
        gatilho = indice == 1
        dados[str(indice)] = _no(
            indice,
            passo["tipo"],
            passo["nome"],
            passo["config"],
            120 + (indice - 1) * 340,
            220,
            categoria="gatilho" if gatilho else "acao",
            icone=passo["icone"],
            entradas=0 if gatilho else 1,
            saidas=0 if indice == total else passo.get("saidas", 1),
            conexoes_entrada=[] if gatilho else [(str(indice - 1), "input_1")],
            conexoes_saida=[] if indice == total else [(str(indice + 1), "output_1")],
        )
    return {"drawflow": {"Home": {"data": dados}}}


# --------------------------------------------------------------------------- montadores


def _novo_cliente(p: dict[str, Any], canal: str) -> dict[str, Any]:
    gatilho = _gatilho(
        _gatilho_config(
            p,
            modo="novo_registro",
            tabela=p["tabela_clientes"],
            coluna_controle=p["coluna_id_cliente"],
            ignorar_sem=_contato(p, canal),
        ),
        "Novo cliente",
    )
    envio = _enviar(
        p, canal, "entrada", [_e(p["coluna_nome"]), p.get("nome_loja", "")], "Boas-vindas"
    )
    return _grafo([gatilho, envio])


def _nova_compra(p: dict[str, Any], canal: str) -> dict[str, Any]:
    gatilho = _gatilho(
        _gatilho_config(
            p,
            modo="novo_registro",
            tabela=p["tabela_pedidos"],
            coluna_controle=p["coluna_id_pedido"],
        ),
        "Nova compra",
    )
    variaveis = [_e(p["coluna_nome"], CLIENTE), _e(p["coluna_id_pedido"]), p.get("nome_loja", "")]
    return _grafo(
        [
            gatilho,
            _buscar_cliente(p, p["coluna_cliente_pedido"], _contato(p, canal)),
            _enviar(p, canal, CLIENTE, variaveis, "Confirmação"),
        ]
    )


def _sem_comprar(p: dict[str, Any], canal: str) -> dict[str, Any]:
    meses = max(1, int(float(p["meses"])))
    gatilho = _gatilho(
        _gatilho_config(
            p,
            modo="sem_atividade",
            tabela=p["tabela_pedidos"],
            coluna_referencia=p["coluna_cliente_pedido"],
            coluna_data=p["coluna_data_pedido"],
            dias_sem_atividade=meses * 30,
            tabela_detalhes=p["tabela_clientes"],
            coluna_detalhes=p["coluna_id_cliente"],
            ignorar_sem=_contato(p, canal),
            intervalo_minutos=60,
            janela_envio=p["janela_envio"],
        ),
        f"{meses} meses sem comprar",
    )
    variaveis = [_e(p["coluna_nome"]), p.get("nome_loja", ""), p.get("cupom", "")]
    return _grafo([gatilho, _enviar(p, canal, "entrada", variaveis, "Convite para voltar")])


def _atualizacao_pedido(p: dict[str, Any], canal: str) -> dict[str, Any]:
    gatilho = _gatilho(
        _gatilho_config(
            p,
            modo="registro_alterado",
            tabela=p["tabela_pedidos"],
            coluna_data=p["coluna_atualizado"],
            chave=p["coluna_id_pedido"],
            coluna_observada=p["coluna_status"],
        ),
        "Status do pedido mudou",
    )
    variaveis = [
        _e(p["coluna_nome"], CLIENTE),
        _e(p["coluna_id_pedido"]),
        _e(p["coluna_status"]),
    ]
    return _grafo(
        [
            gatilho,
            _buscar_cliente(p, p["coluna_cliente_pedido"], _contato(p, canal)),
            _enviar(p, canal, CLIENTE, variaveis, "Aviso"),
        ]
    )


def _prazo(p: dict[str, Any], tabela: str, chave: str, coluna_data: str, **campos: Any) -> dict:
    return _gatilho_config(
        p, modo="prazo", tabela=tabela, chave=chave, coluna_data=coluna_data, **campos
    )


def _pedido_nao_pago(p: dict[str, Any], canal: str) -> dict[str, Any]:
    horas = max(1, int(float(p["horas"])))
    gatilho = _gatilho(
        _prazo(
            p,
            p["tabela_pedidos"],
            p["coluna_id_pedido"],
            p["coluna_data_pedido"],
            prazo_quando="depois",
            prazo_quantidade=horas,
            prazo_unidade="horas",
            filtro_coluna=p["coluna_status"],
            filtro_valor=p["status_pendente"],
            intervalo_minutos=15,
            janela_envio=p["janela_envio"],
        ),
        f"Pedido sem pagamento há {horas}h",
    )
    variaveis = [_e(p["coluna_nome"], CLIENTE), _e(p["coluna_id_pedido"]), p["link_pagamento"]]
    return _grafo(
        [
            gatilho,
            _buscar_cliente(p, p["coluna_cliente_pedido"], _contato(p, canal)),
            _enviar(p, canal, CLIENTE, variaveis, "Lembrete de pagamento"),
        ]
    )


def _cobranca_pix(p: dict[str, Any], canal: str) -> dict[str, Any]:
    gatilho = _gatilho(
        _gatilho_config(
            p,
            modo="novo_registro",
            tabela=p["tabela_pedidos"],
            coluna_controle=p["coluna_id_pedido"],
            filtro_coluna=p["coluna_status"],
            filtro_valor=p["status_pendente"],
        ),
        "Novo pedido a pagar",
    )
    pix = _passo(
        "pushinpay",
        "Gerar PIX",
        "₱",
        {
            "acao": "criar_cobranca_pix",
            "credencial": p["credencial_pushinpay"],
            "valor": _e(p["coluna_valor_pedido"]),
            "descricao": f"Pedido {_e(p['coluna_id_pedido'])}",
        },
    )
    variaveis = [
        _e(p["coluna_nome"], CLIENTE),
        _e(p["coluna_id_pedido"]),
        _e(p["coluna_valor_pedido"]),
        "{{ passos.3.json.qr_code }}",
    ]
    return _grafo(
        [
            gatilho,
            _buscar_cliente(p, p["coluna_cliente_pedido"], _contato(p, canal)),
            pix,
            _enviar(p, canal, CLIENTE, variaveis, "Código PIX"),
        ]
    )


def _avaliacao(p: dict[str, Any], canal: str) -> dict[str, Any]:
    dias = max(1, int(float(p["dias"])))
    gatilho = _gatilho(
        _prazo(
            p,
            p["tabela_pedidos"],
            p["coluna_id_pedido"],
            p["coluna_atualizado"],
            prazo_quando="depois",
            prazo_quantidade=dias,
            prazo_unidade="dias",
            filtro_coluna=p["coluna_status"],
            filtro_valor=p["status_entregue"],
            intervalo_minutos=60,
            janela_envio=p["janela_envio"],
        ),
        f"Entregue há {dias} dias",
    )
    variaveis = [_e(p["coluna_nome"], CLIENTE), _e(p["coluna_id_pedido"]), p["link_avaliacao"]]
    return _grafo(
        [
            gatilho,
            _buscar_cliente(p, p["coluna_cliente_pedido"], _contato(p, canal)),
            _enviar(p, canal, CLIENTE, variaveis, "Pedido de avaliação"),
        ]
    )


def _cobranca_gatilho(p: dict[str, Any], quando: str, dias: int, nome: str) -> dict[str, Any]:
    return _gatilho(
        _prazo(
            p,
            p["tabela_cobrancas"],
            p["coluna_id_cobranca"],
            p["coluna_vencimento"],
            prazo_quando=quando,
            prazo_quantidade=dias,
            prazo_unidade="dias",
            filtro_coluna=p["coluna_status_cobranca"],
            filtro_valor=p["status_aberto"],
            intervalo_minutos=60,
            janela_envio=p["janela_envio"],
        ),
        nome,
    )


def _conta_a_vencer(p: dict[str, Any], canal: str) -> dict[str, Any]:
    dias = max(0, int(float(p["dias"])))
    variaveis = [
        _e(p["coluna_nome"], CLIENTE),
        _e(p["coluna_valor_cobranca"]),
        "{{ entrada.data_prazo }}",
        p["link_pagamento"],
    ]
    return _grafo(
        [
            _cobranca_gatilho(p, "antes", dias, f"Vence em até {dias} dias"),
            _buscar_cliente(p, p["coluna_cliente_cobranca"], _contato(p, canal)),
            _enviar(p, canal, CLIENTE, variaveis, "Lembrete de vencimento"),
        ]
    )


def _inadimplencia(p: dict[str, Any], canal: str) -> dict[str, Any]:
    dias = max(1, int(float(p["dias"])))
    variaveis = [
        _e(p["coluna_nome"], CLIENTE),
        _e(p["coluna_valor_cobranca"]),
        "{{ entrada.data_prazo }}",
        p["link_pagamento"],
    ]
    return _grafo(
        [
            _cobranca_gatilho(p, "depois", dias, f"Vencida há {dias} dia(s)"),
            _buscar_cliente(p, p["coluna_cliente_cobranca"], _contato(p, canal)),
            _enviar(p, canal, CLIENTE, variaveis, "Aviso de atraso"),
        ]
    )


def _chamado(p: dict[str, Any], canal: str) -> dict[str, Any]:
    gatilho = _gatilho(
        _gatilho_config(
            p,
            modo="novo_registro",
            tabela=p["tabela_chamados"],
            coluna_controle=p["coluna_id_chamado"],
            ignorar_sem=_contato(p, canal),
        ),
        "Chamado aberto",
    )
    variaveis = [_e(p["coluna_nome"]), _e(p["coluna_id_chamado"]), _e(p["coluna_assunto"])]
    return _grafo([gatilho, _enviar(p, canal, "entrada", variaveis, "Confirmação do chamado")])


def _lembrete_horario(p: dict[str, Any], canal: str) -> dict[str, Any]:
    horas = max(1, int(float(p["horas"])))
    gatilho = _gatilho(
        _prazo(
            p,
            p["tabela_reservas"],
            p["coluna_id_reserva"],
            p["coluna_data_reserva"],
            prazo_quando="antes",
            prazo_quantidade=horas,
            prazo_unidade="horas",
            ignorar_sem=_contato(p, canal),
            intervalo_minutos=15,
            janela_envio=p["janela_envio"],
        ),
        f"Horário nas próximas {horas}h",
    )
    variaveis = [_e(p["coluna_nome"]), "{{ entrada.data_prazo }}", p.get("nome_loja", "")]
    return _grafo([gatilho, _enviar(p, canal, "entrada", variaveis, "Lembrete do horário")])


def _gatilho_planilha(p: dict[str, Any], nome: str) -> dict[str, Any]:
    return _passo(
        "gatilho_planilha",
        nome,
        "▦",
        {
            "fonte": "google_sheets",
            "credencial": p["credencial_google"],
            "spreadsheet_id": p["spreadsheet_id"],
            "range": p["intervalo_planilha"],
            "modo": "nova_linha",
            "ignorar_sem": "",
            "processar_existentes": False,
            "intervalo_minutos": 5,
            "janela_envio": "",
            "limite": 50,
        },
    )


def _admissao(p: dict[str, Any], _canal: str) -> dict[str, Any]:
    email = _email(p, _e(p["cabecalho_email"]), "Boas-vindas ao colaborador")
    teams = _passo(
        "teams",
        "Avisar o TI no Teams",
        "T",
        {
            "credencial": "",
            "webhook_url": p["webhook_teams"],
            "titulo": "Nova admissão",
            "texto": p["mensagem_ti"],
        },
    )
    return _grafo([_gatilho_planilha(p, "Nova linha de admissão"), email, teams])


def _mapeamento(texto: str) -> list[tuple[str, str]]:
    """``coluna_do_banco = Cabeçalho da planilha`` (uma por linha)."""
    pares = []
    for numero, linha in enumerate(str(texto or "").splitlines(), start=1):
        if not linha.strip():
            continue
        if "=" not in linha:
            raise ValueError(f"Mapeamento, linha {numero}: use coluna_do_banco = Cabeçalho.")
        coluna, cabecalho = (parte.strip() for parte in linha.split("=", 1))
        if not _COLUNA.match(coluna):
            raise ValueError(f"Mapeamento, linha {numero}: coluna '{coluna}' inválida.")
        if not cabecalho or _CABECALHO_PROIBIDO.search(cabecalho):
            raise ValueError(f"Mapeamento, linha {numero}: cabeçalho '{cabecalho}' inválido.")
        pares.append((coluna, cabecalho))
    if not pares:
        raise ValueError("Informe ao menos uma linha no mapeamento.")
    return pares


def _planilha_para_banco(p: dict[str, Any], _canal: str) -> dict[str, Any]:
    pares = _mapeamento(p["mapeamento"])
    colunas = ", ".join(coluna for coluna, _ in pares)
    marcas = ", ".join("?" for _ in pares)
    gravar = _passo(
        "banco_dados",
        "Gravar no banco",
        "⛁",
        {
            "acao": "executar",
            "credencial": p["credencial_banco"],
            "sql": f"INSERT INTO {p['tabela_destino']} ({colunas}) VALUES ({marcas})",
            "parametros": [_e(cabecalho) for _, cabecalho in pares],
        },
    )
    return _grafo([_gatilho_planilha(p, "Nova linha na planilha"), gravar])


def _banco_para_planilha(p: dict[str, Any], _canal: str) -> dict[str, Any]:
    colunas = [parte.strip() for parte in str(p["colunas_copiar"]).split(",") if parte.strip()]
    invalidas = [coluna for coluna in colunas if not _COLUNA.match(coluna)]
    if not colunas or invalidas:
        raise ValueError("Colunas a copiar: nomes separados por vírgula (ex.: id, nome, email).")
    gatilho = _gatilho(
        _gatilho_config(
            p,
            modo="novo_registro",
            tabela=p["tabela_origem"],
            coluna_controle=p["coluna_controle"],
        ),
        "Novo registro no banco",
    )
    sheets = _passo(
        "google_sheets",
        "Adicionar linha na planilha",
        "G",
        {
            "credencial": p["credencial_google"],
            "spreadsheet_id": p["spreadsheet_id"],
            "range": p["intervalo_planilha"],
            "acao": "append",
            "valores": [[_e(coluna) for coluna in colunas]],
        },
    )
    return _grafo([gatilho, sheets])


# --------------------------------------------------------------------------- régua de cobrança


def _grafo_com_ramos(
    passos: list[dict[str, Any]],
    ligacoes: list[tuple[int, int, int]],
    ramo: set[int],
    por_linha: int = 5,
) -> dict[str, Any]:
    """Grafo com desvios: ``ligacoes`` = (origem, saída, destino), nós numerados a partir de 1.

    O caminho principal é distribuído em linhas de ``por_linha`` blocos (cabe na tela sem
    rolar de lado); cada nó em ``ramo`` fica logo abaixo do nó que leva até ele.
    """
    posicoes: dict[int, tuple[int, int]] = {}
    principal = [indice for indice in range(1, len(passos) + 1) if indice not in ramo]
    for ordem, indice in enumerate(principal):
        posicoes[indice] = (ordem % por_linha, ordem // por_linha)
    linhas = max(linha for _, linha in posicoes.values()) + 1
    for origem, _, destino in ligacoes:
        if destino in ramo:
            coluna, _linha = posicoes[origem]
            posicoes[destino] = (coluna, linhas)
    dados: dict[str, Any] = {}
    for indice, passo in enumerate(passos, start=1):
        coluna, linha = posicoes[indice]
        saidas_usadas = [saida for origem, saida, _ in ligacoes if origem == indice]
        dados[str(indice)] = _no(
            indice,
            passo["tipo"],
            passo["nome"],
            passo["config"],
            120 + coluna * 300,
            120 + linha * 190,
            categoria="gatilho" if indice == 1 else "acao",
            icone=passo["icone"],
            entradas=0 if indice == 1 else 1,
            saidas=max(saidas_usadas, default=0),
        )
    for origem, saida, destino in ligacoes:
        dados[str(origem)]["outputs"][f"output_{saida}"]["connections"].append(
            {"node": str(destino), "input": "input_1"}
        )
        dados[str(destino)]["inputs"]["input_1"]["connections"].append(
            {"node": str(origem), "input": f"output_{saida}"}
        )
    return {"drawflow": {"Home": {"data": dados}}}


def _mensagem(
    p: dict[str, Any], canal: str, etapa: str, variaveis: list[str], nome: str
) -> dict[str, Any]:
    """E-mail ou WhatsApp de uma etapa da régua (``assunto_<etapa>``/``template_<etapa>``)."""
    if canal == "email":
        return _passo(
            "email",
            f"{nome} por e-mail",
            "✉",
            {
                "acao": "enviar",
                "credencial": p["credencial_email"],
                "para": _e(p["coluna_email"], CLIENTE),
                "assunto": p[f"assunto_{etapa}"],
                "corpo": p[f"mensagem_{etapa}"],
                "html": "não",
            },
        )
    return _passo(
        "whatsapp",
        f"{nome} no WhatsApp",
        "W",
        {
            "acao": "template",
            "credencial": p["credencial_whatsapp"],
            "para": _e(p["coluna_telefone"], CLIENTE),
            "normalizar_br": True,
            "template": p[f"template_{etapa}"],
            "idioma": p["idioma_whatsapp"],
            "parametros": "\n".join(variaveis),
        },
    )


def _conferir_cobranca(p: dict[str, Any], nome: str) -> dict[str, Any]:
    return _passo(
        "banco_dados",
        nome,
        "⛁",
        {
            "acao": "buscar_registro",
            "credencial": p["credencial_banco"],
            "tabela": p["tabela_cobrancas"],
            "coluna": p["coluna_id_cobranca"],
            "valor": _e(p["coluna_id_cobranca"]),
            "continuar_se_coluna": p["coluna_status_cobranca"],
            "continuar_se_valor": p["status_aberto"],
        },
    )


def _esperar_dias(p: dict[str, Any], canal: str, dias: int, nome: str) -> dict[str, Any]:
    return _passo(
        "esperar",
        nome,
        "⏳",
        {
            "quantidade": dias,
            "unidade": "dias",
            "contato": _e(_contato(p, canal), CLIENTE),
            "sair_se_converteu": False,
        },
    )


def _regua_cobranca(p: dict[str, Any], canal: str) -> dict[str, Any]:
    """Lembrete antes → Pix no vencimento → baixa automática se pagou, ou aviso de atraso."""
    antes = max(1, int(float(p["dias_antes"])))
    depois = max(1, int(float(p["dias_depois"])))
    nome, valor = _e(p["coluna_nome"], CLIENTE), _e(p["coluna_valor_cobranca"])
    vencimento = "{{ entrada.data_prazo }}"
    pix_copia_e_cola = "{{ passos.6.json.qr_code }}"
    passos = [
        _cobranca_gatilho(p, "antes", antes, f"Vence em {antes} dia(s)"),  # 1
        _buscar_cliente(p, p["coluna_cliente_cobranca"], _contato(p, canal)),  # 2
        _mensagem(p, canal, "lembrete", [nome, valor, vencimento], "Lembrete"),  # 3
        _esperar_dias(p, canal, antes, "Espera até o vencimento"),  # 4
        _conferir_cobranca(p, "Ainda em aberto?"),  # 5
        _passo(  # 6
            "pushinpay",
            "Gerar PIX",
            "₱",
            {
                "acao": "criar_cobranca_pix",
                "credencial": p["credencial_pushinpay"],
                "valor": _e(p["coluna_valor_cobranca"], "passos.5.registro"),
                "descricao": f"Cobrança {_e(p['coluna_id_cobranca'])}",
            },
        ),
        _mensagem(p, canal, "pix", [nome, valor, pix_copia_e_cola], "PIX do vencimento"),  # 7
        _esperar_dias(p, canal, depois, f"Espera {depois} dia(s)"),  # 8
        _passo(  # 9
            "pushinpay",
            "O PIX foi pago?",
            "₱",
            {
                "acao": "consultar_transacao",
                "credencial": p["credencial_pushinpay"],
                "id": "{{ passos.6.json.id }}",
            },
        ),
        _passo(  # 10
            "condicao",
            "Pago?",
            "?",
            {"campo": "{{ passos.9.pago }}", "operador": "==", "valor": "True"},
        ),
        _passo(  # 11 (saída 1: pago)
            "banco_dados",
            "Baixa automática",
            "⛁",
            {
                "acao": "executar",
                "credencial": p["credencial_banco"],
                "sql": f"UPDATE {p['tabela_cobrancas']} SET {p['coluna_status_cobranca']} = ? "
                f"WHERE {p['coluna_id_cobranca']} = ?",
                "parametros": [p["status_pago"], _e(p["coluna_id_cobranca"])],
            },
        ),
        _conferir_cobranca(p, "Ainda em aberto?"),  # 12 (saída 2: não pago)
        _mensagem(  # 13
            p, canal, "atraso", [nome, valor, vencimento, pix_copia_e_cola], "Aviso de atraso"
        ),
    ]
    ligacoes = [(i, 1, i + 1) for i in range(1, 10)] + [(10, 1, 11), (10, 2, 12), (12, 1, 13)]
    return _grafo_com_ramos(passos, ligacoes, ramo={11})


# Colunas da planilha de notas (cabeçalho sugerido → valor da linha lida pelo nó Fiscal).
COLUNAS_NOTAS = [
    ("Emissão", "{{ ultimo.resultado.emissao }}"),
    ("Tipo", "{{ ultimo.resultado.tipo }}"),
    ("Número", "{{ ultimo.resultado.numero }}"),
    ("Emitente/Prestador", "{{ ultimo.resultado.emitente_nome }}"),
    ("CNPJ do emitente", "{{ ultimo.resultado.emitente_documento }}"),
    ("Destinatário/Tomador", "{{ ultimo.resultado.destinatario_nome }}"),
    ("Valor total", "{{ ultimo.resultado.valor_total }}"),
    ("ICMS", "{{ ultimo.resultado.icms }}"),
    ("ISS", "{{ ultimo.resultado.iss }}"),
    ("Situação", "{{ ultimo.resultado.situacao }}"),
    ("Chave/Código", "{{ ultimo.resultado.chave }}"),
    ("Recebido de", "{{ entrada.de }}"),
    ("Arquivo", "{{ item.nome }}"),
]


def _notas_por_email(p: dict[str, Any], _canal: str) -> dict[str, Any]:
    gatilho = _passo(
        "gatilho_email",
        "Chegou e-mail com XML",
        "✉",
        {
            "credencial": p["credencial_email"],
            "pasta": p["pasta_email"] or "INBOX",
            "extensoes": ".xml",
            "so_com_anexo": True,
            "remetente": p["remetente"],
            "assunto_contem": "",
            "marcar_lido": True,
            "processar_existentes": False,
            "intervalo_minutos": int(float(p["intervalo_minutos"] or 10)),
            "janela_envio": "",
            "limite": 20,
        },
    )
    cada = {
        **_passo(
            "para_cada",
            "Para cada XML",
            "↻",
            {"lista": "{{ entrada.anexos }}", "limite": 50},
        ),
        "saidas": 2,
    }
    ler = _passo(
        "capivara_fiscal",
        "Ler a nota fiscal",
        "🧾",
        {"acao": "nota_linha", "entrada": "{{ item.conteudo }}", "_continuar_em_erro": False},
    )
    sheets = _passo(
        "google_sheets",
        "Adicionar linha na planilha",
        "G",
        {
            "credencial": p["credencial_google"],
            "spreadsheet_id": p["spreadsheet_id"],
            "range": p["intervalo_planilha"],
            "acao": "append",
            "valores": [[valor for _, valor in COLUNAS_NOTAS]],
        },
    )
    return _grafo([gatilho, cada, ler, sheets])


# --------------------------------------------------------------------------- catálogo


_SITUACOES: list[dict[str, Any]] = [
    {
        "id": "novo-cliente",
        "area": "Vendas e e-commerce",
        "passos": ["Novo cliente no banco"],
        "titulo": "Boas-vindas ao novo cliente",
        "descricao": "Cada cliente novo cadastrado no banco recebe uma mensagem de boas-vindas.",
        "montar": _novo_cliente,
        "banco": [*_CLIENTES],
        "tabela_contato": "tabela_clientes",
        "origens": {"coluna_nome": "entrada", "coluna_id_cliente": "entrada"},
        "email": _mensagem_email(
            "Bem-vindo(a), {{ entrada.nome }}!",
            "Olá, {{ entrada.nome }}!\n\nQue bom ter você com a gente. Qualquer dúvida, "
            "é só responder este e-mail.\n\nUm abraço,\nEquipe",
        ),
        "whatsapp": {
            "nome": "boas_vindas",
            "categoria": "MARKETING",
            "corpo": "Olá, {{1}}! Que bom ter você na {{2}}. Qualquer dúvida, fale com a gente "
            "por aqui.",
        },
    },
    {
        "id": "nova-compra",
        "area": "Vendas e e-commerce",
        "passos": ["Novo pedido no banco", "Busca os dados do cliente"],
        "titulo": "Confirmação de nova compra",
        "descricao": "Pedido novo no banco: busca o cliente e confirma a compra na hora.",
        "montar": _nova_compra,
        "banco": [*_PEDIDOS, *_CLIENTES],
        "origens": {"coluna_nome": CLIENTE, "coluna_id_pedido": "entrada"},
        "email": _mensagem_email(
            "Recebemos seu pedido #{{ entrada.id }}",
            "Olá, {{ passos.2.registro.nome }}!\n\nRecebemos o seu pedido "
            "#{{ entrada.id }} e já estamos cuidando dele. Avisamos a cada novidade.\n\n"
            "Obrigado pela compra!",
        ),
        "whatsapp": {
            "nome": "confirmacao_pedido",
            "categoria": "UTILITY",
            "corpo": "Olá, {{1}}! Recebemos o seu pedido #{{2}} na {{3}}. Avisaremos por aqui "
            "a cada atualização.",
        },
    },
    {
        "id": "pedido-nao-pago",
        "prazo": {"quando": "depois", "unidade": "horas", "parametro": "horas"},
        "area": "Vendas e e-commerce",
        "passos": ["Pedido aguardando pagamento há X horas", "Busca os dados do cliente"],
        "titulo": "Pedido ainda não pago",
        "descricao": "O pedido ficou aguardando pagamento: o cliente recebe um lembrete "
        "com o link para concluir a compra.",
        "montar": _pedido_nao_pago,
        "banco": [
            *_PEDIDOS,
            _col("coluna_status", "Coluna do status", "status", tabela="tabela_pedidos"),
            _col("coluna_data_pedido", "Data do pedido", "criado_em", tabela="tabela_pedidos"),
            *_CLIENTES,
        ],
        "extras": [
            _valor("status_pendente", "Status de pedido não pago", "aguardando_pagamento"),
            _numero("horas", "Lembrar depois de (horas)", 2),
            _JANELA,
            _p(
                "link_pagamento",
                "Link para pagar",
                padrao="https://minhaloja.com.br/pedidos/{{ entrada.id }}",
                ajuda="Aceita {{ variáveis }} do pedido.",
            ),
        ],
        "origens": {"coluna_nome": CLIENTE, "coluna_id_pedido": "entrada"},
        "email": _mensagem_email(
            "Seu pedido #{{ entrada.id }} está esperando por você",
            "Olá, {{ passos.2.registro.nome }}!\n\nO seu pedido #{{ entrada.id }} ainda "
            "está aguardando o pagamento. Para concluir, é só acessar:\n"
            "https://minhaloja.com.br/pedidos/{{ entrada.id }}\n\nQualquer dúvida, é só "
            "responder este e-mail.",
        ),
        "whatsapp": {
            "nome": "pedido_aguardando_pagamento",
            "categoria": "UTILITY",
            "corpo": "Olá, {{1}}! O seu pedido #{{2}} ainda está aguardando o pagamento. "
            "Conclua por aqui: {{3}}",
        },
    },
    {
        "id": "sem-comprar",
        "prazo": {"quando": "depois", "unidade": "meses", "parametro": "meses"},
        "area": "Vendas e e-commerce",
        "passos": ["X meses desde a última compra"],
        "titulo": "Cliente há meses sem comprar",
        "descricao": "Quem completou X meses desde a última compra recebe um convite para voltar.",
        "montar": _sem_comprar,
        "banco": [
            *_PEDIDOS[:1],
            _PEDIDOS[2],
            _col("coluna_data_pedido", "Data do pedido", "criado_em", tabela="tabela_pedidos"),
            *_CLIENTES,
        ],
        "extras": [_numero("meses", "Meses sem comprar", 3), _JANELA],
        "extras_whatsapp": [_p("cupom", "Cupom", padrao="VOLTEI10")],
        "origens": {"coluna_nome": "entrada"},
        "email": _mensagem_email(
            "Sentimos sua falta, {{ entrada.nome }}",
            "Olá, {{ entrada.nome }}!\n\nFaz um tempinho que você não aparece. Preparamos "
            "um cupom especial para a sua volta.\n\nEstamos te esperando!",
        ),
        "whatsapp": {
            "nome": "sentimos_sua_falta",
            "categoria": "MARKETING",
            "corpo": "Olá, {{1}}! Sentimos sua falta na {{2}}. Use o cupom {{3}} na sua "
            "próxima compra.",
        },
    },
    {
        "id": "atualizacao-pedido",
        "area": "Vendas e e-commerce",
        "passos": ["Status do pedido mudou", "Busca os dados do cliente"],
        "titulo": "Atualização de pedido",
        "descricao": "O status do pedido mudou (pago, enviado, entregue): o cliente fica sabendo.",
        "montar": _atualizacao_pedido,
        "banco": [
            *_PEDIDOS,
            _col("coluna_status", "Coluna do status", "status", tabela="tabela_pedidos"),
            _col(
                "coluna_atualizado", "Data de atualização", "atualizado_em", tabela="tabela_pedidos"
            ),
            *_CLIENTES,
        ],
        "origens": {
            "coluna_nome": CLIENTE,
            "coluna_id_pedido": "entrada",
            "coluna_status": "entrada",
        },
        "email": _mensagem_email(
            "Pedido #{{ entrada.id }}: {{ entrada.status }}",
            "Olá, {{ passos.2.registro.nome }}!\n\nO seu pedido #{{ entrada.id }} "
            "agora está: {{ entrada.status }}.\n\nQualquer dúvida, é só responder.",
        ),
        "whatsapp": {
            "nome": "atualizacao_pedido",
            "categoria": "UTILITY",
            "corpo": "Olá, {{1}}! O seu pedido #{{2}} agora está: {{3}}.",
        },
    },
    {
        "id": "avaliacao-pos-entrega",
        "prazo": {"quando": "depois", "unidade": "dias", "parametro": "dias"},
        "area": "Vendas e e-commerce",
        "passos": ["Pedido entregue há X dias", "Busca os dados do cliente"],
        "titulo": "Pedido de avaliação pós-entrega",
        "descricao": "Alguns dias depois da entrega, o cliente recebe o convite para avaliar.",
        "montar": _avaliacao,
        "banco": [
            *_PEDIDOS,
            _col("coluna_status", "Coluna do status", "status", tabela="tabela_pedidos"),
            _col(
                "coluna_atualizado", "Data de atualização", "atualizado_em", tabela="tabela_pedidos"
            ),
            *_CLIENTES,
        ],
        "extras": [
            _valor("status_entregue", "Status de pedido entregue", "entregue"),
            _numero("dias", "Pedir avaliação depois de (dias)", 3),
            _JANELA,
            _p(
                "link_avaliacao",
                "Link para avaliar",
                padrao="https://minhaloja.com.br/avaliar/{{ entrada.id }}",
                ajuda="Aceita {{ variáveis }} do pedido.",
            ),
        ],
        "origens": {"coluna_nome": CLIENTE, "coluna_id_pedido": "entrada"},
        "email": _mensagem_email(
            "Como foi a sua compra?",
            "Olá, {{ passos.2.registro.nome }}!\n\nO seu pedido #{{ entrada.id }} chegou "
            "há alguns dias. Conta pra gente o que achou? Leva menos de 1 minuto:\n"
            "https://minhaloja.com.br/avaliar/{{ entrada.id }}\n\nObrigado!",
        ),
        "whatsapp": {
            "nome": "avaliacao_pedido",
            "categoria": "MARKETING",
            "corpo": "Olá, {{1}}! Seu pedido #{{2}} chegou bem? Conta pra gente o que achou: {{3}}",
        },
    },
    {
        "id": "cobranca-pix",
        "area": "Financeiro",
        "passos": ["Novo pedido a pagar", "Busca os dados do cliente", "Gera o PIX (PushinPay)"],
        "titulo": "Cobrança PIX automática",
        "descricao": "Pedido novo aguardando pagamento: gera o PIX na PushinPay e manda o "
        "código copia-e-cola para o cliente.",
        "montar": _cobranca_pix,
        "banco": [
            *_PEDIDOS,
            _col("coluna_valor_pedido", "Coluna do valor (R$)", "total", tabela="tabela_pedidos"),
            _col("coluna_status", "Coluna do status", "status", tabela="tabela_pedidos"),
            *_CLIENTES,
        ],
        "extras": [
            _valor("status_pendente", "Status de pedido a pagar", "aguardando_pagamento"),
            _cred(
                "credencial_pushinpay",
                "Conta PushinPay",
                "pushinpay",
                "Token da PushinPay (use sandbox para testar).",
                grupo="Regra",
            ),
        ],
        "origens": {
            "coluna_nome": CLIENTE,
            "coluna_id_pedido": "entrada",
            "coluna_valor_pedido": "entrada",
        },
        "email": _mensagem_email(
            "PIX do seu pedido #{{ entrada.id }}",
            "Olá, {{ passos.2.registro.nome }}!\n\nO seu pedido #{{ entrada.id }} de "
            "R$ {{ entrada.total }} está aguardando o PIX. Copie o código abaixo e cole no "
            "app do seu banco:\n\n{{ passos.3.json.qr_code }}\n\nAssim que o pagamento "
            "cair, avisamos você.",
        ),
        "whatsapp": {
            "nome": "pix_pedido",
            "categoria": "UTILITY",
            "corpo": "Olá, {{1}}! O seu pedido #{{2}} de R$ {{3}} aguarda o PIX. Copie o "
            "código e cole no app do banco: {{4}}",
        },
    },
    {
        "id": "conta-a-vencer",
        "prazo": {"quando": "antes", "unidade": "dias", "parametro": "dias"},
        "area": "Financeiro",
        "passos": ["Cobrança vence em até X dias", "Busca os dados do cliente"],
        "titulo": "Lembrete de conta a vencer",
        "descricao": "Cobranças em aberto que vencem nos próximos dias geram um lembrete "
        "amigável com o link de pagamento.",
        "montar": _conta_a_vencer,
        "banco": [*_COBRANCAS, *_CLIENTES],
        "extras": [
            _valor("status_aberto", "Status de cobrança em aberto", "aberto"),
            _numero("dias", "Avisar quantos dias antes", 3),
            _JANELA,
            _p(
                "link_pagamento",
                "Link para pagar",
                padrao="https://minhaloja.com.br/faturas/{{ entrada.id }}",
                ajuda="Aceita {{ variáveis }} da cobrança.",
            ),
        ],
        "origens": {
            "coluna_nome": CLIENTE,
            "coluna_id_cobranca": "entrada",
            "coluna_valor_cobranca": "entrada",
        },
        "email": _mensagem_email(
            "Sua fatura vence em {{ entrada.data_prazo }}",
            "Olá, {{ passos.2.registro.nome }}!\n\nPassando para lembrar que a sua fatura "
            "de R$ {{ entrada.valor }} vence em {{ entrada.data_prazo }}. Para pagar:\n"
            "https://minhaloja.com.br/faturas/{{ entrada.id }}\n\nSe já pagou, desconsidere.",
        ),
        "whatsapp": {
            "nome": "lembrete_vencimento",
            "categoria": "UTILITY",
            "corpo": "Olá, {{1}}! Sua fatura de R$ {{2}} vence em {{3}}. Para pagar: {{4}}",
        },
    },
    {
        "id": "inadimplencia",
        "prazo": {"quando": "depois", "unidade": "dias", "parametro": "dias"},
        "area": "Financeiro",
        "passos": ["Cobrança vencida há X dias", "Busca os dados do cliente"],
        "titulo": "Aviso de cobrança em atraso",
        "descricao": "Cobrança ainda em aberto depois do vencimento: o cliente recebe um "
        "aviso com o link para regularizar.",
        "montar": _inadimplencia,
        "banco": [*_COBRANCAS, *_CLIENTES],
        "extras": [
            _valor("status_aberto", "Status de cobrança em aberto", "aberto"),
            _numero("dias", "Avisar quantos dias depois", 1),
            _JANELA,
            _p(
                "link_pagamento",
                "Link para pagar",
                padrao="https://minhaloja.com.br/faturas/{{ entrada.id }}",
                ajuda="Aceita {{ variáveis }} da cobrança.",
            ),
        ],
        "origens": {
            "coluna_nome": CLIENTE,
            "coluna_id_cobranca": "entrada",
            "coluna_valor_cobranca": "entrada",
        },
        "email": _mensagem_email(
            "Fatura em aberto desde {{ entrada.data_prazo }}",
            "Olá, {{ passos.2.registro.nome }}!\n\nNão identificamos o pagamento da fatura "
            "de R$ {{ entrada.valor }}, vencida em {{ entrada.data_prazo }}. Para "
            "regularizar:\nhttps://minhaloja.com.br/faturas/{{ entrada.id }}\n\n"
            "Se já pagou, desconsidere esta mensagem.",
        ),
        "whatsapp": {
            "nome": "aviso_atraso",
            "categoria": "UTILITY",
            "corpo": "Olá, {{1}}! Não identificamos o pagamento da fatura de R$ {{2}}, "
            "vencida em {{3}}. Para regularizar: {{4}}",
        },
    },
    {
        "id": "chamado-aberto",
        "area": "Atendimento",
        "passos": ["Novo chamado no banco"],
        "titulo": "Confirmação de chamado aberto",
        "descricao": "Cada chamado novo gera uma confirmação para o cliente com o número "
        "do protocolo.",
        "montar": _chamado,
        "banco": [
            _tab("tabela_chamados", "Tabela de chamados", "chamados"),
            _col("coluna_id_chamado", "Id do chamado", "id", tabela="tabela_chamados"),
            _col("coluna_nome", "Coluna do nome", "nome", tabela="tabela_chamados"),
            _col("coluna_assunto", "Coluna do assunto", "assunto", tabela="tabela_chamados"),
        ],
        "tabela_contato": "tabela_chamados",
        "origens": {
            "coluna_nome": "entrada",
            "coluna_id_chamado": "entrada",
            "coluna_assunto": "entrada",
        },
        "email": _mensagem_email(
            "Chamado #{{ entrada.id }} recebido",
            "Olá, {{ entrada.nome }}!\n\nRecebemos o seu chamado #{{ entrada.id }} "
            "({{ entrada.assunto }}). Nossa equipe já vai analisar e responde por aqui.",
        ),
        "whatsapp": {
            "nome": "chamado_recebido",
            "categoria": "UTILITY",
            "corpo": "Olá, {{1}}! Recebemos o seu chamado #{{2}} ({{3}}). Nossa equipe já "
            "vai analisar.",
        },
    },
    {
        "id": "lembrete-horario",
        "prazo": {"quando": "antes", "unidade": "horas", "parametro": "horas"},
        "area": "Atendimento",
        "passos": ["Horário marcado nas próximas X horas"],
        "titulo": "Lembrete de consulta ou reserva",
        "descricao": "Para clínicas, salões e restaurantes: o cliente recebe um lembrete "
        "antes do horário marcado.",
        "montar": _lembrete_horario,
        "banco": [
            _tab("tabela_reservas", "Tabela de horários", "reservas"),
            _col("coluna_id_reserva", "Id do horário", "id", tabela="tabela_reservas"),
            _col("coluna_nome", "Coluna do nome", "nome", tabela="tabela_reservas"),
            _col(
                "coluna_data_reserva", "Data e hora marcada", "data_hora", tabela="tabela_reservas"
            ),
        ],
        "extras": [
            _numero("horas", "Avisar quantas horas antes", 24),
            _p(
                "janela_envio",
                "Enviar só entre",
                padrao="08:00-20:00",
                grupo="Regra",
                obrigatorio=False,
                ajuda="Evita mensagem de madrugada. Vazio = qualquer hora.",
            ),
            _LOJA,
        ],
        "tabela_contato": "tabela_reservas",
        "origens": {"coluna_nome": "entrada"},
        "email": _mensagem_email(
            "Lembrete: seu horário em {{ entrada.data_prazo }}",
            "Olá, {{ entrada.nome }}!\n\nPassando para lembrar do seu horário marcado em "
            "{{ entrada.data_prazo }}. Se não puder vir, responda este e-mail para "
            "remarcar.\n\nAté lá!",
        ),
        "whatsapp": {
            "nome": "lembrete_horario",
            "categoria": "UTILITY",
            "corpo": "Olá, {{1}}! Lembrete do seu horário em {{2}} na {{3}}. Se não puder "
            "vir, responda esta mensagem para remarcar.",
        },
    },
]


_PLANILHA_GOOGLE = [
    _cred(
        "credencial_google",
        "Conta de serviço Google",
        "google",
        "Compartilhe a planilha com o e-mail da conta de serviço.",
        grupo="Planilha",
    ),
    _p(
        "spreadsheet_id",
        "ID da planilha",
        grupo="Planilha",
        ajuda="O trecho entre /d/ e /edit na URL da planilha.",
    ),
]

_REGUA_TEXTOS = {
    "lembrete": (
        "Sua fatura vence em {{ entrada.data_prazo }}",
        "Olá, {{ passos.2.registro.nome }}!\n\nSua fatura de R$ {{ entrada.valor }} vence em "
        "{{ entrada.data_prazo }}. No dia do vencimento enviamos o PIX copia e cola para "
        "facilitar o pagamento.",
        "regua_lembrete",
        "Olá, {{1}}! Sua fatura de R$ {{2}} vence em {{3}}. No dia enviamos o PIX para pagamento.",
    ),
    "pix": (
        "Sua fatura vence hoje: PIX copia e cola",
        "Olá, {{ passos.2.registro.nome }}!\n\nSua fatura de R$ {{ entrada.valor }} vence "
        "hoje. Pague com o PIX copia e cola abaixo:\n\n{{ passos.6.json.qr_code }}\n\n"
        "Se já pagou, desconsidere.",
        "regua_pix",
        "Olá, {{1}}! Sua fatura de R$ {{2}} vence hoje. PIX copia e cola: {{3}}",
    ),
    "atraso": (
        "Fatura em atraso desde {{ entrada.data_prazo }}",
        "Olá, {{ passos.2.registro.nome }}!\n\nAinda não identificamos o pagamento da fatura de "
        "R$ {{ entrada.valor }}, vencida em {{ entrada.data_prazo }}. Para regularizar, use o "
        "PIX copia e cola:\n\n{{ passos.6.json.qr_code }}\n\nSe já pagou, desconsidere.",
        "regua_atraso",
        "Olá, {{1}}! A fatura de R$ {{2}} venceu em {{3}} e ainda não identificamos o "
        "pagamento. PIX copia e cola: {{4}}",
    ),
}
_REGUA_ROTULOS = {"lembrete": "Lembrete", "pix": "PIX no vencimento", "atraso": "Aviso de atraso"}


def _regua_parametros(canal: str) -> list[dict[str, Any]]:
    mensagens: list[dict[str, Any]] = []
    for etapa, (assunto, corpo, template, _texto) in _REGUA_TEXTOS.items():
        rotulo = _REGUA_ROTULOS[etapa]
        if canal == "email":
            mensagens += [
                _p(f"assunto_{etapa}", f"{rotulo}: assunto", padrao=assunto),
                _p(
                    f"mensagem_{etapa}",
                    f"{rotulo}: mensagem",
                    "textarea",
                    padrao=corpo,
                    ajuda="Aceita {{ variáveis }}.",
                ),
            ]
        else:
            mensagens.append(
                _p(
                    f"template_{etapa}",
                    f"{rotulo}: template aprovado",
                    padrao=template,
                    ajuda="Texto sugerido no quadro abaixo.",
                )
            )
    contato = _contato_email() if canal == "email" else _contato_whats()
    whats = (
        [] if canal == "email" else [_p("idioma_whatsapp", "Idioma dos templates", padrao="pt_BR")]
    )
    return [
        _CRED_BANCO,
        *_COBRANCAS,
        *_CLIENTES,
        _valor("status_aberto", "Status de cobrança em aberto", "aberto"),
        _valor(
            "status_pago",
            "Status gravado na baixa",
            "pago",
            "Quando o PIX é pago, a cobrança recebe este status.",
        ),
        _numero("dias_antes", "Lembrete quantos dias antes", 3),
        _numero("dias_depois", "Aviso de atraso quantos dias depois", 2),
        _JANELA,
        _cred(
            "credencial_pushinpay",
            "Conta PushinPay",
            "pushinpay",
            "Gera o PIX no vencimento e confere se foi pago.",
            grupo="PIX",
        ),
        *contato,
        *whats,
        *mensagens,
    ]


def _regua(canal: str) -> dict[str, Any]:
    return {
        "id": f"regua-cobranca-{canal}",
        "situacao": "regua-cobranca",
        "area": "Financeiro",
        "canal": canal,
        "canal_nome": "E-mail" if canal == "email" else "WhatsApp",
        "gatilho": "Banco de dados",
        "publico": "cliente",
        "titulo": "Régua de cobrança completa",
        "descricao": "Lembrete antes do vencimento, PIX copia e cola no dia, aviso de atraso e "
        "baixa automática quando o PIX é pago. Para sozinha se a cobrança sair de 'aberto'.",
        "passos": [
            "Cobrança vence em X dias",
            "Lembrete ao cliente",
            "No vencimento: PIX copia e cola",
            "Pagou? Baixa automática no banco",
            "Não pagou: aviso de atraso com o PIX",
        ],
        "montar": _regua_cobranca,
        "parametros": _regua_parametros(canal),
        # A régua usa 3 templates; a tela mostra os três para cadastrar no WhatsApp Manager.
        "whatsapp_template": None
        if canal == "email"
        else {
            "nome": ", ".join(t for _, _, t, _ in _REGUA_TEXTOS.values()),
            "categoria": "UTILITY",
            "corpo": "\n\n".join(f"{t}:\n{texto}" for _, _, t, texto in _REGUA_TEXTOS.values()),
        },
        "origens": {
            "coluna_nome": CLIENTE,
            "coluna_id_cobranca": "entrada",
            "coluna_valor_cobranca": "entrada",
        },
    }


_UNICOS: list[dict[str, Any]] = [
    _regua("email"),
    _regua("whatsapp"),
    {
        "id": "notas-por-email",
        "area": "Financeiro",
        "canal": "dados",
        "canal_nome": "E-mail → Planilha",
        "gatilho": "E-mail",
        "titulo": "Notas fiscais do e-mail para a planilha",
        "descricao": "Cada XML de nota (NF-e, NFC-e ou NFS-e) que chegar por e-mail vira uma "
        "linha no Google Sheets: emissão, número, emitente, valor, impostos e chave.",
        "passos": [
            "Chegou e-mail com XML",
            "Lê cada nota (NF-e, NFC-e ou NFS-e)",
            "Adiciona a linha na planilha",
        ],
        "montar": _notas_por_email,
        "parametros": [
            _cred(
                "credencial_email",
                "Conta de e-mail",
                "smtp",
                "Credencial de e-mail com IMAP (imap_host, usuário e senha de app).",
                grupo="E-mail",
            ),
            _p("pasta_email", "Pasta", padrao="INBOX", grupo="E-mail", obrigatorio=False),
            _p(
                "remetente",
                "Só de quem contém",
                grupo="E-mail",
                obrigatorio=False,
                ajuda="Opcional: ex. @fornecedor.com.br. Vazio = qualquer remetente.",
            ),
            _p(
                "intervalo_minutos",
                "Verificar a cada (min)",
                "number",
                padrao=10,
                grupo="E-mail",
            ),
            *_PLANILHA_GOOGLE,
            _p(
                "intervalo_planilha",
                "Onde adicionar",
                padrao="Notas!A1",
                grupo="Planilha",
                ajuda="Deixe na 1ª linha da aba os cabeçalhos: "
                + ", ".join(rotulo for rotulo, _ in COLUNAS_NOTAS)
                + ".",
            ),
        ],
    },
    {
        "id": "admissao",
        "area": "RH e pessoas",
        "canal": "email",
        "canal_nome": "E-mail + Teams",
        "gatilho": "Planilha",
        "titulo": "Admissão de colaborador",
        "descricao": "Linha nova na planilha de admissões: boas-vindas por e-mail para a "
        "pessoa e aviso no Teams para o TI preparar os acessos.",
        "passos": ["Linha nova na planilha", "E-mail de boas-vindas", "Aviso ao TI no Teams"],
        "montar": _admissao,
        "parametros": [
            *_PLANILHA_GOOGLE,
            _p("intervalo_planilha", "Aba e colunas", padrao="Admissões!A:Z", grupo="Planilha"),
            _p(
                "cabecalho_email",
                "Cabeçalho do e-mail",
                padrao="E-mail",
                grupo="Planilha",
                cabecalho=True,
            ),
            _cred(
                "credencial_email",
                "Conta de e-mail (SMTP)",
                "smtp",
                "Credencial do tipo smtp com host, usuário, senha e remetente.",
            ),
            *_mensagem_email(
                "Bem-vindo(a) ao time, {{ entrada.Nome }}!",
                "Olá, {{ entrada.Nome }}!\n\nQue alegria ter você com a gente como "
                "{{ entrada.Cargo }}. Seu primeiro dia é {{ entrada.Início }}; vamos te "
                "receber com tudo pronto.\n\nAté breve!",
            ),
            _p(
                "webhook_teams",
                "Webhook do canal do TI (Teams)",
                ajuda="Teams › canal › Conectores/Workflows › Webhook de entrada.",
            ),
            _p(
                "mensagem_ti",
                "Aviso para o TI",
                "textarea",
                padrao="Criar acessos para {{ entrada.Nome }} ({{ entrada.Cargo }}), "
                "e-mail {{ entrada.E-mail }}, início em {{ entrada.Início }}.",
            ),
        ],
    },
    {
        "id": "planilha-para-banco",
        "area": "Operação e dados",
        "canal": "dados",
        "canal_nome": "Planilha → Banco",
        "gatilho": "Planilha",
        "titulo": "Planilha para o banco de dados",
        "descricao": "Cada linha nova no Google Sheets vira um registro numa tabela do banco.",
        "passos": ["Linha nova na planilha", "Grava no banco (INSERT)"],
        "montar": _planilha_para_banco,
        "parametros": [
            *_PLANILHA_GOOGLE,
            _p("intervalo_planilha", "Aba e colunas", padrao="Página1!A:Z", grupo="Planilha"),
            _CRED_BANCO,
            _tab("tabela_destino", "Tabela de destino", "clientes"),
            _p(
                "mapeamento",
                "Mapeamento",
                "textarea",
                padrao="nome = Nome\nemail = E-mail\ntelefone = Telefone",
                grupo="Banco de dados",
                ajuda="Uma por linha: coluna_do_banco = Cabeçalho da planilha.",
            ),
        ],
    },
    {
        "id": "banco-para-planilha",
        "area": "Operação e dados",
        "canal": "dados",
        "canal_nome": "Banco → Planilha",
        "gatilho": "Banco de dados",
        "titulo": "Banco de dados para planilha",
        "descricao": "Cada registro novo numa tabela vira uma linha no Google Sheets, para "
        "quem acompanha pela planilha.",
        "passos": ["Novo registro no banco", "Adiciona a linha na planilha"],
        "montar": _banco_para_planilha,
        "parametros": [
            _CRED_BANCO,
            _tab("tabela_origem", "Tabela vigiada", "pedidos"),
            _col("coluna_controle", "Coluna que só cresce", "id", tabela="tabela_origem"),
            _p(
                "colunas_copiar",
                "Colunas a copiar",
                padrao="id, cliente_id, total, status",
                grupo="Banco de dados",
                ajuda="Separadas por vírgula, na ordem das colunas da planilha.",
            ),
            *_PLANILHA_GOOGLE,
            _p("intervalo_planilha", "Onde adicionar", padrao="Página1!A1", grupo="Planilha"),
        ],
    },
]


_MODO_SITUACAO = {
    "pedido-nao-pago": "prazo",
    "sem-comprar": "sem_atividade",
    "atualizacao-pedido": "alterado",
    "avaliacao-pos-entrega": "prazo",
    "conta-a-vencer": "prazo",
    "inadimplencia": "prazo",
    "lembrete-horario": "prazo",
}


def _modelo(situacao: dict[str, Any], canal: str) -> dict[str, Any]:
    tabela_contato = situacao.get("tabela_contato", "tabela_clientes")
    if canal == "email":
        mensagem = [*_contato_email(tabela_contato), *situacao["email"]]
    else:
        loja = [] if any(p["nome"] == "nome_loja" for p in situacao.get("extras", [])) else [_LOJA]
        mensagem = [
            *_contato_whats(tabela_contato),
            *_template_whats(situacao["whatsapp"]["nome"]),
            *loja,
            *situacao.get("extras_whatsapp", []),
        ]
    canal_nome = "E-mail" if canal == "email" else "WhatsApp"
    return {
        "id": f"{situacao['id']}-{canal}",
        "situacao": situacao["id"],
        "area": situacao["area"],
        "titulo": situacao["titulo"],
        "descricao": situacao["descricao"],
        "canal": canal,
        "canal_nome": canal_nome,
        "gatilho": "Banco de dados",
        "passos": [
            *situacao["passos"],
            "Envia e-mail" if canal == "email" else "Envia WhatsApp (template oficial)",
        ],
        "parametros": [
            _CRED_BANCO,
            *situacao["banco"],
            *situacao.get("extras", []),
            *mensagem,
        ],
        "whatsapp_template": situacao["whatsapp"] if canal == "whatsapp" else None,
        "prazo": situacao.get("prazo"),
        "modo_gatilho": _MODO_SITUACAO.get(situacao["id"], "novo"),
        "publico": "cliente",
    }


def _modelo_unico(item: dict[str, Any]) -> dict[str, Any]:
    publico = {chave: valor for chave, valor in item.items() if chave not in ("montar", "origens")}
    return {
        "situacao": item["id"],
        "whatsapp_template": None,
        "prazo": None,
        "modo_gatilho": "novo",
        "publico": "equipe" if item["id"] == "admissao" else "dados",
        **publico,
    }


MODELOS: list[dict[str, Any]] = [
    *(_modelo(situacao, canal) for situacao in _SITUACOES for canal in ("email", "whatsapp")),
    *(_modelo_unico(item) for item in _UNICOS),
]
# Catálogo declarativo (fichas): +110 modelos gerados pelo compilador.
from .comunidade import carregar as _carregar_comunidade  # noqa: E402
from .modelos_catalogo import compilar as _compilar  # noqa: E402
from .modelos_fichas import FICHAS as _FICHAS  # noqa: E402

# Fichas da comunidade (app/fichas_comunidade/*.json), validadas na carga.
_FICHAS_COMUNIDADE, FRASES_COMUNIDADE = _carregar_comunidade(
    ids_existentes={f.id for f in _FICHAS}
    | {s["id"] for s in _SITUACOES}
    | {item["id"] for item in _UNICOS}
)
_MODELOS_FICHAS, _MONTADORES_FICHAS, _ORIGENS_FICHAS = _compilar([*_FICHAS, *_FICHAS_COMUNIDADE])
MODELOS.extend(_MODELOS_FICHAS)
MODELOS.sort(key=lambda modelo: AREAS.index(modelo["area"]))
_MONTADORES: dict[str, tuple[Callable[..., dict[str, Any]], str]] = {
    **{
        f"{situacao['id']}-{canal}": (situacao["montar"], canal)
        for situacao in _SITUACOES
        for canal in ("email", "whatsapp")
    },
    **{item["id"]: (item["montar"], item["canal"]) for item in _UNICOS},
}
_ORIGENS = {situacao["id"]: situacao.get("origens", {}) for situacao in _SITUACOES}
_ORIGENS.update({item["situacao"]: item["origens"] for item in _UNICOS if "origens" in item})
_MONTADORES.update(_MONTADORES_FICHAS)
_ORIGENS.update(_ORIGENS_FICHAS)
if len({modelo["id"] for modelo in MODELOS}) != len(MODELOS):
    raise RuntimeError("Há modelos com id repetido.")
MODELOS_POR_ID = {modelo["id"]: modelo for modelo in MODELOS}


def _trocar_colunas(texto: str, modelo: dict[str, Any], p: dict[str, Any]) -> str:
    """As mensagens padrão citam as colunas padrão; acompanha as colunas escolhidas.

    Ex.: se a coluna do nome do cliente for ``nome_completo``, ``{{ entrada.nome }}`` vira
    ``{{ entrada.nome_completo }}``. Troca numa passada só, sem efeito cascata.
    """
    origens = _ORIGENS.get(modelo["situacao"], {})
    padroes = {parametro["nome"]: parametro["padrao"] for parametro in modelo["parametros"]}
    trocas: dict[str, str] = {}
    for parametro, base in origens.items():
        antigo, novo = padroes.get(parametro), p.get(parametro)
        if antigo and novo and antigo != novo:
            trocas[f"{base}.{antigo}"] = f"{base}.{novo}"
    if not trocas:
        return texto

    def substituir(achado: re.Match[str]) -> str:
        caminho = achado.group(1)
        return "{{ " + trocas.get(caminho, caminho) + " }}"

    return re.sub(r"\{\{\s*([^}]+?)\s*\}\}", substituir, texto)


def parametros_validos(modelo: dict[str, Any], valores: dict[str, Any]) -> dict[str, Any]:
    resultado: dict[str, Any] = {}
    faltando = []
    for parametro in modelo["parametros"]:
        nome = parametro["nome"]
        valor = valores.get(nome, parametro["padrao"])
        valor = valor.strip() if isinstance(valor, str) else valor
        if parametro["obrigatorio"] and valor in (None, ""):
            faltando.append(parametro["rotulo"])
            continue
        if (
            parametro["coluna"]
            and valor
            and not all(_COLUNA.match(parte) for parte in str(valor).split("."))
        ):
            raise ValueError(f"{parametro['rotulo']}: use só letras, números e _.")
        if parametro["cabecalho"] and valor and _CABECALHO_PROIBIDO.search(str(valor)):
            raise ValueError(f"{parametro['rotulo']}: o cabeçalho não pode ter chaves nem ponto.")
        if parametro["tipo"] == "number" and valor not in (None, ""):
            try:
                valor = float(valor)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{parametro['rotulo']} precisa ser um número.") from exc
        resultado[nome] = "" if valor is None else valor
    if faltando:
        raise ValueError("Preencha: " + ", ".join(faltando) + ".")
    for parametro in modelo["parametros"]:
        nome = parametro["nome"]
        if parametro["tipo"] in ("text", "textarea") and not parametro["coluna"]:
            resultado[nome] = _trocar_colunas(str(resultado.get(nome, "")), modelo, resultado)
    return resultado


def montar(modelo_id: str, valores: dict[str, Any]) -> dict[str, Any]:
    modelo = MODELOS_POR_ID.get(modelo_id)
    if not modelo:
        raise KeyError(modelo_id)
    parametros = parametros_validos(modelo, valores)
    montador, canal = _MONTADORES[modelo_id]
    return montador(parametros, canal)


def usar(
    modelo_id: str,
    valores: dict[str, Any],
    nome: str | None = None,
    *,
    empresa_id: str | None = None,
    autor: str | None = None,
) -> dict[str, Any]:
    """Cria o fluxo (pausado) a partir do modelo."""
    modelo = MODELOS_POR_ID.get(modelo_id)
    if not modelo:
        raise KeyError(modelo_id)
    grafo = montar(modelo_id, valores)
    titulo = (nome or "").strip() or f"{modelo['titulo']} ({modelo['canal_nome']})"
    descricao = (
        f"Criado do modelo '{modelo['titulo']}' ({modelo['canal_nome']}). Rode uma vez para "
        "testar com o registro mais recente e ative o fluxo para o gatilho começar a vigiar."
    )
    return db.criar_workflow(
        titulo[:120], descricao, grafo, ativo=False, empresa_id=empresa_id, autor=autor
    )


# --------------------------------------------------------------------------- banco de exemplo


def criar_banco_exemplo() -> dict[str, Any]:
    """Cria (ou recria) uma lojinha SQLite de exemplo e a credencial para testar os modelos.

    Tem dados para cada modelo de banco: pedidos (pago, entregue, aguardando pagamento),
    cobranças (a vencer e vencida), chamados e reservas para amanhã.
    """
    destino = PASTA_DADOS / BANCO_EXEMPLO
    destino.parent.mkdir(parents=True, exist_ok=True)
    from .gatilhos import agora_local

    agora = agora_local().replace(microsecond=0)

    def quando(dias: float) -> str:
        return (agora - timedelta(days=dias)).strftime("%Y-%m-%d %H:%M:%S")

    def dia(dias: int) -> str:
        return (agora + timedelta(days=dias)).strftime("%Y-%m-%d")

    conexao = sqlite3.connect(destino)
    try:
        conexao.executescript(
            """
            DROP TABLE IF EXISTS pedidos;
            DROP TABLE IF EXISTS cobrancas;
            DROP TABLE IF EXISTS chamados;
            DROP TABLE IF EXISTS reservas;
            DROP TABLE IF EXISTS clientes;
            CREATE TABLE clientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                email TEXT,
                telefone TEXT,
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE pedidos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cliente_id INTEGER NOT NULL REFERENCES clientes(id),
                total REAL NOT NULL,
                status TEXT NOT NULL,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL
            );
            CREATE TABLE cobrancas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cliente_id INTEGER NOT NULL REFERENCES clientes(id),
                valor REAL NOT NULL,
                vencimento TEXT NOT NULL,
                status TEXT NOT NULL
            );
            CREATE TABLE chamados (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                email TEXT,
                telefone TEXT,
                assunto TEXT NOT NULL,
                criado_em TEXT NOT NULL
            );
            CREATE TABLE reservas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                email TEXT,
                telefone TEXT,
                servico TEXT,
                data_hora TEXT NOT NULL
            );
            """
        )
        clientes = [
            ("Ana Souza", "ana@exemplo.com.br", "(11) 98888-1111", quando(200)),
            ("Bruno Lima", "bruno@exemplo.com.br", "(21) 97777-2222", quando(120)),
            ("Carla Dias", "carla@exemplo.com.br", "(31) 96666-3333", quando(30)),
            ("Diego Alves", "", "(41) 95555-4444", quando(5)),
        ]
        conexao.executemany(
            "INSERT INTO clientes (nome, email, telefone, criado_em) VALUES (?, ?, ?, ?)",
            clientes,
        )
        pedidos = [
            (1, 189.9, "entregue", quando(180), quando(175)),
            (2, 75.5, "entregue", quando(93), quando(90)),
            (3, 249.0, "entregue", quando(8), quando(4)),
            (1, 59.9, "pago", quando(1), quando(0)),
            (3, 120.0, "aguardando_pagamento", quando(0.2), quando(0.2)),
        ]
        conexao.executemany(
            "INSERT INTO pedidos (cliente_id, total, status, criado_em, atualizado_em) "
            "VALUES (?, ?, ?, ?, ?)",
            pedidos,
        )
        cobrancas = [
            (1, 99.9, dia(2), "aberto"),
            (2, 149.0, dia(-3), "aberto"),
            (3, 49.9, dia(-10), "pago"),
        ]
        conexao.executemany(
            "INSERT INTO cobrancas (cliente_id, valor, vencimento, status) VALUES (?, ?, ?, ?)",
            cobrancas,
        )
        chamados = [
            (
                "Elisa Rocha",
                "elisa@exemplo.com.br",
                "(51) 94444-5555",
                "Troca de produto",
                quando(0.1),
            ),
        ]
        conexao.executemany(
            "INSERT INTO chamados (nome, email, telefone, assunto, criado_em) "
            "VALUES (?, ?, ?, ?, ?)",
            chamados,
        )
        reservas = [
            (
                "Fábio Nunes",
                "fabio@exemplo.com.br",
                "(61) 93333-6666",
                "Corte",
                (agora + timedelta(hours=20)).strftime("%Y-%m-%d %H:%M:%S"),
            ),
        ]
        conexao.executemany(
            "INSERT INTO reservas (nome, email, telefone, servico, data_hora) "
            "VALUES (?, ?, ?, ?, ?)",
            reservas,
        )
        conexao.commit()
    finally:
        conexao.close()
    if not db.obter_credencial(CREDENCIAL_EXEMPLO):
        db.criar_credencial(
            CREDENCIAL_EXEMPLO, "banco", {"tipo": "sqlite", "arquivo": BANCO_EXEMPLO}
        )
    return {
        "arquivo": BANCO_EXEMPLO,
        "credencial": CREDENCIAL_EXEMPLO,
        "tabelas": {
            "clientes": len(clientes),
            "pedidos": len(pedidos),
            "cobrancas": len(cobrancas),
            "chamados": len(chamados),
            "reservas": len(reservas),
        },
    }
