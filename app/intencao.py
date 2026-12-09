"""Entende uma frase ("avisar no WhatsApp quando a fatura vencer") e sugere modelos.

Sem IA: só regras e palavras-chave, de graça e previsível.

1. **Normaliza** o texto (minúsculas, sem acento, sem pontuação) e reduz cada palavra a uma
   raiz curta, depois de trocar sinônimos por um conceito (boleto/conta/mensalidade → fatura).
2. **Extrai** canal (e-mail, WhatsApp, Teams, Slack), prazo (número + unidade + antes/depois),
   valor de status ("quando virar enviado") e público (cliente ou equipe).
3. **Pontua** cada situação do catálogo pelas raízes em comum (pesadas por raridade, como num
   TF-IDF) e ajusta pelo público e pelo prazo. Devolve as 3 melhores, com o modelo do canal
   pedido e os parâmetros já preenchidos (ex.: ``dias = 5``).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache
from typing import Any

from . import modelos_prontos

# Palavras que não ajudam a escolher o modelo.
_VAZIAS = set(
    """
    a o as os um uma uns umas de da do das dos em no na nos nas para pra pro pros pras por
    com sem que quando quanto se e ou mas como mais menos muito ja nao sim eu voce voces ele
    ela eles elas meu minha meus minhas seu sua seus suas nosso nossa lhe isso isto esse essa
    este esta aquele aquela ao aos quero queria preciso gostaria poder pode fazer faca criar
    automatizar automacao automatico automaticamente fluxo sempre toda todo todos todas cada
    vez vezes alguem algum alguma ser estar ficar tem ter quer deve mesmo ate apos depois antes
    entao tambem so somente apenas manda mandar enviar envia envie avisar avisa avise aviso
    notificar notifica notificacao mensagem mensagens lembrar lembra lembrete
    assim for forem estiver estiverem tiver tiverem
    """.split()  # noqa: SIM905 - lista longa fica legível assim
)

# Conceitos: qualquer palavra que comece com um destes prefixos vira o conceito.
_CONCEITOS: dict[str, tuple[str, ...]] = {
    "fatura": (
        "fatur",
        "boleto",
        "cobranc",
        "cobrar",
        "conta",
        "mensalid",
        "parcela",
        "debito",
        "titulo",
    ),
    "pagou": ("pago", "paga", "pagou", "pagament", "quitad", "quitou", "recebid", "recebimento"),
    "vencido": ("vencid", "atrasad", "atraso", "inadimpl", "devend", "devedor"),
    "vencer": ("vence", "vencer", "venciment", "validade", "expira", "expirar", "expirando"),
    "pedido": ("pedid", "compra", "comprou", "encomenda", "venda"),
    "cliente": ("client", "consumidor", "comprador"),
    "entregue": ("entregue", "entregues"),
    "rastreio": ("rastre", "tracking", "postad", "postag", "correio", "despach", "enviad"),
    "entrega": ("entreg", "frete", "transportad", "motoboy", "rota"),
    "chamado": ("chamad", "ticket", "suporte", "protocolo", "reclama", "solicitac"),
    "consulta": (
        "consult",
        "paciente",
        "medic",
        "clinica",
        "dentist",
        "horario",
        "agend",
        "reserva",
        "sessao",
    ),
    "exame": ("exame", "laudo", "resultado"),
    "aluno": ("alun", "estudant", "escola", "curso", "turma", "aula", "matricul"),
    "colaborador": ("colaborad", "funcionari", "empregad", "admiss", "contratad"),
    "candidato": ("candidat", "vaga", "entrevist", "curricul", "recrutament", "selecao"),
    "imovel": (
        "imovel",
        "imoveis",
        "aluguel",
        "alugueis",
        "inquilin",
        "locacao",
        "locatari",
        "apartamento",
        "casa",
    ),
    "lead": ("lead", "interessad", "prospect", "oportunidad", "contato"),
    "orcamento": ("orcament", "proposta", "cotacao"),
    "carrinho": ("carrinho", "abandon", "checkout"),
    "assinatura": ("assinatur", "assinante", "plano", "recorrenc", "renova"),
    "planilha": ("planilh", "sheets", "excel"),
    "informativo": (
        "informativ",
        "newsletter",
        "comunicad",
        "novidade",
        "boletim",
        "campanha",
        "promoc",
        "oferta",
        "divulg",
        "noticia",
        "news",
    ),
    "banco": ("banco", "tabela", "registro", "sistema", "erp"),
    "novo": (
        "novo",
        "nova",
        "novos",
        "novas",
        "cadastr",
        "criad",
        "inserid",
        "entrou",
        "abert",
        "abrir",
        "abriu",
    ),
    "erro": ("erro", "falha", "falhou", "bug", "excecao"),
    "estoque": ("estoque", "esgot", "produto", "reposic"),
    "nota": ("nota", "nfe", "danfe", "fiscal"),
    "avaliacao": ("avalia", "nps", "satisfac", "opiniao", "estrela", "review", "pesquisa"),
    "cancelado": ("cancel", "desist"),
    "evento": ("evento", "inscric", "inscrit", "palestra", "webinar", "workshop"),
    "aniversario": ("aniversari",),
    "pix": ("pix",),
    "contrato": ("contrat",),
    "documento": ("document", "aso", "cnh", "certificac"),
    "ferias": ("ferias",),
    "treinamento": ("treinament", "capacitac"),
    "veiculo": ("veicul", "carro", "revisao", "oficina", "placa"),
    "vacina": ("vacin", "dose"),
    "cupom": ("cupom", "cupons", "desconto"),
    "certificado": ("certificad",),
    "falta": ("falta", "faltou", "ausenc"),
    "retirada": ("retira", "retirar", "buscar"),
    "reembolso": ("reembols", "estorn", "devoluc", "devolv"),
}
_CANAIS = {
    "whatsapp": ("whats", "zap", "wpp", "wa"),
    "email": ("email", "mail", "correio"),
    "teams": ("teams",),
    "slack": ("slack",),
}
_EQUIPE = (
    "equipe",
    "time",
    "gestor",
    "gerente",
    "supervisor",
    "comercial",
    "vendedor",
    "ti",
    "interno",
    "interna",
    "responsavel",
    "canal",
    "grupo",
    "operacao",
    "expedicao",
)
_ANTES = (
    "antes",
    "faltando",
    "falta",
    "faltam",
    "proximo",
    "proxima",
    "vai",
    "vence em",
    "vencer em",
    "amanha",
    "vespera",
    "chegando",
)
_DEPOIS = (
    "depois",
    "apos",
    "ha",
    "atras",
    "atrasad",
    "vencid",
    "sem resposta",
    "parado",
    "passou",
    "passaram",
    "sem pagar",
    "nao pago",
    "nao pagou",
    "aguardando",
)
_UNIDADES = {
    "minuto": "minutos",
    "minutos": "minutos",
    "min": "minutos",
    "hora": "horas",
    "horas": "horas",
    "h": "horas",
    "hs": "horas",
    "dia": "dias",
    "dias": "dias",
    "semana": "semanas",
    "semanas": "semanas",
    "mes": "meses",
    "meses": "meses",
}
_NUMEROS = {
    "um": 1,
    "uma": 1,
    "dois": 2,
    "duas": 2,
    "tres": 3,
    "quatro": 4,
    "cinco": 5,
    "seis": 6,
    "sete": 7,
    "oito": 8,
    "nove": 9,
    "dez": 10,
    "quinze": 15,
    "trinta": 30,
}
PESO_EXEMPLOS = 0.2
PESO_VIZINHO = 2.0
AJUSTE = 1.0  # escala dos bônus de prazo/agenda
PESO_DIRECAO = 2.5
PESO_NOVO = 1.0
IDF_DESCONHECIDA = 2.5  # palavra que nenhum modelo usa: pesa, mas não casa com nada
_PISTAS_DEPOIS = (
    " sem resposta",
    " sem retorno",
    " parad",
    " atrasad",
    " vencid",
    " sem pagar",
    " nao pago",
    " nao pagou",
    " nao respond",
    " aguardando",
    " esquecid",
    " travad",
    " sumid",
    " ha ",
    " faz ",
    " passou",
    " depois que",
    " apos ",
)
_PISTAS_ANTES = (
    " vai vencer",
    " vai expirar",
    " perto de",
    " antes de",
    " antes do",
    " antes da",
    " vencendo",
    " expirando",
    " acabando",
    " terminando",
    " chegando",
    " vespera",
    " amanha",
    " proxim",
    " se aproximando",
    " antes que",
)
_PISTAS_NOVO = (
    "novo",
    "nova",
    "novos",
    "novas",
    "entrou",
    "entrar",
    "cair",
    "chegar",
    "chegou",
    "criado",
    "criada",
    "gerado",
    "gerada",
    "emitido",
    "emitida",
    "cadastrou",
    "assinou",
    "abriu",
    "inscreveu",
    "assim que",
)
_EM_SEGUNDOS = {"minutos": 60, "horas": 3600, "dias": 86400, "semanas": 604800, "meses": 2592000}


def normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFD", str(texto or "").lower())
    sem_acento = "".join(c for c in sem_acento if unicodedata.category(c) != "Mn")
    sem_acento = sem_acento.replace("e-mail", "email")
    # Horários sobrevivem à limpeza: "14:30" → "14h30".
    sem_acento = re.sub(r"\b(\d{1,2}):(\d{2})\b", r"\1h\2", sem_acento)
    return re.sub(r"[^a-z0-9]+", " ", sem_acento).strip()


def _conceito(palavra: str) -> str:
    for conceito, prefixos in _CONCEITOS.items():
        if palavra.startswith(prefixos):
            return conceito
    return palavra[:6]


def raizes(texto: str) -> list[str]:
    return [
        _conceito(palavra)
        for palavra in normalizar(texto).split()
        if len(palavra) > 2 and palavra not in _VAZIAS and not palavra.isdigit()
    ]


# --------------------------------------------------------------------------- extração


_SEMANA = {
    "segunda": "seg",
    "terca": "ter",
    "quarta": "qua",
    "quinta": "qui",
    "sexta": "sex",
    "sabado": "sab",
    "domingo": "dom",
}


def _agenda(t: str) -> tuple[dict[str, Any] | None, str]:
    """Recorrência ("todo dia 5", "toda segunda", "todos os dias às 9h") e o texto sem ela."""
    agenda: dict[str, Any] | None = None
    achado = re.search(r"\b(?:as|a partir das|por volta das)\s+(\d{1,2})(?:\s*h(\d{2})?)?\b", t)
    if not achado:
        achado = re.search(r"\b(\d{1,2})h(\d{2})?\b", t)
    hora = None
    if achado:
        minutos = next((g for g in achado.groups()[1:] if g), "00")
        if int(achado.group(1)) <= 23:
            hora = f"{int(achado.group(1)):02d}:{minutos}"
            t = t.replace(achado.group(0), " ")
    mensal = re.search(
        r"\b(?:todo|todos os|cada|no)\s+dia\s+(\d{1,2})\b"
        r"|\bdia\s+(\d{1,2})\s+(?:de\s+)?(?:todo|cada)\s+mes",
        t,
    )
    semanal = re.search(
        r"\b(?:toda|todas as|cada|nas|as)\s+(segunda|terca|quarta|quinta|sexta|sabado|domingo)", t
    )
    if mensal:
        agenda = {"frequencia": "mensal", "dia": int(mensal.group(1) or mensal.group(2))}
        t = t.replace(mensal.group(0), " ")
    elif semanal:
        agenda = {"frequencia": "semanal", "dia": _SEMANA[semanal.group(1)]}
        t = t.replace(semanal.group(0), " ")
    elif re.search(r"\b(todos os dias|todo dia|diariamente|diario)\b", t):
        agenda = {"frequencia": "diario", "dia": None}
    elif re.search(r"\b(mensal|mensalmente|todo mes|uma vez por mes)\b", t):
        agenda = {"frequencia": "mensal", "dia": None}
    elif re.search(r"\b(semanal|semanalmente|toda semana|uma vez por semana)\b", t):
        agenda = {"frequencia": "semanal", "dia": None}
    if agenda is not None:
        agenda["hora"] = hora
    return agenda, t


def extrair(texto: str) -> dict[str, Any]:
    t = f" {normalizar(texto)} "
    agenda, t = _agenda(t)
    t = f" {t} "
    palavras = t.split()
    canal = next(
        (
            nome
            for nome, prefixos in _CANAIS.items()
            if any(p.startswith(prefixos) for p in palavras)
        ),
        None,
    )
    publico = (
        "equipe" if canal in ("teams", "slack") or any(f" {p} " in t for p in _EQUIPE) else None
    )
    if publico is None and any(p.startswith("client") for p in palavras):
        publico = "cliente"

    prazo = None
    numero = r"(\d+|" + "|".join(_NUMEROS) + r")"
    unidade = r"(" + "|".join(sorted(_UNIDADES, key=len, reverse=True)) + r")\b"
    achado = re.search(numero + r"\s*" + unidade, t)
    if achado:
        bruto = achado.group(1)
        quantidade = int(bruto) if bruto.isdigit() else _NUMEROS[bruto]
        prazo = {"quantidade": quantidade, "unidade": _UNIDADES[achado.group(2)]}
    elif " amanha " in t or " vespera " in t or " dia anterior " in t:
        prazo = {"quantidade": 1, "unidade": "dias"}
    elif " hoje " in t or " no dia " in t:
        prazo = {"quantidade": 0, "unidade": "dias"}
    quando = None
    if any(f" {p} " in t or f" {p}" in t for p in _DEPOIS):
        quando = "depois"
    if any(f" {p} " in t for p in _ANTES):
        quando = "antes"
    if prazo is not None:
        prazo["quando"] = quando
    # Pistas sem número: "sem resposta", "vencida", "parado" = depois; "vai vencer" = antes.
    for pista in _PISTAS_DEPOIS:
        if pista in t:
            quando = quando or "depois"
    for pista in _PISTAS_ANTES:
        if pista in t:
            quando = "antes"
    novo_registro = any(f" {p} " in t for p in _PISTAS_NOVO)
    # Sentido da cópia: quem vem primeiro, com "para/pro/no" entre os dois, é a origem.
    fluxo_dados = None
    achado = re.search(
        r"\b(planilh\w*|sheets|excel|banco|tabela|sistema)\b.*?\b(para|pro|pra|no|na|ao|dentro)"
        r"\b.*?\b(planilh\w*|sheets|excel|banco|tabela|sistema)\b",
        t,
    )
    if achado:
        origem = (
            "planilha" if achado.group(1).startswith(("planilh", "sheets", "excel")) else "banco"
        )
        destino = (
            "planilha" if achado.group(3).startswith(("planilh", "sheets", "excel")) else "banco"
        )
        if origem != destino:
            fluxo_dados = f"{origem}-para-{destino}"

    status = None
    # Só verbos explícitos de mudança: "estiver vencida" ou "for enviado" não viram filtro.
    gatilhos = ("virar", "virou", "mudar", "mudou", "status")
    for achado in re.finditer(
        # Lookahead: "status virar enviado" também testa "virar enviado".
        r"\b(?:" + "|".join(gatilhos) + r")\s+(?=(?:como\s+|para\s+)?([a-z_]{3,}))",
        t,
    ):
        valor = achado.group(1)
        if valor not in _VAZIAS and valor not in gatilhos:
            status = valor
            break
    if agenda is not None:
        prazo = None  # "todo dia 5" é recorrência, não prazo
    return {
        "canal": canal,
        "publico": publico,
        "prazo": prazo,
        "status": status,
        "agenda": agenda,
        "quando": quando,
        "novo": novo_registro,
        "fluxo_dados": fluxo_dados,
    }


# --------------------------------------------------------------------------- índice


@lru_cache(maxsize=1)
def _indice() -> tuple[dict[str, dict[str, Any]], dict[str, float]]:
    return construir_indice()


@lru_cache(maxsize=1)
def _raizes_variacoes() -> dict[str, dict[frozenset[str], tuple[str, ...]]]:
    """Raízes das frases geradas (``intencao_variacoes``), calculadas uma vez só.

    Muitas frases geradas viram o mesmo conjunto de raízes (só muda o molde ou o canal):
    guarda cada conjunto uma vez, com as frases que o produzem.
    """
    from .intencao_variacoes import CANAIS, CANAIS_EQUIPE, MOLDES, gerar_frases

    # Palavras que vêm só do molde ("assim que", "pelo") ou do canal ("no whats") não dizem
    # nada sobre a situação: saem do conjunto.
    ruido = set(_CANAIS)
    for texto in (*MOLDES, *CANAIS, *CANAIS_EQUIPE):
        ruido.update(raizes(texto.format(g="", a="")))
    resultado: dict[str, dict[frozenset[str], tuple[str, ...]]] = {}
    for situacao, frases in gerar_frases().items():
        grupos: dict[frozenset[str], list[str]] = defaultdict(list)
        for frase in frases:
            grupos[frozenset(raizes(frase)) - ruido].append(frase)
        resultado[situacao] = {conjunto: tuple(lista) for conjunto, lista in grupos.items()}
    return resultado


def construir_indice(
    excluir: tuple[str, str] | None = None,
    variacoes: bool = True,
    excluir_variacoes: frozenset[str] = frozenset(),
) -> tuple[dict[str, dict[str, Any]], dict[str, float]]:
    """Situações (uma por grupo de canais) com as raízes de título, descrição, passos e frases.

    ``excluir=(situacao, frase)`` tira uma frase de exemplo: serve para medir o acerto em
    frases que o motor nunca viu (avaliação "deixa um de fora"). ``variacoes=False`` deixa de
    fora as frases geradas e ``excluir_variacoes`` tira algumas delas (pelo texto).
    """
    from .intencao_frases import FRASES as FRASES_BASE

    FRASES = {**FRASES_BASE, **modelos_prontos.FRASES_COMUNIDADE}

    situacoes: dict[str, dict[str, Any]] = {}
    for modelo in modelos_prontos.MODELOS:
        item = situacoes.setdefault(
            modelo["situacao"],
            {
                "situacao": modelo["situacao"],
                "titulo": modelo["titulo"],
                "descricao": modelo["descricao"],
                "area": modelo["area"],
                "publico": modelo.get("publico", "cliente"),
                "prazo": modelo.get("prazo"),
                "agenda": modelo.get("agenda"),
                "modo": modelo.get("modo_gatilho", "novo"),
                "variantes": [],
            },
        )
        item["variantes"].append(
            {"id": modelo["id"], "canal": modelo["canal"], "canal_nome": modelo["canal_nome"]}
        )
    documentos = defaultdict(int)
    for item in situacoes.values():
        passos = next(
            m["passos"] for m in modelos_prontos.MODELOS if m["situacao"] == item["situacao"]
        )
        modelo = next(m for m in modelos_prontos.MODELOS if m["situacao"] == item["situacao"])
        # Rótulos das colunas dizem muito: "Coluna do vencimento", "Data de fim do contrato".
        colunas = [p["rotulo"] for p in modelo["parametros"] if p.get("coluna")]
        texto = " ".join(
            [item["titulo"], item["titulo"], item["descricao"], item["area"], *passos, *colunas]
        )
        item["raizes"] = set(raizes(texto))
        item["tem_status_alvo"] = any(p["nome"] == "status_alvo" for p in modelo["parametros"])
        item["raizes_titulo"] = set(raizes(item["titulo"]))
        frases = [
            frase
            for frase in FRASES.get(item["situacao"], [])
            if excluir is None or (item["situacao"], frase) != excluir
        ]
        item["frases"] = [set(raizes(frase)) - set(_CANAIS) for frase in frases]
        if variacoes:
            for conjunto, origem in _raizes_variacoes().get(item["situacao"], {}).items():
                if conjunto and not excluir_variacoes.issuperset(origem):
                    item["frases"].append(set(conjunto))
        item["raizes_exemplos"] = set().union(*item["frases"]) if item["frases"] else set()
        item["doc"] = item["raizes"] | item["raizes_exemplos"]
        for raiz in item["raizes"] | item["raizes_exemplos"]:
            documentos[raiz] += 1
    total = len(situacoes)
    idf = {raiz: math.log(1 + total / qtd) for raiz, qtd in documentos.items()}
    return situacoes, idf


def _cos(a: set[str], b: set[str], idf: dict[str, float]) -> float:
    comuns = a & b
    if not comuns:
        return 0.0

    def norma(conjunto: set[str]) -> float:
        return math.sqrt(sum(idf.get(r, IDF_DESCONHECIDA) ** 2 for r in conjunto)) or 1.0

    return sum(idf.get(r, IDF_DESCONHECIDA) ** 2 for r in comuns) / (norma(a) * norma(b))


def _variante(item: dict[str, Any], canal: str | None) -> dict[str, Any]:
    variantes = item["variantes"]
    if canal:
        for variante in variantes:
            if variante["canal_nome"].lower().replace("-", "") == canal or variante["id"].endswith(
                f"-{canal}"
            ):
                return variante
    return variantes[0]


def _preenchimento(item: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
    valores: dict[str, Any] = {}
    prazo_modelo, prazo = item.get("prazo"), dados.get("prazo")
    if prazo_modelo and prazo:
        segundos = prazo["quantidade"] * _EM_SEGUNDOS[prazo["unidade"]]
        alvo = _EM_SEGUNDOS.get(prazo_modelo["unidade"], 86400)
        convertido = segundos / alvo
        valores[prazo_modelo["parametro"]] = max(0, round(convertido)) if convertido else 0
    agenda = dados.get("agenda")
    if agenda and item.get("agenda"):
        if agenda.get("hora"):
            valores["hora"] = agenda["hora"]
        if agenda.get("dia") is not None and agenda["frequencia"] == item["agenda"]:
            valores["dia_mes" if item["agenda"] == "mensal" else "dia_semana"] = agenda["dia"]
    # Só em modelos de "o status mudou" (nunca nos de prazo, onde o filtro é outro).
    if dados.get("status") and not prazo_modelo and item.get("tem_status_alvo"):
        valores["status_alvo"] = dados["status"]
    return valores


def sugerir(
    texto: str,
    limite: int = 3,
    indice: tuple[dict[str, dict[str, Any]], dict[str, float]] | None = None,
) -> dict[str, Any]:
    dados = extrair(texto)
    pedido = set(raizes(texto)) - set(_CANAIS)
    situacoes, idf = indice or _indice()
    ranking = []
    for item in situacoes.values():
        comuns = pedido & item["raizes"]
        dos_exemplos = (pedido & item["raizes_exemplos"]) - comuns
        if not comuns and not dos_exemplos:
            continue
        # Palavras do título, da descrição, dos passos e das colunas do modelo.
        pontos = sum(idf.get(raiz, 0.5) for raiz in comuns)
        pontos += 0.5 * sum(idf.get(raiz, 0.5) for raiz in pedido & item["raizes_titulo"])
        # O título fala de algo que a pessoa não pediu (ex.: "contrato" de aluguel): desconta.
        pontos -= 0.4 * sum(idf.get(raiz, 0.5) for raiz in item["raizes_titulo"] - pedido)
        # Frases de exemplo: vocabulário (peso baixo) e a frase mais parecida (similaridade).
        pontos += PESO_EXEMPLOS * sum(idf.get(raiz, 0.5) for raiz in dos_exemplos)
        if item["frases"]:
            pontos += PESO_VIZINHO * max(_cos(pedido, frase, idf) for frase in item["frases"])
        if dados["publico"] and dados["publico"] != item["publico"]:
            pontos *= 0.6
        prazo_modelo = item.get("prazo")
        if dados["prazo"] and prazo_modelo:
            pontos += 1.0 * AJUSTE
            if dados["prazo"].get("quando") and dados["prazo"]["quando"] == prazo_modelo["quando"]:
                pontos += 1.5 * AJUSTE
            elif dados["prazo"].get("quando"):
                pontos -= 1.5 * AJUSTE
        elif dados["prazo"] and not prazo_modelo:
            pontos -= 0.5 * AJUSTE
        # Direção do tempo sem número ("sem resposta", "vai expirar").
        if not dados["prazo"] and dados.get("quando"):
            if prazo_modelo and prazo_modelo["quando"] == dados["quando"]:
                pontos += PESO_DIRECAO * AJUSTE
            elif prazo_modelo:
                pontos -= PESO_DIRECAO * AJUSTE
            elif item.get("modo") == "novo":
                pontos -= 0.5 * PESO_DIRECAO * AJUSTE
        if dados.get("fluxo_dados") and item["situacao"].endswith(("para-banco", "para-planilha")):
            pontos += 3.0 if item["situacao"] == dados["fluxo_dados"] else -3.0
        if dados.get("novo") and not dados.get("quando"):
            pontos += PESO_NOVO * AJUSTE * (1 if item.get("modo") == "novo" else -0.5)
        if dados.get("agenda"):
            if item.get("agenda"):
                pontos += AJUSTE * (
                    2.0 + (1.0 if dados["agenda"]["frequencia"] == item["agenda"] else 0)
                )
            else:
                pontos -= 1.0 * AJUSTE
        canais = {v["canal"] for v in item["variantes"]} | {
            v["id"].rsplit("-", 1)[-1] for v in item["variantes"]
        }
        if dados["canal"] and dados["canal"] not in canais:
            pontos *= 0.5
        ranking.append((pontos, item))
    ranking.sort(key=lambda par: par[0], reverse=True)
    melhores = ranking[:limite]
    sugestoes = []
    for pontos, item in melhores:
        variante = _variante(item, dados["canal"])
        sugestoes.append(
            {
                "situacao": item["situacao"],
                "titulo": item["titulo"],
                "descricao": item["descricao"],
                "area": item["area"],
                "pontos": round(pontos, 2),
                "recomendado": variante["id"],
                "variantes": item["variantes"],
                "preenchimento": _preenchimento(item, dados),
            }
        )
    topo = melhores[0][0] if melhores else 0.0
    segundo = melhores[1][0] if len(melhores) > 1 else 0.0
    if topo >= 6 and topo - segundo >= 1.5:
        confianca = "alta"
    elif topo >= 3.5:
        confianca = "media"
    else:
        confianca = "baixa"
    return {"texto": texto, "entendi": dados, "confianca": confianca, "sugestoes": sugestoes}
