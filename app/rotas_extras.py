"""Rotas do pacote de janeiro/2027: reprocessar, simular, versões, jornadas, marketing,
WhatsApp, métricas, marca, IA, SaaS e Lagoa."""

from __future__ import annotations

import html
import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import acesso, db, ia, jornadas, marketing, saas
from .engine import ErroWorkflow, _parsear, executar_workflow

rotas = APIRouter()
PIXEL = bytes.fromhex(
    "47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b"
)


def _workflow(id_workflow: str, usuario: dict[str, Any]) -> dict[str, Any]:
    from .main import workflow_do_usuario

    return workflow_do_usuario(id_workflow, usuario)


def _empresa(usuario: dict[str, Any]) -> str | None:
    from .main import empresa_do_usuario

    return empresa_do_usuario(usuario)


def _rodar(workflow: dict[str, Any], entrada: dict[str, Any], **opcoes: Any) -> dict[str, Any]:
    try:
        return executar_workflow(workflow, entrada, **opcoes)
    except ErroWorkflow as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class EntradaOpcional(BaseModel):
    entrada: dict[str, Any] = Field(default_factory=dict)


class ReprocessarErros(BaseModel):
    workflow_id: str | None = None
    horas: int = Field(default=24, ge=1, le=24 * 30)
    limite: int = Field(default=20, ge=1, le=100)


# --------------------------------------------------------------------------- C2 reprocessar


@rotas.post(
    "/api/execucoes/{id_execucao}/reprocessar",
    tags=["Execuções"],
    summary="Roda de novo uma execução com a mesma entrada",
)
def reprocessar(
    id_execucao: str, usuario: dict[str, Any] = Depends(acesso.exigir("workflows.executar"))
) -> dict[str, Any]:
    execucao = db.obter_execucao(id_execucao)
    empresa = _empresa(usuario)
    if not execucao or (empresa and execucao.get("empresa_id") != empresa):
        raise HTTPException(status_code=404, detail="Execução não encontrada.")
    if execucao.get("simulacao"):
        raise HTTPException(status_code=400, detail="Simulações não são reprocessadas.")
    workflow = _workflow(execucao["workflow_id"], usuario)
    return _rodar(
        workflow, execucao["entrada"], gatilho="reprocessamento", reprocessada_de=id_execucao
    )


@rotas.post(
    "/api/execucoes/reprocessar-erros",
    tags=["Execuções"],
    summary="Reprocessa as execuções com erro recentes",
)
def reprocessar_erros(
    corpo: ReprocessarErros,
    usuario: dict[str, Any] = Depends(acesso.exigir("workflows.executar")),
) -> dict[str, Any]:
    desde = (datetime.now(UTC) - timedelta(hours=corpo.horas)).isoformat(timespec="seconds")
    sql = (
        "SELECT e.id FROM execucoes e WHERE e.status = 'erro' AND e.inicio >= ? "
        "AND COALESCE(e.simulacao, 0) = 0 AND NOT EXISTS ("
        "SELECT 1 FROM execucoes r WHERE r.reprocessada_de = e.id)"
    )
    parametros: list[Any] = [desde]
    if corpo.workflow_id:
        sql += " AND e.workflow_id = ?"
        parametros.append(corpo.workflow_id)
    empresa = _empresa(usuario)
    if empresa:
        sql += " AND e.empresa_id = ?"
        parametros.append(empresa)
    sql += " ORDER BY e.inicio LIMIT ?"
    parametros.append(corpo.limite)
    with db.conectar() as conn:
        ids = [linha["id"] for linha in conn.execute(sql, parametros)]
    resultados = {"concluido": 0, "erro": 0, "aguardando": 0}
    for id_execucao in ids:
        try:
            novo = reprocessar(id_execucao, usuario)
        except HTTPException:
            resultados["erro"] += 1
            continue
        resultados[novo["status"]] = resultados.get(novo["status"], 0) + 1
    return {"reprocessadas": len(ids), **resultados}


# ------------------------------------------------------------------- C10 simulação / C11 versões


@rotas.post(
    "/api/workflows/{id_workflow}/simular",
    tags=["Workflows"],
    summary="Roda o fluxo sem enviar nada (modo simulação)",
)
def simular(
    id_workflow: str,
    corpo: EntradaOpcional | None = None,
    usuario: dict[str, Any] = Depends(acesso.exigir("workflows.executar")),
) -> dict[str, Any]:
    workflow = _workflow(id_workflow, usuario)
    return _rodar(workflow, corpo.entrada if corpo else {}, simulacao=True)


@rotas.get("/api/workflows/{id_workflow}/versoes", tags=["Workflows"], summary="Versões do fluxo")
def versoes(
    id_workflow: str, usuario: dict[str, Any] = Depends(acesso.exigir("workflows.ver"))
) -> dict[str, Any]:
    workflow = _workflow(id_workflow, usuario)
    return {"atual": workflow.get("versao"), "versoes": db.listar_versoes(id_workflow)}


@rotas.get(
    "/api/workflows/{id_workflow}/versoes/{versao}",
    tags=["Workflows"],
    summary="Conteúdo de uma versão",
)
def versao(
    id_workflow: str, versao: int, usuario: dict[str, Any] = Depends(acesso.exigir("workflows.ver"))
) -> dict[str, Any]:
    _workflow(id_workflow, usuario)
    registro = db.obter_versao(id_workflow, versao)
    if not registro:
        raise HTTPException(status_code=404, detail="Versão não encontrada.")
    return registro


@rotas.post(
    "/api/workflows/{id_workflow}/versoes/{versao}/restaurar",
    tags=["Workflows"],
    summary="Volta o fluxo para uma versão anterior",
)
def restaurar_versao(
    id_workflow: str,
    versao: int,
    usuario: dict[str, Any] = Depends(acesso.exigir("workflows.gerir")),
) -> dict[str, Any]:
    _workflow(id_workflow, usuario)
    registro = db.obter_versao(id_workflow, versao)
    if not registro:
        raise HTTPException(status_code=404, detail="Versão não encontrada.")
    return (
        db.atualizar_workflow(
            id_workflow,
            nome=registro["nome"],
            descricao=registro["descricao"],
            grafo=registro["grafo"],
            autor=f"{usuario.get('email') or 'local'} (restaurou v{versao})",
        )
        or {}
    )


# --------------------------------------------------------------------------- C6 jornadas


class SaidaJornada(BaseModel):
    espera_id: str | None = None
    contato: str | None = None
    workflow_id: str | None = None


@rotas.get("/api/jornadas", tags=["Jornadas"], summary="Contatos aguardando nas jornadas")
def listar_jornadas(
    status: str = Query(default="aguardando"),
    workflow_id: str | None = None,
    _: dict[str, Any] = Depends(acesso.exigir("jornadas.gerir")),
) -> dict[str, Any]:
    return {"esperas": jornadas.listar(status or None, workflow_id), "resumo": jornadas.resumo()}


@rotas.post("/api/jornadas/sair", tags=["Jornadas"], summary="Tira contato(s) da jornada")
def sair_jornada(
    corpo: SaidaJornada, _: dict[str, Any] = Depends(acesso.exigir("jornadas.gerir"))
) -> dict[str, Any]:
    try:
        return {
            "encerradas": jornadas.cancelar(
                espera_id=corpo.espera_id, contato=corpo.contato, workflow_id=corpo.workflow_id
            )
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@rotas.post("/api/jornadas/retomar", tags=["Jornadas"], summary="Retoma agora as esperas vencidas")
def retomar_jornadas(
    _: dict[str, Any] = Depends(acesso.exigir("jornadas.gerir")),
) -> dict[str, int]:
    return jornadas.retomar_vencidas()


# --------------------------------------------------------------------------- C3 WhatsApp


@rotas.get("/api/whatsapp/webhook", tags=["WhatsApp"], summary="Verificação do webhook (Meta)")
def verificar_webhook_whatsapp(request: Request) -> PlainTextResponse:
    parametros = request.query_params
    esperado = os.getenv("CAPIVARA_CLOUD_WHATSAPP_VERIFY_TOKEN", "")
    if (
        esperado
        and parametros.get("hub.mode") == "subscribe"
        and parametros.get("hub.verify_token") == esperado
    ):
        return PlainTextResponse(parametros.get("hub.challenge", ""))
    raise HTTPException(status_code=403, detail="Token de verificação inválido.")


@rotas.post(
    "/api/whatsapp/webhook", tags=["WhatsApp"], summary="Status de entrega e respostas (Meta)"
)
async def receber_webhook_whatsapp(request: Request) -> dict[str, Any]:
    corpo = await request.body()
    if not marketing.assinatura_meta_ok(corpo, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(
            status_code=401, detail="Assinatura da Meta inválida (confira o App Secret)."
        )
    try:
        payload = json.loads(corpo or b"{}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="JSON inválido.") from exc
    return marketing.processar_webhook_whatsapp(payload)


@rotas.get("/api/whatsapp/mensagens", tags=["WhatsApp"], summary="Mensagens recebidas")
def mensagens_whatsapp(
    limite: int = Query(default=100, ge=1, le=500),
    _: dict[str, Any] = Depends(acesso.exigir("execucoes.ver")),
) -> list[dict[str, Any]]:
    with db.conectar() as conn:
        linhas = conn.execute(
            "SELECT * FROM mensagens_recebidas ORDER BY recebido_em DESC LIMIT ?", (limite,)
        ).fetchall()
    return [dict(linha) for linha in linhas]


# --------------------------------------------------------------------------- C5 descadastro


_PAGINA = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{titulo}</title>
<style>body{{font-family:Arial,sans-serif;background:#F4F1EA;margin:0;
padding:40px 16px;color:#1B221E}}
main{{max-width:440px;margin:auto;background:#fff;border-radius:12px;padding:28px}}
button{{background:#1FA463;color:#fff;border:0;border-radius:8px;padding:12px 20px;
font-size:15px;cursor:pointer}}
p{{line-height:1.5}}</style></head><body><main>
<h1 style="font-size:20px">{titulo}</h1>{corpo}</main></body></html>"""


def _conferir_link(canal: str, contato: str, assinatura: str) -> None:
    if canal not in {"email", "whatsapp"} or not marketing.assinatura_ok(
        assinatura, "descadastro", canal, contato
    ):
        raise HTTPException(status_code=400, detail="Link de descadastro inválido.")


@rotas.get("/descadastro", include_in_schema=False)
def pagina_descadastro(canal: str = "", c: str = "", t: str = "") -> HTMLResponse:
    _conferir_link(canal, c, t)
    corpo = (
        "<p>Você não vai mais receber mensagens de marketing em "
        f"<strong>{html.escape(c)}</strong>.</p>"
        f'<form method="post"><input type="hidden" name="ok" value="1">'
        f'<button type="submit">Confirmar descadastro</button></form>'
    )
    return HTMLResponse(_PAGINA.format(titulo="Descadastrar", corpo=corpo))


@rotas.post("/descadastro", include_in_schema=False)
def confirmar_descadastro(canal: str = "", c: str = "", t: str = "") -> HTMLResponse:
    """Também atende o 'um clique' (RFC 8058) dos provedores de e-mail."""
    _conferir_link(canal, c, t)
    marketing.suprimir(canal, c, "Pediu pelo link de descadastro", "link")
    return HTMLResponse(
        _PAGINA.format(
            titulo="Pronto",
            corpo="<p>Descadastro feito. Você não receberá mais nossos e-mails de marketing.</p>",
        )
    )


class Supressao(BaseModel):
    canal: str = "email"
    contato: str = Field(min_length=3, max_length=200)
    motivo: str = ""


@rotas.get("/api/supressoes", tags=["Marketing"], summary="Lista de descadastros (LGPD)")
def listar_supressoes(
    busca: str = "", _: dict[str, Any] = Depends(acesso.exigir("marketing.gerir"))
) -> list[dict[str, Any]]:
    return marketing.listar_supressoes(busca)


@rotas.post(
    "/api/supressoes", tags=["Marketing"], summary="Descadastra um contato", status_code=201
)
def criar_supressao(
    corpo: Supressao, usuario: dict[str, Any] = Depends(acesso.exigir("marketing.gerir"))
) -> dict[str, Any]:
    try:
        return marketing.suprimir(
            corpo.canal, corpo.contato, corpo.motivo, f"painel:{usuario.get('email') or 'local'}"
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@rotas.delete(
    "/api/supressoes/{canal}/{contato}", tags=["Marketing"], summary="Reinscreve um contato"
)
def remover_supressao(
    canal: str, contato: str, _: dict[str, Any] = Depends(acesso.exigir("marketing.gerir"))
) -> dict[str, Any]:
    if not marketing.remover_supressao(canal, contato):
        raise HTTPException(status_code=404, detail="Contato não está na lista.")
    return {"removido": True}


# --------------------------------------------------------------------------- C7 métricas e rastreio


@rotas.get("/t/a/{envio_id}.gif", include_in_schema=False)
def pixel_abertura(envio_id: str) -> Response:
    marketing.registrar_abertura(envio_id)
    return Response(PIXEL, media_type="image/gif", headers={"Cache-Control": "no-store"})


@rotas.get("/t/c/{envio_id}", include_in_schema=False)
def clique(envio_id: str, u: str = "", t: str = "") -> RedirectResponse:
    if urlparse(u).scheme not in {"http", "https"} or not marketing.assinatura_ok(
        t, "clique", envio_id, u
    ):
        raise HTTPException(status_code=400, detail="Link inválido.")
    marketing.registrar_clique(envio_id)
    return RedirectResponse(u, status_code=302)


class Conversao(BaseModel):
    contato: str = Field(min_length=3, max_length=200)
    valor: float = 0
    workflow_id: str | None = None
    referencia: str = ""


@rotas.post(
    "/api/conversoes", tags=["Marketing"], summary="Registra uma venda/conversão", status_code=201
)
def registrar_conversao(
    corpo: Conversao, _: dict[str, Any] = Depends(acesso.exigir("marketing.gerir"))
) -> dict[str, Any]:
    return marketing.registrar_conversao(
        corpo.contato, corpo.valor, corpo.workflow_id, "api", corpo.referencia
    )


@rotas.get("/api/metricas", tags=["Marketing"], summary="Métricas por fluxo")
def metricas(
    dias: int = Query(default=30, ge=1, le=365),
    _: dict[str, Any] = Depends(acesso.exigir("metricas.ver")),
) -> dict[str, Any]:
    return marketing.metricas(dias)


# --------------------------------------------------------------------------- C8 marca e prévia


class Marca(BaseModel):
    nome: str = ""
    cor: str = "#1FA463"
    logo_url: str = ""
    rodape: str = ""
    endereco: str = ""


@rotas.get("/api/marca", tags=["Marketing"], summary="Marca usada nos e-mails")
def obter_marca(_: dict[str, Any] = Depends(acesso.exigir("workflows.ver"))) -> dict[str, Any]:
    return marketing.obter_marca()


@rotas.put("/api/marca", tags=["Marketing"], summary="Salva a marca")
def salvar_marca(
    corpo: Marca, _: dict[str, Any] = Depends(acesso.exigir("marketing.gerir"))
) -> dict[str, Any]:
    try:
        return marketing.salvar_marca(corpo.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class Previa(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)
    entrada: dict[str, Any] = Field(default_factory=dict)


@rotas.post(
    "/api/email/previa", tags=["Marketing"], summary="Prévia do e-mail com dados de exemplo"
)
def previa_email(
    corpo: Previa, _: dict[str, Any] = Depends(acesso.exigir("workflows.ver"))
) -> dict[str, Any]:
    return marketing.previa_email(corpo.config, corpo.entrada)


# --------------------------------------------------------------------------- C9 IA opcional


class ConfigIA(BaseModel):
    provedor: str = ""
    credencial: str = ""
    modelo: str = ""


class TextoIA(BaseModel):
    texto: str = Field(min_length=3, max_length=500)


@rotas.get("/api/ia/config", tags=["Modelos"], summary="Configuração da IA opcional")
def config_ia(_: dict[str, Any] = Depends(acesso.exigir("workflows.ver"))) -> dict[str, Any]:
    return {**ia.obter_config(), "provedores": list(ia.PROVEDORES)}


@rotas.put("/api/ia/config", tags=["Modelos"], summary="Configura a IA (chave do próprio cliente)")
def salvar_config_ia(
    corpo: ConfigIA, _: dict[str, Any] = Depends(acesso.exigir("credenciais.gerir"))
) -> dict[str, Any]:
    try:
        return ia.salvar_config(corpo.provedor, corpo.credencial, corpo.modelo)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@rotas.post("/api/intencao/ia", tags=["Modelos"], summary="Preenche a ficha do modelo com IA")
def intencao_ia(
    corpo: TextoIA, _: dict[str, Any] = Depends(acesso.exigir("workflows.gerir"))
) -> dict[str, Any]:
    try:
        return ia.interpretar(corpo.texto)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --------------------------------------------------------------------------- C12 SaaS


class PlanoEmpresa(BaseModel):
    plano_id: str


@rotas.get("/api/saas/planos", tags=["SaaS"], summary="Planos disponíveis")
def planos() -> dict[str, Any]:
    return {"ativo": saas.ativo(), "planos": saas.listar_planos()}


@rotas.put("/api/saas/planos/{plano_id}", tags=["SaaS"], summary="Ajusta preço/limites de um plano")
def editar_plano(
    plano_id: str, corpo: dict[str, Any], _: dict[str, Any] = Depends(acesso.exigir("planos.gerir"))
) -> dict[str, Any]:
    try:
        plano = saas.atualizar_plano(plano_id, corpo)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not plano:
        raise HTTPException(status_code=404, detail="Plano não encontrado.")
    return plano


@rotas.get(
    "/api/saas/minha-empresa", tags=["SaaS"], summary="Plano, uso e cobranças da minha empresa"
)
def minha_empresa(usuario: dict[str, Any] = Depends(acesso.exigir("painel.ver"))) -> dict[str, Any]:
    if not usuario.get("empresa_id"):
        return {"ativo": saas.ativo(), "operador": True}
    return {"ativo": saas.ativo(), "operador": False, **saas.uso(usuario["empresa_id"])}


@rotas.get(
    "/api/saas/empresas", tags=["SaaS"], summary="Assinaturas de todas as empresas (operador)"
)
def empresas_saas(
    _: dict[str, Any] = Depends(acesso.exigir("planos.gerir")),
) -> list[dict[str, Any]]:
    return [{**empresa, **saas.uso(empresa["id"])} for empresa in db.listar_empresas()]


@rotas.post(
    "/api/saas/empresas/{empresa_id}/plano", tags=["SaaS"], summary="Muda o plano de uma empresa"
)
def mudar_plano(
    empresa_id: str, corpo: PlanoEmpresa, _: dict[str, Any] = Depends(acesso.exigir("planos.gerir"))
) -> dict[str, Any]:
    try:
        return saas.mudar_plano(empresa_id, corpo.plano_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@rotas.post("/api/saas/webhook/pushinpay", tags=["SaaS"], summary="Aviso de pagamento da PushinPay")
async def webhook_pushinpay(request: Request) -> dict[str, Any]:
    try:
        dados = await request.json()
    except ValueError:
        dados = dict(await request.form())
    identificador = str((dados or {}).get("id") or "")
    if not identificador:
        raise HTTPException(status_code=400, detail="Aviso sem id.")
    cobranca = saas.confirmar_pagamento(identificador)  # confere na PushinPay antes de aceitar
    return {"recebido": True, "status": (cobranca or {}).get("status")}


# --------------------------------------------------------------------------- C14 Lagoa


@rotas.post(
    "/api/lagoa/eventos/{id_workflow}", tags=["Lagoa"], summary="Evento assinado vindo da Lagoa"
)
async def evento_lagoa(id_workflow: str, request: Request) -> dict[str, Any]:
    from .lagoa import assinatura_ok

    workflow = db.obter_workflow(id_workflow)
    nos = _parsear(workflow["grafo"])[0] if workflow else {}
    gatilho = next((n for n in nos.values() if n["tipo"] == "gatilho_lagoa"), None)
    corpo = await request.body()
    if not workflow or not gatilho:
        raise HTTPException(
            status_code=404, detail="Fluxo com gatilho 'Evento da Lagoa' não encontrado."
        )
    if not assinatura_ok(
        str(gatilho["config"].get("segredo") or ""),
        corpo,
        request.headers.get("X-Capivara-Assinatura"),
    ):
        raise HTTPException(status_code=401, detail="Assinatura inválida.")
    if not workflow["ativo"]:
        return {"ignorado": "fluxo pausado"}
    try:
        evento = json.loads(corpo or b"{}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="JSON inválido.") from exc
    filtro = {
        e.strip() for e in str(gatilho["config"].get("eventos") or "").split(",") if e.strip()
    }
    if filtro and evento.get("evento") not in filtro:
        return {"ignorado": f"evento {evento.get('evento')} fora do filtro"}
    execucao = _rodar(workflow, evento, gatilho="lagoa")
    return {"execucao_id": execucao["id"], "status": execucao["status"]}


# ------------------------------------------------------------------- C4+ eventos e conexão de lojas


@rotas.post(
    "/api/lojas/eventos/{plataforma}/{id_workflow}/{chave}",
    tags=["Lojas"],
    summary="Aviso (webhook) de uma loja",
)
async def evento_loja(
    plataforma: str, id_workflow: str, chave: str, request: Request
) -> dict[str, Any]:
    from . import lojas_gatilhos

    corpo = await request.body()
    try:
        return lojas_gatilhos.receber(
            plataforma,
            id_workflow,
            chave,
            corpo,
            dict(request.headers),
            lojas_gatilhos.consulta_simples(request.url.query),
        )
    except lojas_gatilhos.AvisoRecusado as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@rotas.get("/api/lojas/url/{id_workflow}", tags=["Lojas"], summary="Endereço do webhook do fluxo")
def url_evento_loja(
    id_workflow: str,
    plataforma: str = "nuvemshop",
    usuario: dict[str, Any] = Depends(acesso.exigir("workflows.ver")),
) -> dict[str, Any]:
    from . import lojas_gatilhos, oauth_lojas

    _workflow(id_workflow, usuario)
    if plataforma not in lojas_gatilhos.PLATAFORMAS:
        raise HTTPException(status_code=400, detail="Plataforma desconhecida.")
    return {
        "url": lojas_gatilhos.url_do_fluxo(id_workflow, plataforma),
        "eventos_sugeridos": lojas_gatilhos.EVENTOS_SUGERIDOS.get(plataforma, ""),
        "assinada": plataforma in lojas_gatilhos.ASSINADAS,
        "registro_pela_api": plataforma in {"nuvemshop", "shopify", "vtex"},
        "conexao_guiada": plataforma in oauth_lojas.PROVEDORES,
    }


@rotas.post(
    "/api/lojas/registrar/{id_workflow}",
    tags=["Lojas"],
    summary="Cadastra o webhook na loja (Nuvemshop, Shopify, VTEX)",
)
def registrar_webhook_loja(
    id_workflow: str, usuario: dict[str, Any] = Depends(acesso.exigir("workflows.gerir"))
) -> dict[str, Any]:
    from . import lojas_gatilhos

    _workflow(id_workflow, usuario)
    try:
        return lojas_gatilhos.registrar_na_loja(id_workflow)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@rotas.get("/api/oauth/{plataforma}/iniciar", tags=["Lojas"], summary="Link para conectar a loja")
def oauth_iniciar(
    plataforma: str,
    credencial: str,
    _: dict[str, Any] = Depends(acesso.exigir("credenciais.gerir")),
) -> dict[str, Any]:
    from . import oauth_lojas

    try:
        return {
            "url": oauth_lojas.iniciar(plataforma, credencial),
            "retorno": oauth_lojas.url_retorno(plataforma),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@rotas.get("/api/oauth/{plataforma}/retorno", include_in_schema=False)
def oauth_retorno(plataforma: str, request: Request) -> HTMLResponse:
    from . import lojas_gatilhos, oauth_lojas

    consulta = lojas_gatilhos.consulta_simples(request.url.query)
    try:
        credencial = oauth_lojas.concluir(plataforma, consulta)
        corpo = (
            f"<p>A credencial <strong>{html.escape(credencial)}</strong> está conectada. "
            "Pode fechar esta janela e voltar ao Capivara Cloud.</p>"
        )
        return HTMLResponse(_PAGINA.format(titulo="Loja conectada ✓", corpo=corpo))
    except ValueError as exc:
        return HTMLResponse(
            _PAGINA.format(titulo="Não deu para conectar", corpo=f"<p>{html.escape(str(exc))}</p>"),
            status_code=400,
        )
