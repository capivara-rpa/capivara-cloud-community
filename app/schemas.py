from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class WorkflowEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    descricao: str = ""
    grafo: dict[str, Any] = Field(default_factory=dict)
    ativo: bool = True


class WorkflowAtualizacao(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=120)
    descricao: str | None = None
    grafo: dict[str, Any] | None = None
    ativo: bool | None = None


class ExecucaoEntrada(BaseModel):
    entrada: dict[str, Any] = Field(default_factory=dict)


class CredencialEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    tipo: str = Field(min_length=1, max_length=40)
    dados: dict[str, Any] = Field(default_factory=dict)


class AgendamentoEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    workflow_id: str = Field(min_length=1, max_length=80)
    tipo: Literal["intervalo", "diario", "cron"] = "intervalo"
    expressao: str = Field(min_length=1, max_length=120)
    entrada: dict[str, Any] = Field(default_factory=dict)
    ativo: bool = True


class AgendamentoAtualizacao(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=120)
    tipo: Literal["intervalo", "diario", "cron"] | None = None
    expressao: str | None = Field(default=None, min_length=1, max_length=120)
    entrada: dict[str, Any] | None = None
    ativo: bool | None = None


class CongelamentoEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    tipo: Literal["data", "semanal"] = "semanal"
    data: str | None = Field(default=None, max_length=10)
    dia_semana: int | None = Field(default=None, ge=1, le=7)
    hora_inicio: str = Field(default="23:00", max_length=5)
    hora_fim: str = Field(default="06:00", max_length=5)
    ativo: bool = True


class CongelamentoAtivo(BaseModel):
    ativo: bool


class LoginEntrada(BaseModel):
    email: str = Field(min_length=1, max_length=160)
    senha: str = Field(min_length=1, max_length=200)


class UsuarioEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=1, max_length=160)
    senha: str = Field(min_length=6, max_length=200)
    admin: bool = False
    empresa_id: str | None = None
    papeis: list[str] = Field(default_factory=list)


class UsuarioAcao(BaseModel):
    ativo: bool | None = None
    admin: bool | None = None
    senha: str | None = Field(default=None, min_length=6, max_length=200)


class PapelEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    descricao: str = ""
    permissoes: list[str] = Field(default_factory=list)


class PapelPermissoes(BaseModel):
    permissoes: list[str] = Field(default_factory=list)


class PapelUsuario(BaseModel):
    papel_id: str = Field(min_length=1, max_length=80)


class EmpresaEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=120)


class BancoTabelas(BaseModel):
    credencial: str = Field(min_length=1, max_length=80)


class BancoColunas(BaseModel):
    credencial: str = Field(min_length=1, max_length=80)
    tabela: str = Field(min_length=1, max_length=200)


class IntencaoEntrada(BaseModel):
    texto: str = Field(min_length=1, max_length=500)


class ModeloUso(BaseModel):
    nome: str | None = Field(default=None, max_length=120)
    parametros: dict[str, Any] = Field(default_factory=dict)
