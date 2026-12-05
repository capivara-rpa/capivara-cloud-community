"""Catálogo declarativo de modelos: cada situação é uma ficha curta.

Uma ficha diz qual tabela vigiar, quando disparar, onde está o contato e o texto da mensagem.
O compilador (:func:`compilar`) transforma a ficha em:

- os parâmetros do formulário (com sugestão de tabelas/colunas do banco);
- o montador do fluxo (gatilho → [buscar cliente] → envio);
- a versão de cada canal: e-mail e WhatsApp (para clientes) ou Teams e Slack (para a equipe).

Marcadores nos textos (trocados pelas variáveis certas):

``[nome]``  nome da pessoa (na tabela ou no cliente buscado)
``[id]``    id do registro vigiado
``[data]``  data do prazo formatada (dd/mm/aaaa), nos gatilhos de prazo
``[loja]``  nome da empresa (parâmetro)
``[link]``  link configurável (parâmetro), que também aceita marcadores
``[coluna_x]`` valor da coluna escolhida no parâmetro ``coluna_x`` da tabela vigiada
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

CLIENTE = "passos.2.registro"
_MARCADOR = re.compile(r"\[([a-z_]+)\]")


@dataclass
class Gatilho:
    modo: str  # novo | alterado | prazo
    status: str = ""  # valor do filtro (alterado: obrigatório; prazo/novo: opcional)
    quando: str = "antes"  # prazo
    quantidade: int = 1  # prazo
    unidade: str = "dias"  # prazo
    data: tuple[str, str] = ("vencimento", "Coluna da data")  # prazo: (padrão, rótulo)
    rotulo_quantidade: str = ""
    filtro: tuple[str, str] = ("status", "Coluna do status")  # (padrão, rótulo)
    frequencia: str = ""  # agenda: mensal | semanal | diario
    dia: Any = None  # agenda: dia do mês (int) ou da semana ("seg")
    hora: str = "09:00"  # agenda


@dataclass
class Ficha:
    id: str
    area: str
    titulo: str
    descricao: str
    tabela: tuple[str, str]  # (padrão, rótulo) — ex.: ("orcamentos", "Tabela de orçamentos")
    gatilho: Gatilho
    publico: str = "cliente"  # cliente (e-mail/WhatsApp) | equipe (Teams/Slack)
    contato: str = "direto"  # direto (nome/e-mail/telefone na tabela) | cliente (busca)
    colunas: list[tuple[str, str, str]] = field(default_factory=list)  # (param, rótulo, padrão)
    assunto: str = ""
    mensagem: str = ""
    whatsapp: tuple[str, str, str, list[str]] | None = None  # nome, categoria, corpo, variáveis
    link: str = ""
    janela: str = ""
    loja: bool = False
    passo: str = ""  # descrição do disparo, para o cartão


def novo(status: str = "", coluna: tuple[str, str] = ("status", "Coluna do status")) -> Gatilho:
    return Gatilho("novo", status=status, filtro=coluna)


def alterado(status: str) -> Gatilho:
    return Gatilho("alterado", status=status)


def agenda(
    frequencia: str,
    dia: Any = None,
    hora: str = "09:00",
    status: str = "",
    coluna: tuple[str, str] = ("status", "Coluna do status"),
) -> Gatilho:
    return Gatilho(
        "agenda", status=status, frequencia=frequencia, dia=dia, hora=hora, filtro=coluna
    )


_DIAS_SEMANA = {"seg", "ter", "qua", "qui", "sex", "sab", "dom"}


def cron_da_agenda(frequencia: str, dia: Any, hora: str) -> str:
    """``mensal, 5, 09:00`` → ``0 9 5 * *``; ``semanal, seg, 08:30`` → ``30 8 * * seg``."""
    achado = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?", str(hora or "").strip().lower().rstrip("h"))
    if not achado or int(achado.group(1)) > 23 or int(achado.group(2) or 0) > 59:
        raise ValueError("Hora inválida. Use HH:MM, ex.: 09:00.")
    minuto, hora_num = int(achado.group(2) or 0), int(achado.group(1))
    if frequencia == "mensal":
        dia_num = int(float(dia))
        if not 1 <= dia_num <= 28:
            raise ValueError("Dia do mês entre 1 e 28 (para valer em todos os meses).")
        return f"{minuto} {hora_num} {dia_num} * *"
    if frequencia == "semanal":
        nome = str(dia or "").strip().lower()[:3].replace("á", "a")
        if nome not in _DIAS_SEMANA:
            raise ValueError("Dia da semana: seg, ter, qua, qui, sex, sab ou dom.")
        return f"{minuto} {hora_num} * * {nome}"
    return f"{minuto} {hora_num} * * *"


def prazo(
    quando: str,
    quantidade: int,
    unidade: str,
    data: tuple[str, str],
    status: str = "",
    rotulo: str = "",
) -> Gatilho:
    return Gatilho(
        "prazo",
        status=status,
        quando=quando,
        quantidade=quantidade,
        unidade=unidade,
        data=data,
        rotulo_quantidade=rotulo,
    )


# --------------------------------------------------------------------------- parâmetros


def _p(nome: str, rotulo: str, tipo: str = "text", **extra: Any) -> dict[str, Any]:
    from .modelos_prontos import _p as base

    return base(nome, rotulo, tipo, **extra)


def _col(nome: str, rotulo: str, padrao: str, tabela: str, ajuda: str = "") -> dict[str, Any]:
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


def _parametros(ficha: Ficha, canal: str) -> list[dict[str, Any]]:
    g = ficha.gatilho
    params: list[dict[str, Any]] = [
        _p(
            "credencial_banco",
            "Conexão do banco",
            "credencial",
            credencial_tipo="banco",
            grupo="Banco de dados",
            ajuda="Credencial do tipo banco (PostgreSQL, MySQL, SQL Server ou SQLite).",
        ),
        _p(
            "tabela",
            ficha.tabela[1],
            padrao=ficha.tabela[0],
            grupo="Banco de dados",
            coluna=True,
            lista="tabelas",
        ),
        _col("coluna_id", "Coluna do id", "id", "tabela"),
    ]
    if ficha.publico == "cliente" and ficha.contato == "direto":
        params.append(_col("coluna_nome", "Coluna do nome", "nome", "tabela"))
    for nome, rotulo, padrao in ficha.colunas:
        params.append(_col(nome, rotulo, padrao, "tabela"))
    if g.modo == "prazo":
        params.append(_col("coluna_data", g.data[1], g.data[0], "tabela"))
    if g.status or g.modo == "alterado":
        params.append(_col("coluna_status", g.filtro[1], g.filtro[0], "tabela"))
    if g.modo == "alterado":
        params.append(_col("coluna_atualizado", "Data de atualização", "atualizado_em", "tabela"))
    if ficha.publico == "cliente" and ficha.contato == "cliente":
        params += [
            _col(
                "coluna_cliente",
                "Cliente no registro",
                "cliente_id",
                "tabela",
                "Coluna que liga ao cliente.",
            ),
            _p(
                "tabela_clientes",
                "Tabela de clientes",
                padrao="clientes",
                grupo="Banco de dados",
                coluna=True,
                lista="tabelas",
            ),
            _col("coluna_id_cliente", "Id do cliente", "id", "tabela_clientes"),
            _col("coluna_nome", "Coluna do nome", "nome", "tabela_clientes"),
        ]
    contato_tabela = "tabela_clientes" if ficha.contato == "cliente" else "tabela"
    # Regra
    if g.status:
        params.append(
            _p(
                "status_alvo",
                "Valor que dispara",
                padrao=g.status,
                grupo="Regra",
                ajuda=f"Comparado com a {g.filtro[1].lower()} (ex.: {g.status}).",
            )
        )
    if g.modo == "agenda":
        if g.frequencia == "mensal":
            params.append(_p("dia_mes", "Dia do mês", "number", padrao=g.dia, grupo="Regra"))
        elif g.frequencia == "semanal":
            params.append(
                _p(
                    "dia_semana",
                    "Dia da semana",
                    padrao=g.dia,
                    grupo="Regra",
                    ajuda="seg, ter, qua, qui, sex, sab ou dom.",
                )
            )
        params.append(_p("hora", "Horário", padrao=g.hora, grupo="Regra", ajuda="HH:MM"))
    if g.modo == "prazo":
        rotulo = g.rotulo_quantidade or (
            f"Quantos {g.unidade} {'antes' if g.quando == 'antes' else 'depois'}"
        )
        params.append(_p("quantidade", rotulo, "number", padrao=g.quantidade, grupo="Regra"))
    if ficha.publico == "cliente":
        params.append(
            _p(
                "janela_envio",
                "Enviar só entre",
                padrao=ficha.janela,
                grupo="Regra",
                obrigatorio=False,
                ajuda="Evita mensagem fora de hora. Vazio = qualquer hora.",
            )
        )
    if ficha.link:
        params.append(
            _p(
                "link",
                "Link",
                padrao=_render(ficha.link, ficha, _padroes(ficha), modo="padrao"),
                ajuda="Entra no lugar de [link] na mensagem. Aceita {{ variáveis }}.",
            )
        )
    # Mensagem / canal
    if canal == "email":
        params += [
            _col("coluna_email", "Coluna do e-mail", "email", contato_tabela),
            _p(
                "credencial_email",
                "Conta de e-mail (SMTP)",
                "credencial",
                credencial_tipo="smtp",
                ajuda="Credencial do tipo smtp com host, usuário, senha e remetente.",
            ),
            _p(
                "assunto",
                "Assunto",
                padrao=_render(ficha.assunto, ficha, _padroes(ficha), modo="padrao"),
            ),
            _p(
                "mensagem",
                "Mensagem",
                "textarea",
                padrao=_render(ficha.mensagem, ficha, _padroes(ficha), modo="padrao"),
                ajuda="Aceita {{ variáveis }}.",
            ),
        ]
    elif canal == "whatsapp":
        assert ficha.whatsapp, ficha.id
        params += [
            _col("coluna_telefone", "Coluna do telefone", "telefone", contato_tabela, "Com DDD."),
            _p(
                "credencial_whatsapp",
                "Conta WhatsApp (API oficial)",
                "credencial",
                credencial_tipo="whatsapp",
                ajuda="Token e Phone Number ID da WhatsApp Cloud API (Meta).",
            ),
            _p(
                "template_whatsapp",
                "Nome do template aprovado",
                padrao=ficha.whatsapp[0],
                ajuda="Crie no WhatsApp Manager com o texto sugerido abaixo.",
            ),
            _p("idioma_whatsapp", "Idioma do template", padrao="pt_BR"),
        ]
    else:  # teams | slack
        params += [
            _p(
                "webhook",
                "Webhook do canal (Teams)" if canal == "teams" else "Webhook do canal (Slack)",
                ajuda=(
                    "Teams › canal › Workflows › Webhook de entrada."
                    if canal == "teams"
                    else "Slack › Apps › Incoming Webhooks › URL do canal."
                ),
            ),
            _p(
                "mensagem",
                "Mensagem",
                "textarea",
                padrao=_render(ficha.mensagem, ficha, _padroes(ficha), modo="padrao"),
                ajuda="Aceita {{ variáveis }}.",
            ),
        ]
    textos = [ficha.assunto, ficha.mensagem]
    if canal == "whatsapp":
        textos += ficha.whatsapp[3]
    if ficha.loja or any("[loja]" in texto for texto in textos):
        params.append(_p("nome_loja", "Nome da empresa", padrao="Minha Empresa"))
    return params


def _padroes(ficha: Ficha) -> dict[str, Any]:
    """Valores padrão dos parâmetros de coluna (para renderizar os textos padrão)."""
    padroes = {"coluna_id": "id", "coluna_nome": "nome", "coluna_status": ficha.gatilho.filtro[0]}
    for nome, _rotulo, padrao in ficha.colunas:
        padroes[nome] = padrao
    return padroes


def _base_nome(ficha: Ficha) -> str:
    return CLIENTE if (ficha.publico == "cliente" and ficha.contato == "cliente") else "entrada"


def _render(texto: str, ficha: Ficha, p: dict[str, Any], modo: str = "final") -> str:
    """Troca os marcadores por ``{{ variáveis }}`` (ou pelo valor, em [loja]/[link])."""

    def trocar(achado: re.Match[str]) -> str:
        nome = achado.group(1)
        if nome == "nome":
            return "{{ " + f"{_base_nome(ficha)}.{p.get('coluna_nome', 'nome')}" + " }}"
        if nome == "id":
            return "{{ " + f"entrada.{p.get('coluna_id', 'id')}" + " }}"
        if nome == "data":
            return "{{ entrada.data_prazo }}"
        if nome == "periodo":
            return "{{ entrada.periodo }}"
        if nome == "status":
            return "{{ " + f"entrada.{p.get('coluna_status', 'status')}" + " }}"
        if nome == "loja":
            return "[loja]" if modo == "padrao" else str(p.get("nome_loja", ""))
        if nome == "link":
            return "[link]" if modo == "padrao" else str(p.get("link", ""))
        if nome in p:
            return "{{ " + f"entrada.{p[nome]}" + " }}"
        raise KeyError(f"{ficha.id}: marcador desconhecido [{nome}]")

    return _MARCADOR.sub(trocar, texto)


def _origens(ficha: Ficha) -> dict[str, str]:
    origens = {"coluna_id": "entrada", "coluna_status": "entrada"}
    origens["coluna_nome"] = _base_nome(ficha)
    for nome, _rotulo, _padrao in ficha.colunas:
        origens[nome] = "entrada"
    return origens


# --------------------------------------------------------------------------- fluxo


def _montador(ficha: Ficha):
    from .modelos_prontos import (
        _buscar_cliente,
        _email,
        _gatilho,
        _gatilho_config,
        _grafo,
        _passo,
        _whatsapp,
    )

    def montar(p: dict[str, Any], canal: str) -> dict[str, Any]:
        g = ficha.gatilho
        p = dict(p)
        for campo in ("assunto", "mensagem"):
            if campo in p:
                # [link] e [loja] ficam visíveis no texto do formulário; aqui viram o valor.
                p[campo] = (
                    str(p[campo])
                    .replace("[link]", str(p.get("link", "")))
                    .replace("[loja]", str(p.get("nome_loja", "")))
                )
        campos: dict[str, Any] = {"tabela": p["tabela"]}
        if g.modo == "novo":
            campos.update(modo="novo_registro", coluna_controle=p["coluna_id"])
        elif g.modo == "alterado":
            campos.update(
                modo="registro_alterado",
                coluna_data=p["coluna_atualizado"],
                chave=p["coluna_id"],
                coluna_observada=p["coluna_status"],
            )
        elif g.modo == "agenda":
            dia = p.get("dia_mes") if g.frequencia == "mensal" else p.get("dia_semana")
            campos.update(
                modo="agenda",
                chave=p["coluna_id"],
                expressao_cron=cron_da_agenda(g.frequencia, dia, p.get("hora", g.hora)),
                intervalo_minutos=5,
            )
        else:
            campos.update(
                modo="prazo",
                coluna_data=p["coluna_data"],
                chave=p["coluna_id"],
                prazo_quando=g.quando,
                prazo_quantidade=max(0, int(float(p["quantidade"]))),
                prazo_unidade=g.unidade,
                intervalo_minutos=15 if g.unidade != "dias" else 60,
            )
        if g.status:
            campos.update(filtro_coluna=p["coluna_status"], filtro_valor=p["status_alvo"])
        if ficha.publico == "cliente":
            campos["janela_envio"] = p.get("janela_envio", "")
            if ficha.contato == "direto":
                campos["ignorar_sem"] = p["coluna_email" if canal == "email" else "coluna_telefone"]
        passos = [_gatilho(_gatilho_config(p, **campos), ficha.passo or ficha.titulo)]
        base = "entrada"
        if ficha.publico == "cliente" and ficha.contato == "cliente":
            contato = p["coluna_email" if canal == "email" else "coluna_telefone"]
            passos.append(_buscar_cliente(p, p["coluna_cliente"], contato))
            base = CLIENTE
        if canal == "email":
            passos.append(
                _email(p, "{{ " + f"{base}.{p['coluna_email']}" + " }}", "Mensagem por e-mail")
            )
        elif canal == "whatsapp":
            variaveis = [_render(v, ficha, p) for v in ficha.whatsapp[3]]
            passos.append(
                _whatsapp(
                    p,
                    "{{ " + f"{base}.{p['coluna_telefone']}" + " }}",
                    variaveis,
                    "Mensagem no WhatsApp",
                )
            )
        elif canal == "teams":
            passos.append(
                _passo(
                    "teams",
                    "Avisar no Teams",
                    "T",
                    {
                        "credencial": "",
                        "webhook_url": p["webhook"],
                        "titulo": ficha.titulo,
                        "texto": p["mensagem"],
                    },
                )
            )
        else:
            passos.append(
                _passo(
                    "slack",
                    "Avisar no Slack",
                    "S",
                    {"credencial": "", "webhook_url": p["webhook"], "texto": p["mensagem"]},
                )
            )
        return _grafo(passos)

    return montar


_CANAIS = {
    "email": "E-mail",
    "whatsapp": "WhatsApp",
    "teams": "Teams",
    "slack": "Slack",
}
_DISPARO = {
    "email": "Envia e-mail",
    "whatsapp": "Envia WhatsApp (template oficial)",
    "teams": "Avisa a equipe no Teams",
    "slack": "Avisa a equipe no Slack",
}


def compilar(fichas: list[Ficha]) -> tuple[list[dict], dict[str, tuple], dict[str, dict]]:
    """Gera ``(modelos, montadores, origens)`` no formato de ``modelos_prontos``."""
    modelos: list[dict[str, Any]] = []
    montadores: dict[str, tuple] = {}
    origens: dict[str, dict] = {}
    ids: set[str] = set()
    for ficha in fichas:
        if ficha.id in ids:
            raise ValueError(f"Ficha repetida: {ficha.id}")
        ids.add(ficha.id)
        canais = ("email", "whatsapp") if ficha.publico == "cliente" else ("teams", "slack")
        passos = [ficha.passo or ficha.titulo]
        if ficha.publico == "cliente" and ficha.contato == "cliente":
            passos.append("Busca os dados do cliente")
        origens[ficha.id] = _origens(ficha)
        montar = _montador(ficha)
        for canal in canais:
            modelo_id = f"{ficha.id}-{canal}"
            whatsapp = None
            if canal == "whatsapp":
                nome, categoria, corpo, _variaveis = ficha.whatsapp
                whatsapp = {"nome": nome, "categoria": categoria, "corpo": corpo}
            modelos.append(
                {
                    "id": modelo_id,
                    "situacao": ficha.id,
                    "area": ficha.area,
                    "titulo": ficha.titulo,
                    "descricao": ficha.descricao,
                    "canal": canal if ficha.publico == "cliente" else "equipe",
                    "canal_nome": _CANAIS[canal],
                    "gatilho": "Banco de dados",
                    "passos": [*passos, _DISPARO[canal]],
                    "parametros": _parametros(ficha, canal),
                    "whatsapp_template": whatsapp,
                    # Para o motor de intenção: quando dispara e em que unidade.
                    "modo_gatilho": ficha.gatilho.modo,
                    "prazo": (
                        {
                            "quando": ficha.gatilho.quando,
                            "unidade": ficha.gatilho.unidade,
                            "parametro": "quantidade",
                        }
                        if ficha.gatilho.modo == "prazo"
                        else None
                    ),
                    "publico": ficha.publico,
                    "agenda": ficha.gatilho.frequencia or None,
                }
            )
            montadores[modelo_id] = (montar, canal)
    return modelos, montadores, origens
