"""Motor de execução dos fluxos.

Percorre o grafo do Drawflow a partir do gatilho e registra cada passo (trace). Além do
caminho linear, entende:

- **Condição** (2 saídas) e **Escolher** (até 4 casos + "senão");
- **Para cada item** (C1): a saída 1 roda uma vez por item da lista (``{{ item }}``,
  ``{{ indice }}``); a saída 2 continua depois, com os resultados;
- **Tentativas e continuar em erro** (C2): campos ``_tentativas``, ``_intervalo`` e
  ``_continuar_em_erro`` em qualquer nó de ação;
- **Simulação** (C10): nós que mandam algo para fora (e-mail, WhatsApp, APIs...) não são
  chamados — o passo mostra o que *seria* enviado, já com as variáveis resolvidas;
- **Esperar** (C6, jornadas): pausa a execução por minutos/horas/dias. O estado fica em
  ``esperas`` e o agendador retoma no horário (``jornadas.retomar_vencidas``);
- **Iniciar outro fluxo**: dispara um fluxo com ``entrada`` própria (ex.: uma jornada por
  contato dentro de um "para cada").
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

from . import db
from .connectors import CATALOGO_POR_TIPO, TIPOS_FUNCOES, executar
from .gatilhos import TIPOS_SENTINELA
from .security import mascarar
from .template import json_ou_texto, resolver_template

LIMITE_PASSOS = 2000
LIMITE_ITENS = 1000
LIMITE_PROFUNDIDADE = 5
OPCOES_DO_NO = ("_tentativas", "_intervalo", "_continuar_em_erro")

# Nós sem efeito fora do Cloud: rodam de verdade na simulação.
TIPOS_SEGUROS = (
    {
        "gatilho_manual",
        "gatilho_webhook",
        "gatilho_whatsapp",
        "gatilho_lagoa",
        "gatilho_loja",
        "condicao",
        "escolher",
        "para_cada",
        "json",
        "variavel",
        "transformar",
        "log",
        "fim",
        "espera",
        "esperar",
        "renderizar_template",
        "validar_variaveis",
        "mesclar_dados",
        "mapear_valores",
        "tabela_decisao",
        "utilidades_br",
        "verificar_supressao",
    }
    | TIPOS_SENTINELA
    | set(TIPOS_FUNCOES)
)


class ErroWorkflow(Exception):
    pass


class _ErroNo(Exception):
    """Falha de um nó que encerra a execução."""


class _Pausa(Exception):
    def __init__(self, no: dict[str, Any], retomar_em: datetime, config: dict[str, Any]):
        super().__init__("pausa")
        self.no = no
        self.retomar_em = retomar_em
        self.config = config
        self.proximo: dict[str, str] | None = None


def _dados_do_grafo(grafo: dict[str, Any]) -> dict[str, Any]:
    try:
        return grafo["drawflow"]["Home"]["data"]
    except (KeyError, TypeError):
        return {}


def _parsear(grafo: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], list[dict[str, str]]]:
    dados = _dados_do_grafo(grafo)
    nos: dict[str, dict[str, Any]] = {}
    arestas: list[dict[str, str]] = []
    for id_no, bruto in dados.items():
        id_texto = str(id_no)
        dados_no = bruto.get("data") or {}
        tipo = str(dados_no.get("tipo") or bruto.get("name") or "")
        if not tipo:
            continue
        nome_padrao = CATALOGO_POR_TIPO.get(tipo, {}).get("nome")
        nos[id_texto] = {
            "id": id_texto,
            "tipo": tipo,
            "nome": str(dados_no.get("nome") or nome_padrao or tipo),
            "config": dados_no.get("config") or {},
        }
        for nome_saida, saida in (bruto.get("outputs") or {}).items():
            for conexao in saida.get("connections") or []:
                arestas.append(
                    {
                        "source": id_texto,
                        "target": str(conexao.get("node")),
                        "source_output": str(nome_saida),
                    }
                )
    return nos, arestas


def _no_inicial(nos: dict[str, dict[str, Any]], arestas: list[dict[str, str]]) -> str | None:
    for id_no, no in nos.items():
        if no["tipo"].startswith("gatilho_"):
            return id_no
    destinos = {aresta["target"] for aresta in arestas}
    candidatos = [id_no for id_no in nos if id_no not in destinos]
    if candidatos:
        return candidatos[0]
    return next(iter(nos), None)


def _saida_por_numero(candidatas: list[dict[str, str]], numero: int) -> dict[str, str] | None:
    for aresta in candidatas:
        if aresta["source_output"] == f"output_{numero}":
            return aresta
    return None


def _proximo(
    no: dict[str, Any],
    arestas: list[dict[str, str]],
    saida: dict[str, Any],
) -> dict[str, str] | None:
    candidatas = [aresta for aresta in arestas if aresta["source"] == no["id"]]
    if not candidatas:
        return None
    if no["tipo"] in {"condicao", "verificar_supressao"}:
        verdadeiro = bool(saida.get("resultado"))
        aceitas = {"output_1", "true"} if verdadeiro else {"output_2", "false"}
        for aresta in candidatas:
            if aresta["source_output"] in aceitas:
                return aresta
        return None
    if no["tipo"] == "escolher":
        return _saida_por_numero(candidatas, int(saida.get("saida") or 5))
    if no["tipo"] == "para_cada":
        return _saida_por_numero(candidatas, 2)
    return candidatas[0]


def _lista_do_config(valor: Any) -> list[Any]:
    valor = json_ou_texto(valor, [])
    if valor in (None, ""):
        return []
    if isinstance(valor, dict):
        for chave in ("itens", "items", "linhas", "registros", "dados", "resultado", "json"):
            if isinstance(valor.get(chave), list):
                return valor[chave]
        return [valor]
    if isinstance(valor, list):
        return valor
    if isinstance(valor, str):
        return [parte.strip() for parte in valor.replace(";", ",").split(",") if parte.strip()]
    return [valor]


def duracao_espera(config: dict[str, Any]) -> timedelta:
    try:
        quantidade = float(str(config.get("quantidade") or 1).replace(",", "."))
    except ValueError as exc:
        raise ValueError("Quantidade da espera precisa ser um número.") from exc
    unidade = str(config.get("unidade") or "dias").lower()
    fatores = {"minutos": 60, "horas": 3600, "dias": 86400}
    if unidade not in fatores:
        raise ValueError("Unidade da espera: minutos, horas ou dias.")
    segundos = quantidade * fatores[unidade]
    if not 60 <= segundos <= 365 * 86400:
        raise ValueError("A espera precisa ficar entre 1 minuto e 365 dias.")
    return timedelta(seconds=segundos)


class _Execucao:
    def __init__(
        self,
        workflow: dict[str, Any],
        execucao: dict[str, Any],
        contexto: dict[str, Any],
        simulacao: bool,
        passos_feitos: int = 0,
    ) -> None:
        self.workflow = workflow
        self.execucao = execucao
        self.contexto = contexto
        self.simulacao = simulacao
        self.nos, self.arestas = _parsear(workflow.get("grafo") or {})
        self.passos_feitos = passos_feitos
        self.dentro_de_loop = 0

    # ------------------------------------------------------------------ nós
    def _registrar(self, no, status, inicio, relogio, config, saida, erro=None, sufixo=""):
        db.registrar_passo(
            self.execucao["id"],
            node_id=no["id"],
            node_nome=no["nome"] + sufixo,
            tipo=no["tipo"],
            status=status,
            inicio=inicio,
            fim=db.agora(),
            duracao_ms=int((time.perf_counter() - relogio) * 1000),
            entrada={"config": mascarar(config)},
            saida=saida,
            erro=erro,
        )

    def _chamar(self, no: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
        tipo = no["tipo"]
        if tipo == "esperar":
            resolvido = resolver_template(config, self.contexto)
            duracao = duracao_espera(resolvido)
            if self.simulacao:
                return {"simulado": True, "esperaria_segundos": int(duracao.total_seconds())}
            if self.dentro_de_loop:
                raise ValueError(
                    "Esperar não funciona dentro de 'Para cada item'. Use 'Iniciar outro fluxo' "
                    "para abrir uma jornada por contato."
                )
            raise _Pausa(no, datetime.now(UTC) + duracao, resolvido)
        if tipo == "iniciar_fluxo":
            return self._iniciar_fluxo(resolver_template(config, self.contexto))
        if tipo == "espera" and self.simulacao:
            return {"simulado": True, "segundos": 0}
        if self.simulacao and tipo not in TIPOS_SEGUROS:
            resolvido = resolver_template(config, self.contexto)
            return {
                "simulado": True,
                "mensagem": "Simulação: nada foi enviado. Veja abaixo o que seria usado.",
                "config": mascarar(resolvido),
            }
        return executar(tipo, config, self.contexto)

    def _iniciar_fluxo(self, config: dict[str, Any]) -> dict[str, Any]:
        alvo_id = str(config.get("workflow_id") or "").strip()
        alvo = db.obter_workflow(alvo_id) if alvo_id else None
        if not alvo:
            raise ValueError("Escolha o fluxo a iniciar (workflow_id).")
        if alvo_id == self.workflow["id"]:
            raise ValueError("Um fluxo não pode iniciar a si mesmo.")
        profundidade = int(self.contexto.get("_profundidade") or 0) + 1
        if profundidade > LIMITE_PROFUNDIDADE:
            raise ValueError("Fluxos encadeados demais (máximo de 5 níveis).")
        entrada = json_ou_texto(config.get("entrada"), {}) or {}
        if not isinstance(entrada, dict):
            entrada = {"valor": entrada}
        if self.simulacao:
            return {"simulado": True, "iniciaria": alvo["nome"], "entrada": entrada}
        filho = executar_workflow(
            alvo, entrada, gatilho=f"fluxo:{self.workflow['id']}", _profundidade=profundidade
        )
        return {"execucao_id": filho["id"], "status": filho["status"], "fluxo": alvo["nome"]}

    def executar_no(self, no: dict[str, Any], sufixo: str = "") -> dict[str, Any]:
        self.passos_feitos += 1
        if self.passos_feitos > LIMITE_PASSOS:
            raise _ErroNo(
                f"Limite de {LIMITE_PASSOS} passos atingido. Verifique se o fluxo tem um ciclo."
            )
        config = dict(no["config"])
        opcoes = {chave: config.pop(chave, None) for chave in OPCOES_DO_NO}
        try:
            tentativas = 1 + max(0, min(int(opcoes["_tentativas"] or 0), 5))
            intervalo = max(0.0, min(float(opcoes["_intervalo"] or 0), 30.0))
        except (TypeError, ValueError):
            tentativas, intervalo = 1, 0.0
        continuar = str(opcoes["_continuar_em_erro"]).lower() in {"true", "1", "sim", "on"}
        inicio = db.agora()
        relogio = time.perf_counter()
        ultimo_erro: Exception | None = None
        numero = 0
        for numero in range(tentativas):
            try:
                saida = self._chamar(no, config)
                break
            except _Pausa:
                raise
            except Exception as exc:  # noqa: BLE001 - vira trace do usuário
                ultimo_erro = exc
                if numero < tentativas - 1:
                    time.sleep(intervalo)
        else:
            mensagem = str(ultimo_erro)
            if tentativas > 1:
                mensagem = f"{mensagem} (após {tentativas} tentativas)"
            if continuar:
                saida = {"falhou": True, "erro": mensagem}
                self._registrar(no, "erro", inicio, relogio, config, saida, mensagem, sufixo)
                self.contexto["passos"][no["id"]] = saida
                self.contexto["ultimo"] = saida
                return saida
            self._registrar(no, "erro", inicio, relogio, config, {}, mensagem, sufixo)
            raise _ErroNo(mensagem)
        if saida.get("amostra") and not self.contexto["entrada"]:
            # Gatilho de dados rodado à mão: o registro de amostra vira a entrada.
            self.contexto["entrada"] = saida.get("entrada") or {}
            self.contexto["gatilho"]["body"] = self.contexto["entrada"]
        if numero:
            saida = {**saida, "_tentativas_usadas": numero + 1}
        self.contexto["passos"][no["id"]] = saida
        self.contexto["ultimo"] = saida
        self._registrar(no, "concluido", inicio, relogio, config, saida, None, sufixo)
        return saida

    # ------------------------------------------------------------------ caminho
    def rodar_cadeia(
        self, atual: str | None, sufixo: str = "", parar_em: str | None = None
    ) -> bool:
        """Executa a partir de ``atual``. Devolve ``True`` se chegou a um nó Fim."""
        while atual and atual != parar_em:
            no = self.nos.get(atual)
            if not no:
                raise _ErroNo(f"Nó não encontrado: {atual}")
            if no["tipo"] == "para_cada":
                saida = self._para_cada(no, sufixo)
            else:
                try:
                    saida = self.executar_no(no, sufixo)
                except _Pausa as pausa:
                    pausa.proximo = _proximo(no, self.arestas, {})
                    raise
            if no["tipo"] == "fim" or saida.get("fim"):
                return True
            proximo = _proximo(no, self.arestas, saida)
            atual = proximo["target"] if proximo else None
        return False

    def _para_cada(self, no: dict[str, Any], sufixo: str) -> dict[str, Any]:
        inicio = db.agora()
        relogio = time.perf_counter()
        try:
            config = resolver_template(dict(no["config"]), self.contexto)
        except ValueError as exc:
            self._registrar(no, "erro", inicio, relogio, no["config"], {}, str(exc), sufixo)
            raise _ErroNo(str(exc)) from exc
        itens = _lista_do_config(config.get("lista"))
        try:
            limite = max(1, min(int(config.get("limite") or LIMITE_ITENS), LIMITE_ITENS))
        except (TypeError, ValueError):
            limite = LIMITE_ITENS
        itens = itens[:limite]
        candidatas = [a for a in self.arestas if a["source"] == no["id"]]
        corpo = _saida_por_numero(candidatas, 1)
        anterior = (self.contexto.get("item"), self.contexto.get("indice"))
        resultados: list[Any] = []
        self.dentro_de_loop += 1
        try:
            for indice, item in enumerate(itens):
                self.contexto["item"] = item
                self.contexto["indice"] = indice
                self.contexto["ultimo"] = {"item": item}
                if corpo:
                    self.rodar_cadeia(
                        corpo["target"], f"{sufixo} · item {indice + 1}", parar_em=no["id"]
                    )
                if len(resultados) < 50:
                    resultados.append(self.contexto.get("ultimo"))
        finally:
            self.dentro_de_loop -= 1
            self.contexto["item"], self.contexto["indice"] = anterior
        saida = {"itens": len(itens), "resultados": resultados}
        self.passos_feitos += 1
        self.contexto["passos"][no["id"]] = saida
        self.contexto["ultimo"] = saida
        self._registrar(no, "concluido", inicio, relogio, config, saida, None, sufixo)
        return saida


def _concluir(
    run: _Execucao, inicio_relogio: float, atual: str | None, duracao_anterior: int = 0
) -> dict[str, Any]:
    status, erro = "concluido", None
    try:
        run.rodar_cadeia(atual)
    except _Pausa as pausa:
        from . import jornadas

        jornadas.pausar(run, pausa)
        status = "aguardando"
    except _ErroNo as exc:
        status, erro = "erro", str(exc)
    duracao = duracao_anterior + int((time.perf_counter() - inicio_relogio) * 1000)
    if status == "aguardando":
        db.marcar_execucao(run.execucao["id"], "aguardando")
    else:
        db.finalizar_execucao(run.execucao["id"], status, erro, duracao)
    return db.obter_execucao(run.execucao["id"]) or run.execucao


def executar_workflow(
    workflow: dict[str, Any],
    entrada: dict[str, Any] | None = None,
    gatilho: str = "manual",
    *,
    simulacao: bool = False,
    reprocessada_de: str | None = None,
    _profundidade: int = 0,
) -> dict[str, Any]:
    entrada = entrada or {}
    nos, arestas = _parsear(workflow.get("grafo") or {})
    if not nos:
        raise ErroWorkflow("O fluxo está vazio. Adicione um nó de gatilho e uma ação.")
    from . import saas

    if not simulacao:
        try:
            saas.verificar_limite_execucao(workflow)
        except saas.LimitePlano as exc:
            raise ErroWorkflow(str(exc)) from exc
    execucao = db.criar_execucao(
        workflow["id"],
        workflow["nome"],
        "simulacao" if simulacao else gatilho,
        entrada,
        simulacao=simulacao,
        reprocessada_de=reprocessada_de,
        empresa_id=workflow.get("empresa_id"),
    )
    contexto: dict[str, Any] = {
        "entrada": entrada,
        "gatilho": {"tipo": gatilho, "body": entrada},
        "passos": {},
        "ultimo": None,
        "vars": {},
        "item": None,
        "indice": None,
        "execucao": {"id": execucao["id"], "inicio": execucao["inicio"]},
        "workflow": {"id": workflow["id"], "nome": workflow["nome"]},
        "simulacao": simulacao,
        "_profundidade": _profundidade,
    }
    run = _Execucao(workflow, execucao, contexto, simulacao)
    marca = saas.empresa_da_execucao.set(workflow.get("empresa_id"))
    try:
        return _concluir(run, time.perf_counter(), _no_inicial(nos, arestas))
    finally:
        saas.empresa_da_execucao.reset(marca)


def retomar_execucao(espera: dict[str, Any], workflow: dict[str, Any]) -> dict[str, Any]:
    """Continua uma execução pausada num nó Esperar (chamado pelo agendador)."""
    execucao = db.obter_execucao(espera["execucao_id"]) or {}
    contexto = espera["contexto"]
    run = _Execucao(
        workflow, execucao, contexto, False, passos_feitos=len(execucao.get("passos") or [])
    )
    db.marcar_execucao(execucao["id"], "executando")
    from . import saas

    marca = saas.empresa_da_execucao.set(workflow.get("empresa_id"))
    try:
        return _concluir(
            run, time.perf_counter(), espera.get("proximo_no"), int(execucao.get("duracao_ms") or 0)
        )
    finally:
        saas.empresa_da_execucao.reset(marca)
