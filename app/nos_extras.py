"""Nós novos do catálogo: repetição, jornadas, marketing, lojas e Lagoa.

``para_cada``, ``esperar`` e ``iniciar_fluxo`` são executados pelo motor (``engine``);
os demais passam por :func:`executar`.
"""

from __future__ import annotations

from typing import Any

from . import lagoa, lojas, lojas_gatilhos, marketing


def _campo(nome: str, rotulo: str, tipo: str = "text", **extras: Any) -> dict[str, Any]:
    campo = {
        "nome": nome,
        "rotulo": rotulo,
        "tipo": tipo,
        "placeholder": extras.get("placeholder", ""),
        "ajuda": extras.get("ajuda", ""),
        "opcoes": extras.get("opcoes", []),
        "padrao": extras.get("padrao", ""),
        "obrigatorio": extras.get("obrigatorio", False),
    }
    if extras.get("acoes"):
        campo["mostrar_se"] = {"acao": extras["acoes"]}
    return campo


def _no(
    tipo: str,
    nome: str,
    conjunto: str,
    icone: str,
    cor: str,
    descricao: str,
    campos: list[dict[str, Any]],
    *,
    entradas: int = 1,
    saidas: int = 1,
    logo: str = "generico",
    categoria: str | None = None,
    **extras: Any,
) -> dict[str, Any]:
    return {
        "tipo": tipo,
        "nome": nome,
        "categoria": categoria or conjunto,
        "conjunto": conjunto,
        "icone": icone,
        "cor": cor,
        "descricao": descricao,
        "docs": extras.get("docs", ""),
        "entradas": entradas,
        "saidas": saidas,
        "campos": campos,
        "logo": f"/static/img/logos/{logo}.svg",
        **{k: v for k, v in extras.items() if k != "docs"},
    }


CONECTORES: list[dict[str, Any]] = [
    _no(
        "para_cada",
        "Para cada item",
        "Lógica",
        "↻",
        "#1F5FD1",
        "Repete os passos da saída 1 para cada item da lista ({{ item }}, {{ indice }}). "
        "A saída 2 continua depois, com os resultados.",
        [
            _campo(
                "lista",
                "Lista",
                obrigatorio=True,
                placeholder="{{ ultimo.linhas }}",
                ajuda="Lista de um passo anterior (ou texto separado por vírgula).",
            ),
            _campo("limite", "Máximo de itens", "number", padrao=100),
        ],
        saidas=2,
        logo="transformar",
    ),
    _no(
        "escolher",
        "Escolher caminho",
        "Lógica",
        "⑂",
        "#FFD84D",
        "Até 4 caminhos pelo valor de um campo (saídas 1 a 4); a saída 5 é o 'senão'.",
        [
            _campo("valor", "Valor", obrigatorio=True, placeholder="{{ entrada.status }}"),
            _campo(
                "casos",
                "Casos (separados por vírgula)",
                placeholder="pago, enviado, entregue, cancelado",
                ajuda="O 1º caso vai para a saída 1, o 2º para a saída 2...",
            ),
        ],
        saidas=5,
        logo="condicao",
    ),
    _no(
        "esperar",
        "Esperar (jornada)",
        "Jornadas",
        "⏳",
        "#9B6B43",
        "Pausa este contato por minutos, horas ou dias e continua sozinho depois. "
        "Pode sair da jornada se o contato comprar.",
        [
            _campo("quantidade", "Quanto tempo", "number", padrao=3),
            _campo(
                "unidade", "Unidade", "select", opcoes=["minutos", "horas", "dias"], padrao="dias"
            ),
            _campo(
                "contato",
                "Contato da jornada",
                placeholder="{{ entrada.email }}",
                ajuda="E-mail ou telefone: usado para sair ao comprar ou ao se descadastrar.",
            ),
            _campo(
                "sair_se_converteu", "Sair da jornada se o contato comprar", "checkbox", padrao=True
            ),
        ],
        logo="clock",
    ),
    _no(
        "iniciar_fluxo",
        "Iniciar outro fluxo",
        "Jornadas",
        "⤳",
        "#1F5FD1",
        "Roda outro fluxo com a entrada que você montar. Use dentro de 'Para cada item' "
        "para abrir uma jornada por contato.",
        [
            _campo(
                "workflow_id",
                "Fluxo",
                "workflow",
                obrigatorio=True,
                ajuda="ID do fluxo a iniciar (aparece na URL do fluxo).",
            ),
            _campo(
                "entrada", "Entrada (JSON)", "textarea", placeholder='{"email": "{{ item.email }}"}'
            ),
        ],
        logo="play",
    ),
    _no(
        "sair_jornada",
        "Tirar da jornada",
        "Jornadas",
        "⏏",
        "#C0392B",
        "Encerra as esperas em andamento de um contato (em todos os fluxos ou só em um).",
        [
            _campo("contato", "Contato", obrigatorio=True, placeholder="{{ entrada.email }}"),
            _campo("workflow_id", "Só neste fluxo (opcional)", "workflow"),
        ],
        logo="stop",
    ),
    _no(
        "registrar_conversao",
        "Registrar conversão",
        "Marketing",
        "★",
        "#E0A400",
        "Marca que o contato comprou (ou converteu). Entra nas métricas e tira o contato "
        "das jornadas com 'sair se comprar'.",
        [
            _campo("contato", "Contato", obrigatorio=True, placeholder="{{ entrada.email }}"),
            _campo("valor", "Valor (R$)", placeholder="{{ entrada.total }}"),
            _campo("referencia", "Referência", placeholder="pedido {{ entrada.id }}"),
        ],
        logo="variavel",
    ),
    _no(
        "verificar_supressao",
        "Pode receber marketing?",
        "Marketing",
        "⛔",
        "#C0392B",
        "Confere a lista de descadastros (LGPD). Saída 1: pode receber; saída 2: pediu para sair.",
        [
            _campo("canal", "Canal", "select", opcoes=["email", "whatsapp"], padrao="email"),
            _campo("contato", "Contato", obrigatorio=True, placeholder="{{ entrada.email }}"),
        ],
        saidas=2,
        logo="condicao",
    ),
    _no(
        "gatilho_whatsapp",
        "Mensagem no WhatsApp",
        "Gatilhos",
        "💬",
        "#25D366",
        "Roda quando um cliente manda mensagem para o seu número (webhook oficial da Meta). "
        "Entrada: de, nome, texto, tipo.",
        [
            _campo(
                "palavra_chave",
                "Só se a mensagem contiver",
                placeholder="orçamento",
                ajuda="Vazio = qualquer mensagem.",
            )
        ],
        entradas=0,
        logo="whatsapp",
        categoria="Gatilhos",
    ),
    _no(
        "gatilho_lagoa",
        "Evento da Lagoa",
        "Gatilhos",
        "🌊",
        "#1FA463",
        "Roda quando um robô da Lagoa falha, conclui, passa do SLA ou pede aprovação. Na Lagoa, "
        "crie um aviso webhook para /api/lagoa/eventos/<id deste fluxo> com o mesmo segredo.",
        [
            _campo(
                "segredo",
                "Segredo do webhook",
                "password",
                obrigatorio=True,
                ajuda="O mesmo do aviso na Lagoa; o Cloud confere a assinatura.",
            ),
            _campo("eventos", "Eventos (vazio = todos)", placeholder="job_falhou, job_concluido"),
        ],
        entradas=0,
        logo="webhook",
        categoria="Gatilhos",
    ),
    _no(
        "gatilho_loja",
        "Evento da loja",
        "Gatilhos",
        "🛒",
        "#1FA463",
        "Roda quando a loja avisa: pedido criado, pago, enviado, entregue... Copie o endereço do "
        "webhook no painel do nó e cadastre na loja (ou use 'Registrar na loja').",
        [
            _campo(
                "plataforma",
                "Plataforma",
                "select",
                opcoes=list(lojas_gatilhos.PLATAFORMAS),
                padrao="nuvemshop",
            ),
            _campo(
                "credencial",
                "Credencial da loja",
                "credencial",
                ajuda="Precisa do client_secret do app (no Mercado Pago, segredo_webhook) para "
                "conferir a assinatura. Tiny, VTEX e Mercado Livre não assinam.",
            ),
            _campo(
                "eventos",
                "Só estes eventos (vazio = todos)",
                placeholder="order/paid, order/fulfilled",
                ajuda="Nuvemshop: order/paid · Shopify: orders/paid · Bling: order.created · "
                "Melhor Envio: order.posted · Mercado Pago: payment.updated · VTEX: "
                "payment-approved · Tiny: atualizacao_situacao_pedido.",
            ),
        ],
        entradas=0,
        logo="webhook",
        categoria="Gatilhos",
    ),
    _no(
        "lagoa",
        "Lagoa (robôs)",
        "Capivara",
        "🌊",
        "#1FA463",
        "Dispara um robô na Lagoa, consulta ou espera o job terminar.",
        [
            _campo("acao", "Ação", "select", opcoes=lagoa.ACOES, padrao="disparar_job"),
            _campo("credencial", "Credencial", "credencial", obrigatorio=True),
            _campo(
                "processo", "Automação (nome na Lagoa)", acoes=["disparar_job"], obrigatorio=True
            ),
            _campo(
                "entrada",
                "Entrada do robô (JSON)",
                "textarea",
                acoes=["disparar_job"],
                placeholder='{"pedido": "{{ entrada.id }}"}',
            ),
            _campo(
                "job_id",
                "Nº do job",
                acoes=["consultar_job", "esperar_job"],
                placeholder="{{ ultimo.job_id }}",
            ),
            _campo(
                "tempo_max", "Esperar no máximo (s)", "number", padrao=120, acoes=["esperar_job"]
            ),
        ],
        credencial_tipo="lagoa",
        modelo_credencial={"url": "https://lagoa.suaempresa.com.br", "token": "capi_..."},
        docs="https://github.com/capivara-rpa/capivara",
        logo="lagoa",
    ),
]

for _tipo, _loja in lojas.LOJAS.items():
    _acoes = list(_loja["acoes"])
    _com_id = [a for a, d in _loja["acoes"].items() if d[2]]
    _com_id2 = [a for a, d in _loja["acoes"].items() if d[3]]
    _rotulos_id = sorted({d[2] for d in _loja["acoes"].values() if d[2]})
    _campos = [
        _campo("acao", "Ação", "select", opcoes=_acoes, padrao=_acoes[0]),
        _campo("credencial", "Credencial", "credencial", obrigatorio=True),
        _campo("id", " / ".join(_rotulos_id) or "ID", acoes=_com_id),
        _campo(
            "id2",
            " / ".join(sorted({d[3] for d in _loja["acoes"].values() if d[3]})) or "ID 2",
            acoes=_com_id2,
        ),
        _campo("consulta", "Filtros (JSON)", "textarea", placeholder='{"status": "open"}'),
        _campo(
            "corpo",
            "Corpo (JSON)",
            "textarea",
            ajuda="Formato da API da loja. Algumas ações montam o corpo pelos campos abaixo.",
        ),
    ]
    if _tipo == "mercado_pago":
        _campos += [
            _campo("valor", "Valor (R$)", acoes=["criar_pix"], placeholder="{{ entrada.total }}"),
            _campo("descricao", "Descrição", acoes=["criar_pix"]),
            _campo(
                "email", "E-mail do pagador", acoes=["criar_pix"], placeholder="{{ entrada.email }}"
            ),
        ]
    if _tipo in {"brevo", "sendgrid"}:
        _campos += [
            _campo("para", "Para", acoes=["enviar_email"], placeholder="{{ entrada.email }}"),
            _campo("assunto", "Assunto", acoes=["enviar_email"]),
            _campo("html", "Conteúdo (HTML)", "textarea", acoes=["enviar_email"]),
        ]
    CONECTORES.append(
        _no(
            _tipo,
            _loja["nome"],
            "Lojas",
            "🛒",
            _loja["cor"],
            _loja["descricao"],
            _campos,
            credencial_tipo=_tipo,
            modelo_credencial=_loja["credencial"],
            docs=_loja["docs"],
            logo=f"loja-{_tipo}",
        )
    )

TIPOS = {item["tipo"] for item in CONECTORES} - {"para_cada", "esperar", "iniciar_fluxo"}


def _contato(valor: Any) -> str:
    texto = str(valor or "").strip()
    if not texto:
        raise ValueError("Informe o contato.")
    return texto


def executar(
    tipo: str, config: dict[str, Any], contexto: dict[str, Any], credencial: Any
) -> dict[str, Any]:
    if tipo in {"gatilho_whatsapp", "gatilho_lagoa", "gatilho_loja"}:
        return {"gatilho": tipo, "entrada": contexto.get("entrada", {})}
    if tipo == "escolher":
        valor = str(config.get("valor") if config.get("valor") is not None else "").strip().lower()
        casos = [c.strip().lower() for c in str(config.get("casos") or "").split(",") if c.strip()][
            :4
        ]
        saida = casos.index(valor) + 1 if valor in casos else 5
        return {
            "valor": valor,
            "casos": casos,
            "saida": saida,
            "caminho": casos[saida - 1] if saida <= len(casos) else "senão",
        }
    if tipo == "registrar_conversao":
        workflow = (contexto.get("workflow") or {}).get("id")
        registro = marketing.registrar_conversao(
            _contato(config.get("contato")),
            config.get("valor"),
            workflow_id=workflow,
            origem="fluxo",
            referencia=str(config.get("referencia") or ""),
        )
        return {"conversao": registro}
    if tipo == "verificar_supressao":
        canal = str(config.get("canal") or "email")
        bloqueado = marketing.suprimido(canal, _contato(config.get("contato")))
        return {"resultado": not bloqueado, "descadastrado": bloqueado}
    if tipo == "sair_jornada":
        from . import jornadas

        total = jornadas.cancelar(
            contato=_contato(config.get("contato")),
            workflow_id=str(config.get("workflow_id") or "") or None,
        )
        return {"esperas_encerradas": total}
    if tipo == "lagoa":
        return lagoa.executar_lagoa(config, credencial(config.get("credencial")))
    if tipo in lojas.TIPOS:
        from . import oauth_lojas

        nome = str(config.get("credencial") or "")
        dados = credencial(nome)
        if nome and dados:
            dados = oauth_lojas.renovar_se_preciso(nome, tipo, dados)
        return lojas.executar_loja(tipo, config, dados)
    raise ValueError(f"Tipo de nó desconhecido: {tipo}")
