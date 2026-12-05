"""Mensagens para clientes: envios, métricas, descadastro (LGPD), marca e WhatsApp.

- **Envios** (C7): todo e-mail/WhatsApp enviado vira uma linha em ``envios``. E-mails de
  marketing levam pixel de abertura e links rastreados (``/t/a/<id>.gif`` e
  ``/t/c/<id>?u=...&t=<assinatura>``). Conversões (``conversoes``) são atribuídas ao fluxo
  que falou com o contato nos 7 dias anteriores.
- **Descadastro** (C5): mensagem marcada como *marketing* nunca vai para quem está na
  lista de supressão; o e-mail leva ``List-Unsubscribe`` (RFC 8058, um clique) e um link
  assinado no rodapé. No WhatsApp, responder SAIR/PARAR descadastra.
- **Marca** (C8): nome, cor, logo, rodapé e endereço montam um e-mail HTML responsivo a
  partir de título, texto e botão — com prévia no editor.
- **WhatsApp** (C3): o webhook oficial da Meta atualiza o status (enviado → entregue →
  lido / falhou) e entrega as respostas aos fluxos com o gatilho "Mensagem no WhatsApp".
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlparse

from . import db
from .config import HOST, PORTA

DIAS_ATRIBUICAO = 7
PALAVRAS_SAIR = {"sair", "parar", "pare", "cancelar", "stop", "descadastrar"}
ORDEM_STATUS = {"enviado": 1, "entregue": 2, "lido": 3, "falhou": 4}
STATUS_META = {"sent": "enviado", "delivered": "entregue", "read": "lido", "failed": "falhou"}
MARCA_PADRAO = {
    "nome": "Minha empresa",
    "cor": "#1FA463",
    "logo_url": "",
    "rodape": "Você recebeu este e-mail porque é nosso cliente.",
    "endereco": "",
}


def url_publica() -> str:
    return (os.getenv("CAPIVARA_CLOUD_URL_PUBLICA") or f"http://{HOST}:{PORTA}").rstrip("/")


def _segredo() -> bytes:
    from .security import _chave

    return hashlib.sha256(b"capivara-marketing:" + _chave()).digest()


def assinar(*partes: str) -> str:
    texto = "\x1f".join(partes).encode()
    return hmac.new(_segredo(), texto, hashlib.sha256).hexdigest()[:32]


def assinatura_ok(assinatura: str, *partes: str) -> bool:
    return hmac.compare_digest(str(assinatura or ""), assinar(*partes))


# --------------------------------------------------------------------------- contatos


def normalizar_contato(canal: str, contato: Any) -> str:
    texto = str(contato or "").strip()
    if canal == "whatsapp":
        digitos = re.sub(r"\D", "", texto)
        if len(digitos) in (10, 11):
            digitos = "55" + digitos
        return digitos
    return texto.lower()


def suprimido(canal: str, contato: Any) -> bool:
    with db.conectar() as conn:
        linha = conn.execute(
            "SELECT 1 FROM supressoes WHERE canal IN (?, 'todos') AND contato = ?",
            (canal, normalizar_contato(canal, contato)),
        ).fetchone()
    return linha is not None


def suprimir(canal: str, contato: Any, motivo: str = "", origem: str = "") -> dict[str, Any]:
    if canal not in {"email", "whatsapp", "todos"}:
        raise ValueError("Canal: email, whatsapp ou todos.")
    contato_ok = normalizar_contato(canal if canal != "todos" else "email", contato)
    if not contato_ok:
        raise ValueError("Informe o contato.")
    with db.conectar() as conn:
        conn.execute(
            "INSERT INTO supressoes (canal, contato, motivo, origem, criado_em) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (canal, contato) DO UPDATE SET motivo = excluded.motivo",
            (canal, contato_ok, motivo[:200], origem[:60], db.agora()),
        )
    # quem sai da lista também sai das jornadas em andamento
    from . import jornadas

    jornadas.cancelar(contato=contato_ok)
    return {"canal": canal, "contato": contato_ok}


def remover_supressao(canal: str, contato: str) -> bool:
    with db.conectar() as conn:
        return (
            conn.execute(
                "DELETE FROM supressoes WHERE canal = ? AND contato = ?", (canal, contato)
            ).rowcount
            > 0
        )


def listar_supressoes(busca: str = "", limite: int = 500) -> list[dict[str, Any]]:
    with db.conectar() as conn:
        linhas = conn.execute(
            "SELECT * FROM supressoes WHERE contato LIKE ? ORDER BY criado_em DESC LIMIT ?",
            (f"%{busca.strip().lower()}%", limite),
        ).fetchall()
    return [dict(linha) for linha in linhas]


def link_descadastro(canal: str, contato: str) -> str:
    contato = normalizar_contato(canal, contato)
    return (
        f"{url_publica()}/descadastro?canal={canal}&c={quote(contato)}"
        f"&t={assinar('descadastro', canal, contato)}"
    )


# --------------------------------------------------------------------------- envios


def criar_envio(
    canal: str,
    contato: str,
    assunto: str = "",
    contexto: dict | None = None,
    status: str = "enviando",
) -> str:
    contexto = contexto or {}
    envio_id = db.novo_id()
    momento = db.agora()
    with db.conectar() as conn:
        conn.execute(
            """
            INSERT INTO envios (id, workflow_id, execucao_id, canal, contato, assunto, status,
                                criado_em, atualizado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                envio_id,
                (contexto.get("workflow") or {}).get("id"),
                (contexto.get("execucao") or {}).get("id"),
                canal,
                normalizar_contato(canal, contato),
                (assunto or "")[:200],
                status,
                momento,
                momento,
            ),
        )
    return envio_id


def atualizar_envio(
    envio_id: str, status: str, provedor_id: str | None = None, erro: str | None = None
) -> None:
    with db.conectar() as conn:
        conn.execute(
            "UPDATE envios SET status = ?, provedor_id = COALESCE(?, provedor_id), erro = ?, "
            "atualizado_em = ? WHERE id = ?",
            (status, provedor_id, (erro or None) and erro[:500], db.agora(), envio_id),
        )


def registrar_abertura(envio_id: str) -> None:
    with db.conectar() as conn:
        conn.execute(
            "UPDATE envios SET aberturas = aberturas + 1, "
            "primeira_abertura = COALESCE(primeira_abertura, ?) WHERE id = ?",
            (db.agora(), envio_id),
        )


def registrar_clique(envio_id: str) -> None:
    momento = db.agora()
    with db.conectar() as conn:
        conn.execute(
            "UPDATE envios SET cliques = cliques + 1, "
            "primeiro_clique = COALESCE(primeiro_clique, ?), "
            "aberturas = MAX(aberturas, 1), primeira_abertura = COALESCE(primeira_abertura, ?) "
            "WHERE id = ?",
            (momento, momento, envio_id),
        )


def link_clique(envio_id: str, url: str) -> str:
    assinatura = assinar("clique", envio_id, url)
    return f"{url_publica()}/t/c/{envio_id}?u={quote(url, safe='')}&t={assinatura}"


_HREF = re.compile(r'href="(https?://[^"]+)"', re.IGNORECASE)


def rastrear_html(corpo_html: str, envio_id: str) -> str:
    """Troca os links por links rastreados e põe o pixel de abertura no fim."""

    def trocar(match: re.Match[str]) -> str:
        url = html.unescape(match.group(1))
        if "/descadastro?" in url:
            return match.group(0)
        return f'href="{html.escape(link_clique(envio_id, url), quote=True)}"'

    corpo = _HREF.sub(trocar, corpo_html)
    pixel = (
        f'<img src="{url_publica()}/t/a/{envio_id}.gif" width="1" height="1" alt="" '
        'style="display:block;border:0;width:1px;height:1px">'
    )
    if "</body>" in corpo:
        return corpo.replace("</body>", f"{pixel}</body>", 1)
    return corpo + pixel


def registrar_conversao(
    contato: Any,
    valor: Any = 0,
    workflow_id: str | None = None,
    origem: str = "",
    referencia: str = "",
) -> dict[str, Any]:
    contato_txt = str(contato or "").strip()
    if not contato_txt:
        raise ValueError("Informe o contato (e-mail ou telefone) da conversão.")
    canal = "email" if "@" in contato_txt else "whatsapp"
    try:
        valor_num = float(str(valor or 0).replace(",", "."))
    except ValueError as exc:
        raise ValueError("Valor da conversão precisa ser um número.") from exc
    registro = {
        "id": db.novo_id(),
        "contato": normalizar_contato(canal, contato_txt),
        "valor": round(valor_num, 2),
        "workflow_id": workflow_id,
        "origem": origem[:60],
        "referencia": str(referencia or "")[:120],
        "criado_em": db.agora(),
    }
    with db.conectar() as conn:
        conn.execute(
            "INSERT INTO conversoes "
            "(id, contato, valor, workflow_id, origem, referencia, criado_em) "
            "VALUES (:id, :contato, :valor, :workflow_id, :origem, :referencia, :criado_em)",
            registro,
        )
    return registro


def metricas(dias: int = 30) -> dict[str, Any]:
    """Números por fluxo nos últimos ``dias``: execuções, envios, aberturas, cliques, conversões."""
    dias = max(1, min(int(dias), 365))
    desde = (datetime.now(UTC) - timedelta(days=dias)).isoformat(timespec="seconds")
    with db.conectar() as conn:
        execucoes = conn.execute(
            """
            SELECT workflow_id, MAX(workflow_nome) AS nome, COUNT(*) AS execucoes,
                   SUM(status = 'concluido') AS concluidas, SUM(status = 'erro') AS erros,
                   SUM(status = 'aguardando') AS aguardando
              FROM execucoes WHERE inicio >= ? AND COALESCE(simulacao, 0) = 0
             GROUP BY workflow_id
            """,
            (desde,),
        ).fetchall()
        envios = conn.execute(
            """
            SELECT workflow_id, canal, COUNT(*) AS total,
                   SUM(status IN ('enviado', 'entregue', 'lido')) AS enviados,
                   SUM(status IN ('entregue', 'lido')) AS entregues,
                   SUM(status = 'lido') AS lidos, SUM(status IN ('falhou', 'erro')) AS falhas,
                   SUM(aberturas > 0) AS abertos, SUM(cliques > 0) AS clicados
              FROM envios WHERE criado_em >= ? GROUP BY workflow_id, canal
            """,
            (desde,),
        ).fetchall()
        conversoes = conn.execute(
            f"""
            SELECT atrib.workflow_id, COUNT(*) AS conversoes, SUM(atrib.valor) AS valor FROM (
                SELECT c.id, c.valor, COALESCE(c.workflow_id, (
                    SELECT e.workflow_id FROM envios e
                     WHERE e.contato = c.contato AND e.criado_em <= c.criado_em
                       AND e.criado_em >= datetime(c.criado_em, '-{DIAS_ATRIBUICAO} days')
                     ORDER BY e.criado_em DESC LIMIT 1)) AS workflow_id
                  FROM conversoes c WHERE c.criado_em >= ?
            ) atrib WHERE atrib.workflow_id IS NOT NULL GROUP BY atrib.workflow_id
            """,
            (desde,),
        ).fetchall()
        nomes = {
            linha["id"]: linha["nome"] for linha in conn.execute("SELECT id, nome FROM workflows")
        }
    fluxos: dict[str, dict[str, Any]] = {}

    def fluxo(workflow_id: str) -> dict[str, Any]:
        return fluxos.setdefault(
            workflow_id,
            {
                "workflow_id": workflow_id,
                "nome": nomes.get(workflow_id) or workflow_id,
                "execucoes": 0,
                "concluidas": 0,
                "erros": 0,
                "aguardando": 0,
                "email": {"enviados": 0, "abertos": 0, "clicados": 0, "falhas": 0},
                "whatsapp": {"enviados": 0, "entregues": 0, "lidos": 0, "falhas": 0},
                "conversoes": 0,
                "valor": 0.0,
            },
        )

    for linha in execucoes:
        item = fluxo(linha["workflow_id"])
        item["nome"] = nomes.get(linha["workflow_id"]) or linha["nome"]
        for chave in ("execucoes", "concluidas", "erros", "aguardando"):
            item[chave] = int(linha[chave] or 0)
    for linha in envios:
        if not linha["workflow_id"]:
            continue
        canal = fluxo(linha["workflow_id"])[linha["canal"]]
        for chave in canal:
            canal[chave] += int(linha[chave] or 0)
    for linha in conversoes:
        item = fluxo(linha["workflow_id"])
        item["conversoes"] = int(linha["conversoes"] or 0)
        item["valor"] = round(float(linha["valor"] or 0), 2)
    for item in fluxos.values():
        email = item["email"]
        email["taxa_abertura"] = (
            round(100 * email["abertos"] / email["enviados"], 1) if email["enviados"] else None
        )
        email["taxa_clique"] = (
            round(100 * email["clicados"] / email["enviados"], 1) if email["enviados"] else None
        )
        contatos = email["enviados"] + item["whatsapp"]["enviados"]
        item["taxa_conversao"] = round(100 * item["conversoes"] / contatos, 1) if contatos else None
    lista = sorted(fluxos.values(), key=lambda x: (-x["execucoes"], x["nome"]))
    totais = {
        "execucoes": sum(x["execucoes"] for x in lista),
        "erros": sum(x["erros"] for x in lista),
        "emails": sum(x["email"]["enviados"] for x in lista),
        "whatsapp": sum(x["whatsapp"]["enviados"] for x in lista),
        "conversoes": sum(x["conversoes"] for x in lista),
        "valor": round(sum(x["valor"] for x in lista), 2),
    }
    return {"dias": dias, "totais": totais, "fluxos": lista}


# --------------------------------------------------------------------------- marca e e-mail HTML


def obter_marca() -> dict[str, Any]:
    with db.conectar() as conn:
        linha = conn.execute("SELECT valor FROM configuracoes WHERE chave = 'marca'").fetchone()
    dados = json.loads(linha["valor"]) if linha and linha["valor"] else {}
    return {**MARCA_PADRAO, **{k: v for k, v in dados.items() if k in MARCA_PADRAO}}


def salvar_marca(dados: dict[str, Any]) -> dict[str, Any]:
    marca = {
        **obter_marca(),
        **{k: str(v or "")[:500] for k, v in dados.items() if k in MARCA_PADRAO},
    }
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", marca["cor"]):
        raise ValueError("Cor da marca no formato #RRGGBB.")
    if marca["logo_url"] and urlparse(marca["logo_url"]).scheme not in {"http", "https"}:
        raise ValueError("Logo precisa ser um endereço https://.")
    with db.conectar() as conn:
        conn.execute(
            "INSERT INTO configuracoes (chave, valor) VALUES ('marca', ?) "
            "ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
            (json.dumps(marca, ensure_ascii=False),),
        )
    return marca


def _paragrafos(texto: str, cor: str) -> str:
    blocos = [bloco.strip() for bloco in re.split(r"\n\s*\n", str(texto or "")) if bloco.strip()]
    saida = []
    for bloco in blocos:
        seguro = html.escape(bloco).replace("\n", "<br>")
        seguro = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", seguro)
        seguro = re.sub(
            r"(https?://[^\s<]+)",
            rf'<a href="\1" style="color:{cor};text-decoration:underline">\1</a>',
            seguro,
        )
        saida.append(
            f'<p style="margin:0 0 16px;font-size:16px;line-height:1.6;color:#1B221E">{seguro}</p>'
        )
    return "".join(saida)


def montar_email_html(
    config: dict[str, Any], marca: dict[str, Any] | None = None, link_sair: str | None = None
) -> str:
    """E-mail responsivo com a marca: título, texto (parágrafos, **negrito**, links) e botão."""
    marca = marca or obter_marca()
    cor = marca["cor"]
    titulo = html.escape(str(config.get("titulo") or config.get("assunto") or ""))
    botao = ""
    if config.get("botao_texto") and str(config.get("botao_url") or "").startswith(
        ("http://", "https://")
    ):
        botao = (
            '<p style="margin:24px 0">'
            f'<a href="{html.escape(str(config["botao_url"]), quote=True)}" '
            f'style="background:{cor};color:#ffffff;text-decoration:none;padding:12px 22px;'
            f'border-radius:8px;font-weight:bold;display:inline-block">'
            f"{html.escape(str(config['botao_texto']))}</a></p>"
        )
    logo = (
        f'<img src="{html.escape(marca["logo_url"], quote=True)}" '
        f'alt="{html.escape(marca["nome"])}" '
        'style="max-height:48px;border:0">'
        if marca["logo_url"]
        else f'<strong style="font-size:20px;color:#ffffff">{html.escape(marca["nome"])}</strong>'
    )
    sair = (
        f'<br><a href="{html.escape(link_sair, quote=True)}" style="color:#8A8378">'
        "Não quero mais receber estes e-mails</a>"
        if link_sair
        else ""
    )
    endereco = f"<br>{html.escape(marca['endereco'])}" if marca["endereco"] else ""
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{titulo}</title></head>
<body style="margin:0;padding:0;background:#F4F1EA;font-family:Arial,Helvetica,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
 style="background:#F4F1EA;padding:24px 12px">
<tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
 style="max-width:600px;background:#ffffff;border-radius:12px;overflow:hidden">
<tr><td style="background:{cor};padding:18px 28px">{logo}</td></tr>
<tr><td style="padding:28px">
<h1 style="margin:0 0 18px;font-size:22px;line-height:1.3;color:#1B221E">{titulo}</h1>
{_paragrafos(str(config.get("corpo") or ""), cor)}{botao}
</td></tr>
<tr><td style="padding:18px 28px;background:#FAF8F3;font-size:12px;line-height:1.5;color:#8A8378">
{html.escape(marca["rodape"])}{endereco}{sair}
</td></tr></table></td></tr></table></body></html>"""


def previa_email(config: dict[str, Any], entrada: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve as variáveis com a entrada de exemplo (as que faltarem ficam visíveis)."""
    from .template import PADRAO, obter_caminho

    contexto = {"entrada": entrada or {}, "item": entrada or {}, "vars": {}, "passos": {}}

    def resolver(texto: Any) -> str:
        def trocar(match: re.Match[str]) -> str:
            valor = obter_caminho(contexto, match.group(1))
            return match.group(0) if valor is None else str(valor)

        return PADRAO.sub(trocar, str(texto or ""))

    resolvido = {
        chave: resolver(valor)
        for chave, valor in config.items()
        if isinstance(valor, (str, int, float))
    }
    exemplo_sair = f"{url_publica()}/descadastro?exemplo"
    if str(config.get("usar_marca")).lower() in {"true", "1", "sim", "on"}:
        corpo = montar_email_html(
            resolvido, link_sair=exemplo_sair if _verdadeiro(config.get("marketing")) else None
        )
    elif str(config.get("html")).lower() in {"true", "1", "sim", "on"}:
        corpo = resolvido.get("corpo", "")
    else:
        corpo = (
            '<pre style="font-family:Arial,sans-serif;white-space:pre-wrap;font-size:15px">'
            f"{html.escape(resolvido.get('corpo', ''))}</pre>"
        )
    return {"assunto": resolvido.get("assunto", ""), "html": corpo}


def _verdadeiro(valor: Any) -> bool:
    return str(valor).strip().lower() in {"true", "1", "sim", "on", "yes"}


# ------------------------------------------------------------------- WhatsApp (webhook Meta)


def assinatura_meta_ok(corpo: bytes, cabecalho: str | None) -> bool:
    segredo = os.getenv("CAPIVARA_CLOUD_WHATSAPP_APP_SECRET", "")
    if not segredo or not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(cabecalho[7:], esperado)


def processar_webhook_whatsapp(payload: dict[str, Any]) -> dict[str, int]:
    """Status de entrega e mensagens recebidas no formato oficial da Cloud API."""
    contadores = {"status": 0, "mensagens": 0, "descadastros": 0, "fluxos": 0}
    for entrada in payload.get("entry") or []:
        for mudanca in entrada.get("changes") or []:
            valor = mudanca.get("value") or {}
            for status in valor.get("statuses") or []:
                novo = STATUS_META.get(str(status.get("status")))
                if not novo:
                    continue
                erro = None
                if novo == "falhou":
                    detalhes = (status.get("errors") or [{}])[0]
                    titulo = detalhes.get("title") or detalhes.get("message") or ""
                    erro = f"{detalhes.get('code', '')} {titulo}".strip()
                with db.conectar() as conn:
                    atual = conn.execute(
                        "SELECT id, status FROM envios WHERE provedor_id = ?", (status.get("id"),)
                    ).fetchone()
                if atual and ORDEM_STATUS.get(novo, 0) > ORDEM_STATUS.get(atual["status"], 0):
                    atualizar_envio(atual["id"], novo, erro=erro)
                    contadores["status"] += 1
            nomes = {
                c.get("wa_id"): (c.get("profile") or {}).get("name")
                for c in valor.get("contacts") or []
            }
            for mensagem in valor.get("messages") or []:
                contadores["mensagens"] += 1
                de = normalizar_contato("whatsapp", mensagem.get("from"))
                tipo = mensagem.get("type") or "text"
                texto = (
                    (mensagem.get("text") or {}).get("body")
                    or (mensagem.get("button") or {}).get("text")
                    or ((mensagem.get("interactive") or {}).get("button_reply") or {}).get("title")
                    or ""
                )
                with db.conectar() as conn:
                    novo_registro = conn.execute(
                        "INSERT OR IGNORE INTO mensagens_recebidas "
                        "(id, canal, de, nome, texto, tipo, recebido_em) "
                        "VALUES (?, 'whatsapp', ?, ?, ?, ?, ?)",
                        (
                            mensagem.get("id") or db.novo_id(),
                            de,
                            nomes.get(mensagem.get("from")),
                            texto[:4000],
                            tipo,
                            db.agora(),
                        ),
                    ).rowcount
                if not novo_registro:
                    continue  # a Meta reenvia; não processa duas vezes
                if texto.strip().lower() in PALAVRAS_SAIR:
                    suprimir("whatsapp", de, "Respondeu " + texto.strip().upper(), "whatsapp")
                    contadores["descadastros"] += 1
                contadores["fluxos"] += _disparar_fluxos_whatsapp(
                    {
                        "de": de,
                        "nome": nomes.get(mensagem.get("from")),
                        "texto": texto,
                        "tipo": tipo,
                        "id": mensagem.get("id"),
                    }
                )
    return contadores


def _disparar_fluxos_whatsapp(mensagem: dict[str, Any]) -> int:
    from .engine import _parsear, executar_workflow

    disparados = 0
    for workflow in db.listar_workflows():
        if not workflow["ativo"]:
            continue
        nos, _ = _parsear(workflow["grafo"])
        gatilho = next((n for n in nos.values() if n["tipo"] == "gatilho_whatsapp"), None)
        if not gatilho:
            continue
        palavra = str(gatilho["config"].get("palavra_chave") or "").strip().lower()
        if palavra and palavra not in str(mensagem.get("texto") or "").lower():
            continue
        try:
            executar_workflow(workflow, mensagem, gatilho="whatsapp")
            disparados += 1
        except Exception:  # noqa: BLE001 - um fluxo com problema não bloqueia os outros
            continue
    return disparados
