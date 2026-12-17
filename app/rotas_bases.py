"""Rotas de "Minhas bases": criar, editar, tratar, importar e baixar as tabelas do cliente."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import acesso, bases, db, saas

rotas = APIRouter(prefix="/api/bases", tags=["Minhas bases"])
VER = acesso.exigir("bases.ver")
GERIR = acesso.exigir("bases.gerir")
APAGAR = acesso.exigir("bases.apagar")
EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class Frase(BaseModel):
    frase: str = Field(max_length=4000)
    assunto: str | None = Field(default=None, max_length=200)


class Arquivo(BaseModel):
    nome: str = Field(max_length=255)
    base64: str = Field(max_length=14_500_000)


class Coluna(BaseModel):
    rotulo: str = Field(max_length=120)
    tipo: str | None = None
    opcoes: list[str] | None = Field(default=None, max_length=50)
    origem: str | None = None


class TabelaNova(BaseModel):
    rotulo: str = Field(max_length=120)
    colunas: list[Coluna] = Field(max_length=200)
    arquivo: Arquivo | None = None


class Renomear(BaseModel):
    rotulo: str = Field(max_length=120)


class ColunaMudanca(BaseModel):
    rotulo: str | None = Field(default=None, max_length=120)
    tipo: str | None = None
    opcoes: list[str] | None = Field(default=None, max_length=50)


class Valores(BaseModel):
    valores: dict[str, Any]


class Ids(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=bases.LIMITE_LINHAS)


class Tratamento(BaseModel):
    acao: str
    colunas: list[str] = Field(default_factory=list, max_length=bases.LIMITE_COLUNAS)
    opcoes: dict[str, Any] = Field(default_factory=dict)
    aplicar: bool = False


class Importacao(BaseModel):
    arquivo: Arquivo
    chave: str | None = None


class FluxoNovo(BaseModel):
    quando: str
    coluna: str | None = None
    dias: int = Field(default=3, ge=0, le=365)


def _empresa(usuario: dict[str, Any]) -> str | None:
    from .main import empresa_do_usuario

    return empresa_do_usuario(usuario)


def _autor(usuario: dict[str, Any]) -> str:
    return str(usuario.get("nome") or usuario.get("email") or "")


def _pode_apagar(usuario: dict[str, Any]) -> bool:
    return bool(usuario.get("admin")) or "bases.apagar" in usuario.get("permissoes", [])


def _fazer(funcao: Callable[..., Any], *args: Any, **opcoes: Any) -> Any:
    try:
        return funcao(*args, **opcoes)
    except bases.SemPermissao as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except bases.ErroBase as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except saas.LimitePlano as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc


def _arquivo(corpo: Arquivo | None) -> dict[str, str] | None:
    return corpo.model_dump() if corpo else None


# ------------------------------------------------------------------ jornada (perguntas)


@rotas.post("/entender", summary="O que você quer salvar? → nome e campos sugeridos")
def entender(corpo: Frase, _: dict[str, Any] = Depends(GERIR)) -> dict[str, Any]:
    return _fazer(bases.entender_assunto, corpo.frase)


@rotas.post("/entender-campos", summary="O que você quer guardar? → colunas com tipo")
def entender_campos(corpo: Frase, _: dict[str, Any] = Depends(GERIR)) -> dict[str, Any]:
    return {"colunas": _fazer(bases.entender_campos, corpo.frase, corpo.assunto)}


@rotas.post("/espiar", summary="Lê uma planilha e sugere as colunas, sem salvar nada")
def espiar(corpo: Arquivo, usuario: dict[str, Any] = Depends(GERIR)) -> dict[str, Any]:
    return _fazer(bases.espiar, _empresa(usuario), corpo.model_dump())


# ------------------------------------------------------------------ tabelas


@rotas.get("", summary="Lista as tabelas do cliente")
def listar(usuario: dict[str, Any] = Depends(VER)) -> dict[str, Any]:
    return {**_fazer(bases.listar, _empresa(usuario)), "tipos": bases.TIPOS,
            "assuntos": list(bases.ASSUNTOS)}  # fmt: skip


@rotas.post("", summary="Cria uma tabela (vazia ou já com a planilha)", status_code=201)
def criar(corpo: TabelaNova, usuario: dict[str, Any] = Depends(GERIR)) -> dict[str, Any]:
    tabela = _fazer(
        bases.criar, _empresa(usuario), corpo.rotulo, [c.model_dump() for c in corpo.colunas],
        arquivo=_arquivo(corpo.arquivo), autor=_autor(usuario),
    )  # fmt: skip
    db.registrar_auditoria("base.criar", _autor(usuario), alvo=tabela["nome"])
    return tabela


@rotas.post("/copia", summary="Guarda uma cópia de segurança agora")
def copiar(usuario: dict[str, Any] = Depends(GERIR)) -> dict[str, Any]:
    return _fazer(bases.copiar_agora, _empresa(usuario))


@rotas.get("/excel", summary="Baixa todas as tabelas em uma planilha")
def baixar_tudo(usuario: dict[str, Any] = Depends(VER)) -> Response:
    return _planilha(*_fazer(bases.para_excel, _empresa(usuario)))


def _planilha(nome: str, dados: bytes) -> Response:
    return Response(
        dados, media_type=EXCEL, headers={"Content-Disposition": f'attachment; filename="{nome}"'}
    )


@rotas.get("/{tabela}", summary="Linhas da tabela, com busca, ordem e página")
def abrir(
    tabela: str,
    busca: str = Query(default="", max_length=200),
    ordem: str = "",
    decrescente: bool = False,
    conferir: bool = False,
    pagina: int = Query(default=1, ge=1),
    usuario: dict[str, Any] = Depends(VER),
) -> dict[str, Any]:
    return _fazer(
        bases.abrir, _empresa(usuario), tabela, busca=busca, ordem=ordem,
        decrescente=decrescente, conferir=conferir, pagina=pagina,
    )  # fmt: skip


@rotas.patch("/{tabela}", summary="Muda o nome que aparece na tela")
def renomear(
    tabela: str, corpo: Renomear, usuario: dict[str, Any] = Depends(GERIR)
) -> dict[str, str]:
    return _fazer(bases.renomear, _empresa(usuario), tabela, corpo.rotulo)


@rotas.delete("/{tabela}", summary="Apaga a tabela (com cópia de segurança antes)")
def apagar(tabela: str, usuario: dict[str, Any] = Depends(APAGAR)) -> dict[str, bool]:
    _fazer(bases.apagar, _empresa(usuario), tabela)
    db.registrar_auditoria("base.apagar", _autor(usuario), alvo=tabela)
    return {"removido": True}


@rotas.get("/{tabela}/excel", summary="Baixa a tabela em uma planilha")
def baixar(tabela: str, usuario: dict[str, Any] = Depends(VER)) -> Response:
    return _planilha(*_fazer(bases.para_excel, _empresa(usuario), tabela))


# ------------------------------------------------------------------ linhas e colunas


@rotas.post("/{tabela}/linhas", summary="Adiciona uma linha", status_code=201)
def nova_linha(
    tabela: str, corpo: Valores, usuario: dict[str, Any] = Depends(GERIR)
) -> dict[str, Any]:
    return _fazer(bases.salvar_linha, _empresa(usuario), tabela, corpo.valores)


@rotas.put("/{tabela}/linhas/{id_linha}", summary="Altera células de uma linha")
def mudar_linha(
    tabela: str, id_linha: int, corpo: Valores, usuario: dict[str, Any] = Depends(GERIR)
) -> dict[str, Any]:
    return _fazer(bases.salvar_linha, _empresa(usuario), tabela, corpo.valores, id_linha)


@rotas.post("/{tabela}/linhas/apagar", summary="Apaga linhas (dá para desfazer)")
def apagar_linhas(
    tabela: str, corpo: Ids, usuario: dict[str, Any] = Depends(APAGAR)
) -> dict[str, int]:
    feito = _fazer(
        bases.apagar_linhas, _empresa(usuario), tabela, corpo.ids, autor=_autor(usuario)
    )
    db.registrar_auditoria(
        "base.apagar_linhas", _autor(usuario), alvo=tabela, detalhe=f"{feito['apagadas']} linhas"
    )
    return feito


@rotas.post("/{tabela}/colunas", summary="Adiciona uma coluna", status_code=201)
def nova_coluna(
    tabela: str, corpo: Coluna, usuario: dict[str, Any] = Depends(GERIR)
) -> dict[str, Any]:
    return _fazer(
        bases.criar_coluna, _empresa(usuario), tabela, corpo.rotulo, corpo.tipo, corpo.opcoes,
        autor=_autor(usuario),
    )  # fmt: skip


@rotas.patch("/{tabela}/colunas/{coluna}", summary="Muda nome, tipo ou opções da coluna")
def mudar_coluna(
    tabela: str, coluna: str, corpo: ColunaMudanca, usuario: dict[str, Any] = Depends(GERIR)
) -> dict[str, Any]:
    return _fazer(
        bases.mudar_coluna, _empresa(usuario), tabela, coluna, rotulo=corpo.rotulo,
        tipo=corpo.tipo, opcoes=corpo.opcoes, autor=_autor(usuario),
    )  # fmt: skip


@rotas.delete("/{tabela}/colunas/{coluna}", summary="Apaga a coluna (dá para desfazer)")
def apagar_coluna(
    tabela: str, coluna: str, usuario: dict[str, Any] = Depends(APAGAR)
) -> dict[str, bool]:
    _fazer(bases.apagar_coluna, _empresa(usuario), tabela, coluna, autor=_autor(usuario))
    db.registrar_auditoria("base.apagar_coluna", _autor(usuario), alvo=f"{tabela}.{coluna}")
    return {"removido": True}


# ------------------------------------------------------------------ em massa


@rotas.post("/{tabela}/tratar", summary="Trata os dados (prévia ou aplicado)")
def tratar(
    tabela: str, corpo: Tratamento, usuario: dict[str, Any] = Depends(GERIR)
) -> dict[str, Any]:
    if corpo.aplicar and corpo.acao in bases.APAGAM and not _pode_apagar(usuario):
        raise HTTPException(status_code=403, detail="Você não tem permissão para apagar linhas.")
    return _fazer(
        bases.tratar, _empresa(usuario), tabela, corpo.acao, corpo.colunas, corpo.opcoes,
        aplicar=corpo.aplicar, autor=_autor(usuario),
    )  # fmt: skip


@rotas.post("/{tabela}/etapas/{etapa}/voltar", summary="Volta para antes desta etapa")
def voltar(
    tabela: str, etapa: int, usuario: dict[str, Any] = Depends(GERIR)
) -> dict[str, Any]:
    return _fazer(
        bases.voltar, _empresa(usuario), tabela, etapa, autor=_autor(usuario),
        pode_apagar=_pode_apagar(usuario),
    )  # fmt: skip


@rotas.post("/{tabela}/importar", summary="Traz uma planilha para a tabela")
def importar(
    tabela: str, corpo: Importacao, usuario: dict[str, Any] = Depends(GERIR)
) -> dict[str, Any]:
    return _fazer(
        bases.importar, _empresa(usuario), tabela, corpo.arquivo.model_dump(),
        chave=corpo.chave, autor=_autor(usuario),
    )  # fmt: skip


@rotas.post("/{tabela}/fluxo", summary="Cria um fluxo ligado à tabela", status_code=201)
def criar_fluxo(
    tabela: str,
    corpo: FluxoNovo,
    usuario: dict[str, Any] = Depends(GERIR),
    _: dict[str, Any] = Depends(acesso.exigir("workflows.gerir")),
) -> dict[str, Any]:
    return _fazer(
        bases.criar_fluxo, _empresa(usuario), tabela, corpo.quando, coluna=corpo.coluna,
        dias=corpo.dias, autor=usuario.get("email"),
    )  # fmt: skip
