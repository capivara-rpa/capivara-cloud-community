from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import acesso, agendador, bancos, db, gatilhos, intencao, modelos_prontos, saas
from .acesso import PERMISSOES
from .config import (
    COOKIE_SESSAO,
    DESCRICAO,
    HOST,
    NOME,
    PASTA_ESTATICOS,
    PORTA,
    SESSAO_HORAS,
    VERSAO,
)
from .connectors import CATALOGO, CONJUNTOS_ORDEM
from .engine import ErroWorkflow, executar_workflow
from .exemplos import grafo_novo
from .schemas import (
    AgendamentoAtualizacao,
    AgendamentoEntrada,
    BancoColunas,
    BancoTabelas,
    CongelamentoAtivo,
    CongelamentoEntrada,
    CredencialEntrada,
    EmpresaEntrada,
    ExecucaoEntrada,
    IntencaoEntrada,
    LoginEntrada,
    ModeloUso,
    PapelEntrada,
    PapelPermissoes,
    PapelUsuario,
    UsuarioAcao,
    UsuarioEntrada,
    WorkflowAtualizacao,
    WorkflowEntrada,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.iniciar_banco()
    agendador.iniciar_agendador()
    try:
        yield
    finally:
        agendador.parar_agendador()


app = FastAPI(
    title=f"{NOME} API",
    version=VERSAO,
    description=DESCRICAO,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
    openapi_tags=[
        {"name": "Sistema", "description": "Saúde, configuração e metadados."},
        {"name": "Conectores", "description": "Catálogo de gatilhos e ações."},
        {"name": "Workflows", "description": "CRUD e execução dos fluxos."},
        {"name": "Execuções", "description": "Histórico e trace por passo."},
        {"name": "Credenciais", "description": "Segredos cifrados em repouso."},
        {"name": "Agendamentos", "description": "Execuções recorrentes de fluxos."},
        {"name": "Congelamentos", "description": "Janelas que pausam disparos automáticos."},
        {"name": "Gatilhos", "description": "Gatilhos que vigiam banco de dados e planilhas."},
        {"name": "Modelos", "description": "Modelos de fluxo (templates)."},
        {"name": "Minhas bases", "description": "Tabelas do cliente, prontas para os fluxos."},
        {"name": "Acessos", "description": "Login, usuários, papéis e auditoria."},
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=PASTA_ESTATICOS), name="static")

from .rotas_extras import rotas as _rotas_extras  # noqa: E402

app.include_router(_rotas_extras)

from .rotas_bases import rotas as _rotas_bases  # noqa: E402

app.include_router(_rotas_bases)

DEP_USUARIOS = Depends(acesso.exigir("usuarios.gerir"))
DEP_AUDITORIA = Depends(acesso.exigir("auditoria.ver"))


def _validar_permissoes(permissoes: list[str]) -> list[str]:
    invalidas = [permissao for permissao in permissoes if permissao not in PERMISSOES]
    if invalidas:
        raise HTTPException(
            status_code=400,
            detail=f"Permissões desconhecidas: {', '.join(invalidas)}.",
        )
    return permissoes


def empresa_do_usuario(usuario: dict[str, Any]) -> str | None:
    """Empresa que limita o que o usuário vê (só no modo SaaS; operador = sem empresa)."""
    return usuario.get("empresa_id") if saas.ativo() else None


def workflow_do_usuario(id_workflow: str, usuario: dict[str, Any]) -> dict[str, Any]:
    workflow = db.obter_workflow(id_workflow)
    empresa = empresa_do_usuario(usuario)
    if not workflow or (empresa and workflow.get("empresa_id") != empresa):
        raise HTTPException(status_code=404, detail="Fluxo não encontrado.")
    return workflow


def _auditar(
    request: Request,
    acao: str,
    *,
    alvo: str = "",
    detalhe: str = "",
    ator: str | None = None,
) -> None:
    autor, ip = acesso.contexto(request)
    db.registrar_auditoria(
        acao,
        ator or autor,
        alvo=alvo,
        detalhe=detalhe,
        ip=ip,
    )


@app.get("/", include_in_schema=False)
def raiz() -> FileResponse:
    return FileResponse(PASTA_ESTATICOS / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> RedirectResponse:
    return RedirectResponse("/static/img/logo-capivara.svg")


@app.post("/api/auth/login", tags=["Acessos"], summary="Entrar no Capivara Cloud")
def login(entrada: LoginEntrada, request: Request) -> JSONResponse:
    usuario = db.autenticar(entrada.email, entrada.senha)
    if not usuario:
        _auditar(
            request,
            "login_falhou",
            ator=entrada.email,
            alvo=entrada.email,
            detalhe="Credenciais inválidas ou usuário inativo.",
        )
        raise HTTPException(status_code=401, detail="E-mail ou senha inválidos.")
    token = db.criar_sessao(usuario["id"])
    _auditar(
        request,
        "login",
        ator=usuario["email"],
        alvo=usuario["email"],
        detalhe="Login realizado.",
    )
    resposta = JSONResponse(content={"usuario": usuario, "token": token})
    resposta.set_cookie(
        COOKIE_SESSAO,
        token,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        max_age=SESSAO_HORAS * 3600,
        path="/",
    )
    return resposta


@app.post("/api/auth/logout", tags=["Acessos"], summary="Sair do Capivara Cloud")
def logout(request: Request) -> Response:
    token = acesso.token_do_pedido(request)
    if token:
        db.apagar_sessao(token)
        _auditar(request, "logout", detalhe="Sessão encerrada.")
    resposta = Response(status_code=204)
    resposta.delete_cookie(COOKIE_SESSAO, path="/")
    return resposta


@app.get("/api/auth/me", tags=["Acessos"], summary="Usuário autenticado")
def eu(request: Request) -> dict[str, Any]:
    return acesso.identidade(request)


@app.get("/api/health", tags=["Sistema"], summary="Saúde da aplicação")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "nome": NOME,
        "versao": VERSAO,
        "docs": "/docs",
        "openapi": "/openapi.json",
    }


@app.get("/api/config", tags=["Sistema"], summary="Configuração pública")
def configuracao() -> dict[str, Any]:
    return {
        "nome": NOME,
        "versao": VERSAO,
        "descricao": DESCRICAO,
        "docs": "/docs",
        "redoc": "/redoc",
        "openapi": "/openapi.json",
        "conectores": len(CATALOGO),
        "auth": acesso.AUTH_ATIVO,
    }


@app.get("/api/usuarios", tags=["Acessos"], summary="Lista usuários")
def listar_usuarios(
    _: dict[str, Any] = DEP_USUARIOS,
) -> list[dict[str, Any]]:
    return db.listar_usuarios()


@app.post("/api/usuarios", tags=["Acessos"], summary="Cria usuário", status_code=201)
def criar_usuario(
    entrada: UsuarioEntrada,
    request: Request,
    usuario: dict[str, Any] = DEP_USUARIOS,
) -> dict[str, Any]:
    papeis_validos = {papel["id"] for papel in db.listar_papeis()}
    invalidos = [papel for papel in entrada.papeis if papel not in papeis_validos]
    if invalidos:
        raise HTTPException(
            status_code=400, detail=f"Papéis desconhecidos: {', '.join(invalidos)}."
        )
    try:
        saas.verificar_limite_usuarios(entrada.empresa_id)
    except saas.LimitePlano as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    try:
        criado = db.criar_usuario(
            entrada.nome,
            entrada.email,
            entrada.senha,
            admin=entrada.admin,
            empresa_id=entrada.empresa_id,
            papeis=entrada.papeis,
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="Já existe um usuário com esse e-mail."
        ) from exc
    _auditar(request, "usuario_criado", alvo=entrada.email, ator=usuario["email"])
    return criado


@app.post(
    "/api/usuarios/{id_usuario}/acao",
    tags=["Acessos"],
    summary="Ativa, desativa ou reseta usuário",
)
def acionar_usuario(
    id_usuario: str,
    entrada: UsuarioAcao,
    request: Request,
    usuario: dict[str, Any] = DEP_USUARIOS,
) -> dict[str, Any]:
    atualizado = db.atualizar_usuario(
        id_usuario,
        ativo=entrada.ativo,
        admin=entrada.admin,
        senha=entrada.senha,
    )
    if not atualizado:
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")
    detalhe = entrada.model_dump(exclude_none=True)
    if "senha" in detalhe:
        detalhe["senha"] = "••••••••"
    _auditar(
        request,
        "usuario_atualizado",
        alvo=atualizado["email"],
        ator=usuario["email"],
        detalhe=str(detalhe),
    )
    return atualizado


@app.post("/api/usuarios/{id_usuario}/papeis", tags=["Acessos"], summary="Atribui papel ao usuário")
def atribuir_papel_usuario(
    id_usuario: str,
    entrada: PapelUsuario,
    request: Request,
    usuario: dict[str, Any] = DEP_USUARIOS,
) -> dict[str, Any]:
    if not db.obter_usuario(id_usuario):
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")
    papel = next(
        (item for item in db.listar_papeis() if item["id"] == entrada.papel_id), None
    )
    if not papel:
        raise HTTPException(status_code=404, detail="Papel não encontrado.")
    db.atribuir_papel(id_usuario, entrada.papel_id)
    _auditar(
        request,
        "papel_atribuido",
        alvo=f"{id_usuario}:{papel['nome']}",
        ator=usuario["email"],
    )
    return db.obter_usuario(id_usuario)


@app.delete(
    "/api/usuarios/{id_usuario}/papeis/{id_papel}",
    tags=["Acessos"],
    summary="Remove papel do usuário",
)
def remover_papel_usuario(
    id_usuario: str,
    id_papel: str,
    request: Request,
    usuario: dict[str, Any] = DEP_USUARIOS,
) -> dict[str, Any]:
    if not db.remover_papel(id_usuario, id_papel):
        raise HTTPException(status_code=404, detail="Vínculo não encontrado.")
    _auditar(
        request,
        "papel_removido",
        alvo=f"{id_usuario}:{id_papel}",
        ator=usuario["email"],
    )
    return {"removido": True, "id_usuario": id_usuario, "id_papel": id_papel}


@app.get("/api/papeis", tags=["Acessos"], summary="Lista papéis")
def listar_papeis(
    _: dict[str, Any] = DEP_USUARIOS,
) -> list[dict[str, Any]]:
    return db.listar_papeis()


@app.post("/api/papeis", tags=["Acessos"], summary="Cria papel", status_code=201)
def criar_papel(
    entrada: PapelEntrada,
    request: Request,
    usuario: dict[str, Any] = DEP_USUARIOS,
) -> dict[str, Any]:
    try:
        criado = db.criar_papel(
            entrada.nome,
            entrada.descricao,
            _validar_permissoes(entrada.permissoes),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Já existe um papel com esse nome.") from exc
    _auditar(request, "papel_criado", alvo=entrada.nome, ator=usuario["email"])
    return criado


@app.post(
    "/api/papeis/{id_papel}/permissoes",
    tags=["Acessos"],
    summary="Define permissões do papel",
)
def definir_permissoes_papel(
    id_papel: str,
    entrada: PapelPermissoes,
    request: Request,
    usuario: dict[str, Any] = DEP_USUARIOS,
) -> dict[str, Any]:
    atualizado = db.definir_permissoes_papel(
        id_papel, _validar_permissoes(entrada.permissoes)
    )
    if not atualizado:
        raise HTTPException(status_code=404, detail="Papel não encontrado.")
    _auditar(
        request,
        "permissoes_papel_alteradas",
        alvo=atualizado["nome"],
        ator=usuario["email"],
        detalhe=", ".join(entrada.permissoes),
    )
    return atualizado


@app.get("/api/permissoes", tags=["Acessos"], summary="Lista permissões disponíveis")
def listar_permissoes(
    _: dict[str, Any] = DEP_USUARIOS,
) -> list[dict[str, str]]:
    return db.listar_permissoes()


@app.get("/api/empresas", tags=["Acessos"], summary="Lista empresas")
def listar_empresas(
    _: dict[str, Any] = DEP_USUARIOS,
) -> list[dict[str, Any]]:
    return db.listar_empresas()


@app.post("/api/empresas", tags=["Acessos"], summary="Cria empresa", status_code=201)
def criar_empresa(
    entrada: EmpresaEntrada,
    request: Request,
    usuario: dict[str, Any] = DEP_USUARIOS,
) -> dict[str, Any]:
    try:
        criada = db.criar_empresa(entrada.nome)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Já existe uma empresa com esse nome.") from exc
    _auditar(request, "empresa_criada", alvo=entrada.nome, ator=usuario["email"])
    return criada


@app.get("/api/auditoria", tags=["Acessos"], summary="Lista auditoria de acessos")
def listar_auditoria(
    limite: int = Query(default=100, ge=1, le=500),
    _: dict[str, Any] = DEP_AUDITORIA,
) -> list[dict[str, Any]]:
    return db.listar_auditoria(limite)


@app.get("/api/conectores", tags=["Conectores"], summary="Catálogo de conectores")
def conectores() -> dict[str, Any]:
    return {
        "total": len(CATALOGO),
        "conjuntos": CONJUNTOS_ORDEM,
        "conectores": CATALOGO,
    }


@app.get(
    "/api/credenciais/modelos",
    tags=["Credenciais"],
    summary="Modelos de credencial por conector",
)
def modelos_credenciais() -> list[dict[str, Any]]:
    vistos: set[str] = set()
    modelos: list[dict[str, Any]] = []
    for conector in CATALOGO:
        tipo = conector.get("credencial_tipo")
        if not tipo or tipo in vistos:
            continue
        vistos.add(tipo)
        modelos.append(
            {
                "tipo": tipo,
                "conector": conector["nome"],
                "modelo": conector.get("modelo_credencial", {}),
                "docs": conector.get("docs", ""),
            }
        )
    return modelos


@app.get(
    "/api/estatisticas",
    tags=["Sistema"],
    summary="Resumo do painel",
    dependencies=[Depends(acesso.exigir("painel.ver"))],
)
def estatisticas() -> dict[str, Any]:
    return db.estatisticas()


@app.get(
    "/api/workflows",
    tags=["Workflows"],
    summary="Lista fluxos",
)
def listar_workflows(
    usuario: dict[str, Any] = Depends(acesso.exigir("workflows.ver")),
) -> list[dict[str, Any]]:
    return db.listar_workflows(empresa_do_usuario(usuario))


@app.post(
    "/api/workflows",
    tags=["Workflows"],
    summary="Cria fluxo",
    status_code=201,
)
def criar_workflow(
    entrada: WorkflowEntrada,
    usuario: dict[str, Any] = Depends(acesso.exigir("workflows.gerir")),
) -> dict[str, Any]:
    grafo = entrada.grafo or grafo_novo()
    empresa = empresa_do_usuario(usuario)
    try:
        saas.verificar_limite_fluxos(empresa)
        saas.verificar_grafo(empresa, grafo)
    except saas.LimitePlano as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    return db.criar_workflow(
        entrada.nome, entrada.descricao, grafo, entrada.ativo,
        empresa_id=empresa, autor=usuario.get("email"),
    )


@app.get(
    "/api/workflows/{id_workflow}",
    tags=["Workflows"],
    summary="Detalha fluxo",
)
def obter_workflow(
    id_workflow: str, usuario: dict[str, Any] = Depends(acesso.exigir("workflows.ver"))
) -> dict[str, Any]:
    return workflow_do_usuario(id_workflow, usuario)


@app.put(
    "/api/workflows/{id_workflow}",
    tags=["Workflows"],
    summary="Atualiza fluxo",
)
def atualizar_workflow(
    id_workflow: str,
    entrada: WorkflowAtualizacao,
    usuario: dict[str, Any] = Depends(acesso.exigir("workflows.gerir")),
) -> dict[str, Any]:
    workflow_do_usuario(id_workflow, usuario)
    try:
        saas.verificar_grafo(empresa_do_usuario(usuario), entrada.grafo)
    except saas.LimitePlano as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    workflow = db.atualizar_workflow(
        id_workflow,
        nome=entrada.nome,
        descricao=entrada.descricao,
        grafo=entrada.grafo,
        ativo=entrada.ativo,
        autor=usuario.get("email"),
    )
    if not workflow:
        raise HTTPException(status_code=404, detail="Fluxo não encontrado.")
    return workflow


@app.delete(
    "/api/workflows/{id_workflow}",
    tags=["Workflows"],
    summary="Remove fluxo",
)
def apagar_workflow(
    id_workflow: str, usuario: dict[str, Any] = Depends(acesso.exigir("workflows.gerir"))
) -> dict[str, Any]:
    workflow_do_usuario(id_workflow, usuario)
    if not db.apagar_workflow(id_workflow):
        raise HTTPException(status_code=404, detail="Fluxo não encontrado.")
    return {"removido": True, "id": id_workflow}


@app.post(
    "/api/workflows/{id_workflow}/executar",
    tags=["Workflows"],
    summary="Executa fluxo manualmente",
)
def executar(
    id_workflow: str,
    corpo: ExecucaoEntrada | None = None,
    usuario: dict[str, Any] = Depends(acesso.exigir("workflows.executar")),
) -> dict[str, Any]:
    workflow = workflow_do_usuario(id_workflow, usuario)
    entrada = corpo.entrada if corpo else {}
    try:
        return executar_workflow(workflow, entrada=entrada, gatilho="manual")
    except ErroWorkflow as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post(
    "/api/webhooks/{id_workflow}",
    tags=["Workflows"],
    summary="Dispara fluxo por webhook",
)
def webhook(
    id_workflow: str,
    corpo: Annotated[dict[str, Any] | None, Body()] = None,
) -> dict[str, Any]:
    workflow = db.obter_workflow(id_workflow)
    if not workflow:
        raise HTTPException(status_code=404, detail="Fluxo não encontrado.")
    try:
        return executar_workflow(workflow, entrada=corpo or {}, gatilho="webhook")
    except ErroWorkflow as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get(
    "/api/execucoes",
    tags=["Execuções"],
    summary="Lista execuções",
)
def listar_execucoes(
    limite: int = Query(default=50, ge=1, le=200),
    usuario: dict[str, Any] = Depends(acesso.exigir("execucoes.ver")),
) -> list[dict[str, Any]]:
    return db.listar_execucoes(limite, empresa_do_usuario(usuario))


@app.get(
    "/api/execucoes/{id_execucao}",
    tags=["Execuções"],
    summary="Detalha execução",
)
def obter_execucao(
    id_execucao: str, usuario: dict[str, Any] = Depends(acesso.exigir("execucoes.ver"))
) -> dict[str, Any]:
    execucao = db.obter_execucao(id_execucao)
    empresa = empresa_do_usuario(usuario)
    if not execucao or (empresa and execucao.get("empresa_id") != empresa):
        raise HTTPException(status_code=404, detail="Execução não encontrada.")
    return execucao


@app.get(
    "/api/credenciais",
    tags=["Credenciais"],
    summary="Lista credenciais mascaradas",
)
def listar_credenciais(
    usuario: dict[str, Any] = Depends(acesso.exigir("credenciais.ver")),
) -> list[dict[str, Any]]:
    return db.listar_credenciais(empresa_do_usuario(usuario))


@app.post(
    "/api/credenciais",
    tags=["Credenciais"],
    summary="Cria credencial cifrada",
    status_code=201,
)
def criar_credencial(
    entrada: CredencialEntrada,
    usuario: dict[str, Any] = Depends(acesso.exigir("credenciais.gerir")),
) -> dict[str, Any]:
    if bancos.arquivo_interno(entrada.dados.get("arquivo")):
        raise HTTPException(
            status_code=400, detail="Este arquivo é interno do Cloud e não pode virar conexão."
        )
    try:
        return db.criar_credencial(
            entrada.nome, entrada.tipo, entrada.dados, empresa_id=empresa_do_usuario(usuario)
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="Já existe uma credencial com esse nome."
        ) from exc


@app.delete(
    "/api/credenciais/{id_credencial}",
    tags=["Credenciais"],
    summary="Remove credencial",
)
def apagar_credencial(
    id_credencial: str, usuario: dict[str, Any] = Depends(acesso.exigir("credenciais.gerir"))
) -> dict[str, Any]:
    if not db.apagar_credencial(id_credencial, empresa_do_usuario(usuario)):
        raise HTTPException(status_code=404, detail="Credencial não encontrada.")
    return {"removido": True, "id": id_credencial}


@app.get(
    "/api/congelamentos",
    tags=["Congelamentos"],
    summary="Lista janelas de congelamento",
    dependencies=[Depends(acesso.exigir("agendamentos.ver"))],
)
def listar_congelamentos() -> list[dict[str, Any]]:
    return db.listar_congelamentos()


@app.post(
    "/api/congelamentos",
    tags=["Congelamentos"],
    summary="Cria janela de congelamento",
    status_code=201,
    dependencies=[Depends(acesso.exigir("agendamentos.gerir"))],
)
def criar_congelamento(entrada: CongelamentoEntrada) -> dict[str, Any]:
    try:
        return agendador.criar_congelamento(**entrada.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get(
    "/api/congelamentos/{id_congelamento}",
    tags=["Congelamentos"],
    summary="Detalha janela de congelamento",
    dependencies=[Depends(acesso.exigir("agendamentos.ver"))],
)
def obter_congelamento(id_congelamento: str) -> dict[str, Any]:
    item = db.obter_congelamento(id_congelamento)
    if not item:
        raise HTTPException(status_code=404, detail="Janela não encontrada.")
    return item


@app.delete(
    "/api/congelamentos/{id_congelamento}",
    tags=["Congelamentos"],
    summary="Remove janela de congelamento",
    dependencies=[Depends(acesso.exigir("agendamentos.gerir"))],
)
def apagar_congelamento(id_congelamento: str) -> dict[str, Any]:
    if not agendador.apagar_congelamento(id_congelamento):
        raise HTTPException(status_code=404, detail="Janela não encontrada.")
    return {"removido": True, "id": id_congelamento}


@app.post(
    "/api/congelamentos/{id_congelamento}/ativo",
    tags=["Congelamentos"],
    summary="Ativa ou pausa janela de congelamento",
    dependencies=[Depends(acesso.exigir("agendamentos.gerir"))],
)
def definir_congelamento_ativo(
    id_congelamento: str,
    entrada: CongelamentoAtivo,
) -> dict[str, Any]:
    item = agendador.definir_congelamento_ativo(id_congelamento, entrada.ativo)
    if not item:
        raise HTTPException(status_code=404, detail="Janela não encontrada.")
    return item


def _expressao_e_proxima(tipo: str, expressao: str) -> tuple[str, str]:
    try:
        normalizada = agendador.validar_expressao(tipo, expressao)
        return normalizada, agendador.proxima_execucao(tipo, normalizada)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get(
    "/api/agendamentos",
    tags=["Agendamentos"],
    summary="Lista agendamentos",
    dependencies=[Depends(acesso.exigir("agendamentos.ver"))],
)
def listar_agendamentos() -> list[dict[str, Any]]:
    return db.listar_agendamentos()


@app.post(
    "/api/agendamentos",
    tags=["Agendamentos"],
    summary="Cria agendamento recorrente",
    status_code=201,
    dependencies=[Depends(acesso.exigir("agendamentos.gerir"))],
)
def criar_agendamento(entrada: AgendamentoEntrada) -> dict[str, Any]:
    if not db.obter_workflow(entrada.workflow_id):
        raise HTTPException(status_code=404, detail="Fluxo não encontrado.")
    expressao, proxima = _expressao_e_proxima(entrada.tipo, entrada.expressao)
    return db.criar_agendamento(
        entrada.nome,
        entrada.workflow_id,
        entrada.tipo,
        expressao,
        proxima,
        entrada.entrada,
        entrada.ativo,
    )


@app.post(
    "/api/agendamentos/verificar",
    tags=["Agendamentos"],
    summary="Verifica agendamentos vencidos agora",
    dependencies=[Depends(acesso.exigir("agendamentos.gerir"))],
)
def verificar_agendamentos() -> dict[str, int]:
    return agendador.verificar_agendamentos()


@app.get(
    "/api/agendamentos/{id_agendamento}",
    tags=["Agendamentos"],
    summary="Detalha agendamento",
    dependencies=[Depends(acesso.exigir("agendamentos.ver"))],
)
def obter_agendamento(id_agendamento: str) -> dict[str, Any]:
    agendamento = db.obter_agendamento(id_agendamento)
    if not agendamento:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")
    return agendamento


@app.put(
    "/api/agendamentos/{id_agendamento}",
    tags=["Agendamentos"],
    summary="Atualiza agendamento",
    dependencies=[Depends(acesso.exigir("agendamentos.gerir"))],
)
def atualizar_agendamento(
    id_agendamento: str,
    entrada: AgendamentoAtualizacao,
) -> dict[str, Any]:
    atual = db.obter_agendamento(id_agendamento)
    if not atual:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")
    tipo = entrada.tipo or atual["tipo"]
    expressao = entrada.expressao or atual["expressao"]
    proxima = None
    if (
        entrada.tipo is not None
        or entrada.expressao is not None
        or (entrada.ativo is True and not atual["ativo"])
    ):
        expressao, proxima = _expressao_e_proxima(tipo, expressao)
    atualizado = db.atualizar_agendamento(
        id_agendamento,
        nome=entrada.nome,
        tipo=tipo,
        expressao=expressao,
        entrada=entrada.entrada,
        ativo=entrada.ativo,
        proxima_execucao=proxima,
    )
    return atualizado


@app.delete(
    "/api/agendamentos/{id_agendamento}",
    tags=["Agendamentos"],
    summary="Remove agendamento",
    dependencies=[Depends(acesso.exigir("agendamentos.gerir"))],
)
def apagar_agendamento(id_agendamento: str) -> dict[str, Any]:
    if not db.apagar_agendamento(id_agendamento):
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")
    return {"removido": True, "id": id_agendamento}


@app.post(
    "/api/agendamentos/{id_agendamento}/executar",
    tags=["Agendamentos"],
    summary="Executa agendamento agora",
    dependencies=[Depends(acesso.exigir("agendamentos.gerir"))],
)
def executar_agendamento(id_agendamento: str) -> dict[str, Any]:
    agendamento = db.obter_agendamento(id_agendamento)
    if not agendamento:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")
    try:
        return agendador.executar_agendamento(agendamento)
    except (ValueError, ErroWorkflow) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --------------------------------------------------------------------------- gatilhos de dados


def _credencial_banco(nome: str) -> dict[str, Any]:
    registro = db.obter_credencial(nome, mascarar_dados=False)
    if not registro:
        raise HTTPException(status_code=404, detail=f"Credencial '{nome}' não encontrada.")
    if registro.get("tipo") != "banco":
        raise HTTPException(status_code=400, detail="Escolha uma credencial do tipo banco.")
    return registro.get("dados", {})


@app.post(
    "/api/bancos/tabelas",
    tags=["Gatilhos"],
    summary="Lista as tabelas de uma conexão de banco",
    dependencies=[Depends(acesso.exigir("workflows.gerir"))],
)
def listar_tabelas_banco(entrada: BancoTabelas) -> dict[str, Any]:
    try:
        tabelas = bancos.listar_tabelas(_credencial_banco(entrada.credencial))
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - erro do banco vira mensagem para a tela
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"tabelas": tabelas}


@app.post(
    "/api/bancos/colunas",
    tags=["Gatilhos"],
    summary="Lista as colunas de uma tabela",
    dependencies=[Depends(acesso.exigir("workflows.gerir"))],
)
def listar_colunas_banco(entrada: BancoColunas) -> dict[str, Any]:
    try:
        colunas = bancos.listar_colunas(_credencial_banco(entrada.credencial), entrada.tabela)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"colunas": colunas}


@app.get(
    "/api/gatilhos",
    tags=["Gatilhos"],
    summary="Fluxos com gatilho de dados e o estado de cada um",
    dependencies=[Depends(acesso.exigir("workflows.ver"))],
)
def listar_gatilhos() -> list[dict[str, Any]]:
    return gatilhos.listar_status()


@app.post(
    "/api/gatilhos/verificar",
    tags=["Gatilhos"],
    summary="Verifica agora os gatilhos devidos",
    dependencies=[Depends(acesso.exigir("workflows.executar"))],
)
def verificar_gatilhos() -> dict[str, int]:
    return gatilhos.verificar_gatilhos()


@app.post(
    "/api/gatilhos/{id_workflow}/verificar",
    tags=["Gatilhos"],
    summary="Verifica o gatilho de um fluxo agora (mesmo pausado)",
    dependencies=[Depends(acesso.exigir("workflows.executar"))],
)
def verificar_gatilho(id_workflow: str) -> dict[str, Any]:
    workflow = db.obter_workflow(id_workflow)
    if not workflow or not gatilhos.no_sentinela(workflow):
        raise HTTPException(status_code=404, detail="Fluxo com gatilho de dados não encontrado.")
    contadores = gatilhos.verificar_gatilhos(id_workflow)
    estado = db.obter_gatilho(id_workflow) or {}
    return {**contadores, "ultimo_erro": estado.get("ultimo_erro")}


@app.post(
    "/api/gatilhos/{id_workflow}/reiniciar",
    tags=["Gatilhos"],
    summary="Recomeça o gatilho (novo ponto de partida)",
    dependencies=[Depends(acesso.exigir("workflows.gerir"))],
)
def reiniciar_gatilho(id_workflow: str) -> dict[str, Any]:
    if not gatilhos.reiniciar(id_workflow):
        raise HTTPException(status_code=404, detail="Este fluxo ainda não tem estado de gatilho.")
    return {"reiniciado": True, "id": id_workflow}


# --------------------------------------------------------------------------- modelos prontos


@app.get(
    "/api/modelos",
    tags=["Modelos"],
    summary="Lista os modelos",
)
def listar_modelos(
    usuario: dict[str, Any] = Depends(acesso.exigir("workflows.ver")),
) -> list[dict[str, Any]]:
    # ``plano_minimo``: pacotes por setor ficam a partir do Essencial; ``bloqueado`` diz se o
    # plano da empresa (modo SaaS) ainda não libera o modelo — ele aparece, com cadeado.
    liberados = saas.modelos_liberados(empresa_do_usuario(usuario))
    return [
        {
            **modelo,
            "plano_minimo": saas.plano_minimo_do_modelo(modelo["id"]),
            "bloqueado": liberados is not None and modelo["id"] not in liberados,
        }
        for modelo in modelos_prontos.MODELOS
    ]


@app.post(
    "/api/intencao",
    tags=["Modelos"],
    summary="Entende uma descrição e sugere modelos (sem IA, por palavras-chave)",
    dependencies=[Depends(acesso.exigir("workflows.ver"))],
)
def entender_intencao(entrada: IntencaoEntrada) -> dict[str, Any]:
    resultado = intencao.sugerir(entrada.texto)
    melhor = resultado["sugestoes"][0] if resultado["sugestoes"] else None
    db.registrar_intencao(
        entrada.texto,
        resultado["confianca"],
        melhor["recomendado"] if melhor else None,
        melhor["pontos"] if melhor else None,
    )
    return resultado


@app.get(
    "/api/intencoes",
    tags=["Modelos"],
    summary="Descrições recebidas (filtre por confiança=baixa para achar modelos que faltam)",
    dependencies=[Depends(acesso.exigir("workflows.gerir"))],
)
def listar_intencoes(
    limite: int = Query(default=100, ge=1, le=500),
    confianca: str | None = Query(default=None, pattern="^(alta|media|baixa)$"),
) -> list[dict[str, Any]]:
    return db.listar_intencoes(limite, confianca)


@app.post(
    "/api/modelos/banco-exemplo",
    tags=["Modelos"],
    summary="Cria uma loja SQLite de exemplo e a credencial para testar os modelos",
    status_code=201,
    dependencies=[
        Depends(acesso.exigir("workflows.gerir")),
        Depends(acesso.exigir("credenciais.gerir")),
    ],
)
def criar_banco_exemplo() -> dict[str, Any]:
    return modelos_prontos.criar_banco_exemplo()


@app.post(
    "/api/modelos/{id_modelo}/usar",
    tags=["Modelos"],
    summary="Cria um fluxo (pausado) a partir do modelo",
    status_code=201,
)
def usar_modelo(
    id_modelo: str,
    entrada: ModeloUso,
    usuario: dict[str, Any] = Depends(acesso.exigir("workflows.gerir")),
) -> dict[str, Any]:
    empresa = empresa_do_usuario(usuario)
    try:
        saas.verificar_limite_fluxos(empresa)
        saas.verificar_modelo(empresa, id_modelo)
    except saas.LimitePlano as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    try:
        return modelos_prontos.usar(
            id_modelo,
            entrada.parametros,
            entrada.nome,
            empresa_id=empresa,
            autor=usuario.get("email"),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Modelo não encontrado.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def main() -> None:
    import uvicorn

    uvicorn.run(app, host=HOST, port=PORTA)


if __name__ == "__main__":
    main()
