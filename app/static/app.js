const estado = {
  conectores: [],
  conjuntos: [],
  conjuntoAtivo: "Todos",
  workflows: [],
  estatisticas: null,
  credenciais: [],
  modelos: [],
  execucoes: [],
  execucoesAgendadas: [],
  agendamentos: [],
  congelamentos: [],
  visaoAgenda: "lista",
  calendarioAgenda: { ano: new Date().getFullYear(), mes: new Date().getMonth() + 1 },
  workflowAtual: null,
  noSelecionado: null,
  execucaoAtual: null,
  editor: null,
  alterado: false,
  carregando: false,
  tema: localStorage.getItem("capivara-cloud-tema") || "claro",
  eu: null,
  permissoes: [],
  usuarios: [],
  papeis: [],
  empresas: [],
  auditoria: [],
  papelEditando: null,
  modelosProntos: [],
  filtroCanalModelo: "",
  filtroAreaModelo: "",
  buscaModelo: "",
  modeloAtual: null,
  gatilhos: [],
  cacheBanco: {},
};

const GATILHOS_DE_DADOS = ["gatilho_banco", "gatilho_planilha", "gatilho_email"];

let VIEW_ATUAL = "dashboard";
let toastTimer = null;

const PERMISSAO_POR_VIEW = {
  dashboard: "painel.ver",
  fluxos: "workflows.ver",
  modelos: "workflows.ver",
  bases: "bases.ver",
  execucoes: "execucoes.ver",
  agendamentos: "agendamentos.ver",
  conexoes: null,
  credenciais: "credenciais.ver",
  api: null,
  acessos: "usuarios.gerir",
  jornadas: "jornadas.gerir",
  marketing: "metricas.ver",
  plano: "painel.ver",
};

const TITULOS = {
  dashboard: ["Visão geral", "Descreva o que precisa, use um modelo e acompanhe as execuções."],
  fluxos: ["Fluxos", "Monte o fluxo no canvas e configure cada bloco."],
  modelos: ["Modelos", "Fluxos prontos para vendas, financeiro, atendimento, saúde, educação, imóveis, logística, RH e eventos."],
  bases: ["Minhas bases", "Crie suas tabelas e use como fonte de dados nos fluxos."],
  execucoes: ["Execuções", "Histórico completo com trace por passo."],
  agendamentos: ["Agendamentos", "Disparos automáticos por intervalo, horário ou cron."],
  conexoes: ["Conexões", "Conectores prontos e documentação pública."],
  credenciais: ["Credenciais", "Segredos cifrados em repouso com Fernet."],
  api: ["API / Swagger", "Integre por HTTP, webhook ou OpenAPI."],
  acessos: ["Acessos", "Usuários, papéis e permissões."],
  jornadas: ["Jornadas", "Contatos esperando o próximo passo: lembretes, sequências e reativação."],
  marketing: ["Gestor", "Métricas, marca do e-mail, descadastros (LGPD), WhatsApp e IA."],
  plano: ["Plano", "Seu plano, uso do mês e cobranças."],
};

document.addEventListener("DOMContentLoaded", iniciar);

async function iniciar() {
  aplicarTema();
  configurarTema();
  configurarNavegacao();
  configurarEventos();
  configurarExtras();
  inicializarDrawflow();

  await carregarEu();
  if (estado.eu?.auth && !estado.eu?.autenticado) {
    document.getElementById("dialog-login").showModal();
    return;
  }

  await carregarTudo();
  carregarRecursosExtras();
  const hash = window.location.hash.replace("#", "");
  trocarView(TITULOS[hash] ? hash : "dashboard", false);

  verificarConexao();
  window.setInterval(verificarConexao, 15000);
  window.setInterval(() => {
    if (VIEW_ATUAL === "dashboard") carregarEstatisticas();
  }, 12000);

  window.addEventListener("resize", () => {
    if (VIEW_ATUAL === "fluxos") estado.editor?.zoom_refresh();
  });
}

function configurarNavegacao() {
  document.querySelectorAll(".nav-link").forEach((botao) => {
    botao.addEventListener("click", () => trocarView(botao.dataset.view));
  });
  window.addEventListener("hashchange", () => {
    const view = window.location.hash.replace("#", "");
    if (TITULOS[view] && view !== VIEW_ATUAL) trocarView(view, false);
  });
}

function configurarTema() {
  document.getElementById("btn-tema").addEventListener("click", () => {
    estado.tema = estado.tema === "escuro" ? "claro" : "escuro";
    localStorage.setItem("capivara-cloud-tema", estado.tema);
    aplicarTema();
  });
}

function aplicarTema() {
  document.documentElement.dataset.tema = estado.tema;
  const escuro = estado.tema === "escuro";
  document.getElementById("tema-icone").textContent = escuro ? "☾" : "☀";
  document.getElementById("tema-texto").textContent = escuro ? "Modo claro" : "Modo escuro";
}

function trocarView(view, atualizarHash = true) {
  if (!TITULOS[view]) return;
  const necessaria = PERMISSAO_POR_VIEW[view];
  if (necessaria && !pode(necessaria)) {
    toast("Você não tem permissão para abrir esta área.", "erro");
    return;
  }
  VIEW_ATUAL = view;
  document.querySelectorAll(".view").forEach((secao) => {
    secao.classList.toggle("oculto", secao.id !== `view-${view}`);
  });
  document.querySelectorAll(".nav-link").forEach((botao) => {
    botao.classList.toggle("ativo", botao.dataset.view === view);
  });

  const [titulo, subtitulo] = TITULOS[view];
  document.getElementById("topo-titulo").textContent = titulo;
  document.getElementById("topo-subtitulo").textContent = subtitulo;

  if (atualizarHash) {
    window.history.replaceState(null, "", `#${view}`);
  }

  if (view === "dashboard") renderizarDashboard();
  if (view === "fluxos") {
    renderizarFluxos();
    window.setTimeout(() => estado.editor?.zoom_refresh(), 30);
  }
  if (view === "execucoes") carregarExecucoes();
  if (view === "modelos") carregarModelos();
  if (view === "bases") Bases.abrirView();
  if (view === "agendamentos") carregarAgendamentos();
  if (view === "conexoes") renderizarConectores();
  if (view === "credenciais") renderizarCredenciais();
  if (view === "api") renderizarEndpoints();
  if (view === "acessos") carregarAcessos();
  if (view === "jornadas") carregarJornadas();
  if (view === "marketing") carregarMarketing();
  if (view === "plano") carregarPlano();
}

async function carregarTudo() {
  try {
    const [config, conectores, modelos, workflows, estatisticas, credenciais, agendamentos] =
      await Promise.all([
        api("/api/config"),
        api("/api/conectores"),
        api("/api/credenciais/modelos"),
        pode("workflows.ver") ? api("/api/workflows") : [],
        pode("painel.ver") ? api("/api/estatisticas") : null,
        pode("credenciais.ver") ? api("/api/credenciais") : [],
        pode("agendamentos.ver") ? api("/api/agendamentos") : [],
      ]);

    estado.conectores = conectores.conectores || [];
    estado.conjuntos = conectores.conjuntos || [];
    estado.workflows = workflows || [];
    estado.estatisticas = estatisticas;
    estado.credenciais = credenciais || [];
    estado.modelos = modelos || [];
    estado.agendamentos = agendamentos || [];

    document.title = `${config.nome} · Automação de APIs`;

    renderizarPaleta();
    renderizarDashboard();
    renderizarConectores();
    preencherTiposCredencial();
    renderizarListaCredenciais();
    renderizarAgendamentos();
    renderizarEndpoints();
    atualizarStatusWorkflow();
    aplicarPermissoesUI();
    if (pode("usuarios.gerir") || pode("auditoria.ver")) await carregarAcessos();
  } catch (erro) {
    console.error(erro);
    toast(`Não foi possível carregar a API: ${erro.message}`, "erro");
  }
}

async function api(caminho, opcoes = {}) {
  const resposta = await fetch(caminho, {
    ...opcoes,
    headers: {
      "Content-Type": "application/json",
      ...(opcoes.headers || {}),
    },
  });

  if (!resposta.ok) {
    if (resposta.status === 401 && !caminho.startsWith("/api/auth/")) {
      const dialog = document.getElementById("dialog-login");
      if (dialog && !dialog.open) dialog.showModal();
    }
    let detalhe = `Erro ${resposta.status}`;
    try {
      const corpo = await resposta.json();
      detalhe = corpo.detail || corpo.erro || detalhe;
      if (Array.isArray(detalhe)) {
        detalhe = detalhe.map((item) => item.msg || item).join(", ");
      }
    } catch {
      /* resposta sem JSON */
    }
    throw new Error(detalhe);
  }

  if (resposta.status === 204) return null;
  return resposta.json();
}

async function verificarConexao() {
  const caixa = document.getElementById("conexao");
  const texto = document.getElementById("conexao-texto");
  const controlador = new AbortController();
  const timer = window.setTimeout(() => controlador.abort(), 3500);
  try {
    const resposta = await fetch("/api/health", { signal: controlador.signal });
    window.clearTimeout(timer);
    if (!resposta.ok) throw new Error("offline");
    caixa.classList.add("online");
    caixa.classList.remove("offline");
    texto.textContent = "API online";
  } catch {
    window.clearTimeout(timer);
    caixa.classList.add("offline");
    caixa.classList.remove("online");
    texto.textContent = "API offline";
  }
}

function toast(mensagem, tipo = "ok") {
  const elemento = document.getElementById("toast");
  elemento.textContent = mensagem;
  elemento.className = `toast${tipo === "erro" ? " erro" : ""}`;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => elemento.classList.add("oculto"), 4200);
}

function escapar(valor) {
  return String(valor ?? "").replace(/[&<>"']/g, (caractere) => {
    const mapa = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
    return mapa[caractere];
  });
}

function truncar(texto, limite = 42) {
  const valor = String(texto ?? "");
  return valor.length > limite ? `${valor.slice(0, limite - 1)}…` : valor;
}

function formatarData(iso) {
  if (!iso) return "—";
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return String(iso).replace("T", " ").slice(0, 19);
  return data.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatarDuracao(ms) {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

function classeStatus(status) {
  if (status === "concluido") return "concluido";
  if (status === "erro") return "erro";
  if (status === "aguardando") return "aguardando";
  if (status === "cancelado") return "cancelado";
  return "executando";
}

function rotuloStatus(status) {
  if (status === "concluido") return "concluído";
  if (status === "erro") return "erro";
  if (status === "aguardando") return "aguardando (jornada)";
  if (status === "cancelado") return "cancelado";
  return "executando";
}

function classeCategoria(categoria) {
  if (categoria === "Gatilhos") return "gatilho";
  if (categoria === "Lógica") return "logica";
  return "acao";
}

function resumoNo(conector, config) {
  if (config.url) return `${config.metodo || "GET"} ${truncar(config.url, 38)}`;
  if (config.para) return `para ${truncar(config.para, 34)}`;
  if (config.team_id) return `canal ${truncar(config.channel_id || config.team_id, 30)}`;
  if (config.assunto) return truncar(config.assunto, 40);
  if (config.mensagem) return truncar(config.mensagem, 40);
  if (config.texto) return truncar(config.texto, 40);
  if (config.caminho) return truncar(config.caminho, 40);
  if (config.tabela) return `tabela ${truncar(config.tabela, 30)}`;
  if (config.acao) return `${config.acao}${config.nome ? ` · ${truncar(config.nome, 24)}` : ""}`;
  if (config.nome) return truncar(config.nome, 40);
  return truncar(conector.descricao, 42);
}

function logoNo(conector) {
  if (conector.logo && conector.logo_colorido) {
    return `<img class="logo-img" src="${escapar(conector.logo)}" alt="" loading="lazy">`;
  }
  if (conector.logo) {
    return `<span class="logo-icone" style="--logo:url(${escapar(conector.logo)})"></span>`;
  }
  return `<span class="logo-emoji">${escapar(conector.icone || "◇")}</span>`;
}

function htmlNo(conector, config) {
  return `
    <div class="wf-node wf-${classeCategoria(conector.categoria)}">
      <div class="wf-node-icone">${logoNo(conector)}</div>
      <div class="wf-node-texto">
        <strong>${escapar(conector.nome)}</strong>
        <small>${escapar(resumoNo(conector, config || {}))}</small>
      </div>
      <span class="wf-node-categoria">${escapar(conector.conjunto || conector.categoria)}</span>
    </div>
  `;
}

function configPadrao(conector) {
  const config = {};
  for (const campo of conector.campos || []) {
    config[campo.nome] = campo.padrao ?? "";
  }
  return config;
}

function inicializarDrawflow() {
  estado.editor = new Drawflow(document.getElementById("drawflow"));
  estado.editor.reroute = true;
  estado.editor.start();

  estado.editor.on("nodeSelected", (id) => selecionarNo(id));
  estado.editor.on("nodeUnselected", () => limparInspetor());
  estado.editor.on("nodeCreated", () => marcarAlterado());
  estado.editor.on("nodeMoved", () => marcarAlterado());
  estado.editor.on("nodeRemoved", () => {
    limparInspetor();
    marcarAlterado();
  });
  estado.editor.on("connectionCreated", () => marcarAlterado());
  estado.editor.on("connectionRemoved", () => marcarAlterado());
  estado.editor.on("zoom", (zoom) => {
    document.getElementById("zoom-label").textContent = `${Math.round(zoom * 100)}%`;
  });
}

function marcarAlterado() {
  if (estado.carregando) return;
  estado.alterado = true;
  atualizarStatusWorkflow();
}

function atualizarStatusWorkflow() {
  const chip = document.getElementById("workflow-status");
  const temFluxo = Boolean(estado.workflowAtual);
  if (!temFluxo) {
    chip.textContent = "sem fluxo";
    chip.className = "chip";
  } else if (estado.alterado) {
    chip.textContent = "alterações não salvas";
    chip.className = "chip alterado";
  } else {
    chip.textContent = "salvo";
    chip.className = "chip";
  }
  const botaoAtivo = document.getElementById("btn-ativo");
  const comGatilhoDeDados = temFluxo && fluxoTemGatilhoDeDados();
  botaoAtivo.classList.toggle("oculto", !comGatilhoDeDados);
  if (comGatilhoDeDados) {
    const ativo = Boolean(estado.workflowAtual.ativo);
    botaoAtivo.textContent = ativo ? "● Ativo" : "○ Pausado";
    botaoAtivo.classList.toggle("pausado", !ativo);
    botaoAtivo.title = ativo
      ? "O gatilho de dados está vigiando. Clique para pausar."
      : "Pausado: o gatilho de dados não vigia. Clique para ativar.";
    botaoAtivo.disabled = !pode("workflows.gerir");
  }
  document.getElementById("btn-salvar").disabled = !temFluxo || !pode("workflows.gerir");
  document.getElementById("btn-executar").disabled = !temFluxo || !pode("workflows.executar");
  document.getElementById("btn-simular").disabled = !temFluxo || !pode("workflows.executar");
  document.getElementById("btn-versoes").disabled = !temFluxo;
  document.getElementById("btn-excluir").disabled = !temFluxo || !pode("workflows.gerir");
}

function renderizarConjuntos() {
  const alvo = document.getElementById("paleta-conjuntos");
  const conjuntos = ["Todos", ...(estado.conjuntos || []).filter((item) => item !== "Todos")];
  alvo.innerHTML = conjuntos
    .map(
      (conjunto) => `
        <button type="button" class="chip-conjunto ${conjunto === estado.conjuntoAtivo ? "ativo" : ""}" data-conjunto="${escapar(conjunto)}">
          ${escapar(conjunto)}
        </button>
      `,
    )
    .join("");
  alvo.querySelectorAll("[data-conjunto]").forEach((botao) => {
    botao.addEventListener("click", () => {
      estado.conjuntoAtivo = botao.dataset.conjunto;
      renderizarPaleta();
    });
  });
}

function renderizarPaleta() {
  const lista = document.getElementById("paleta-lista");
  const busca = document.getElementById("busca-paleta").value.trim().toLowerCase();
  renderizarConjuntos();
  const filtrados = estado.conectores.filter((conector) => {
    if (estado.conjuntoAtivo !== "Todos" && conector.conjunto !== estado.conjuntoAtivo) {
      return false;
    }
    const texto = `${conector.nome} ${conector.descricao} ${conector.categoria} ${conector.conjunto}`.toLowerCase();
    return !busca || texto.includes(busca);
  });

  if (!filtrados.length) {
    lista.innerHTML = '<p class="vazio">Nenhum conector encontrado.</p>';
    return;
  }

  const grupos = {};
  for (const conector of filtrados) {
    const grupo = conector.conjunto || conector.categoria;
    if (!grupos[grupo]) grupos[grupo] = [];
    grupos[grupo].push(conector);
  }

  lista.innerHTML = Object.entries(grupos)
    .map(
      ([grupo, conectores]) => `
        <p class="paleta-grupo">${escapar(grupo)}</p>
        ${conectores
          .map(
            (conector) => `
              <div class="paleta-item" draggable="true" data-tipo="${escapar(conector.tipo)}" title="${escapar(conector.descricao)}">
                <span class="paleta-icone">${logoNo(conector)}</span>
                <div>
                  <strong>${escapar(conector.nome)}</strong>
                  <small>${escapar(truncar(conector.descricao, 38))}</small>
                </div>
              </div>
            `,
          )
          .join("")}
      `,
    )
    .join("");
}

function renderizarDashboard() {
  const estatisticas = estado.estatisticas || {};
  const resumo = document.getElementById("resumo");
  const cartoes = [
    ["Fluxos", estatisticas.workflows ?? 0, "prontos para rodar", ""],
    ["Execuções", estatisticas.execucoes ?? 0, "desde o início", "azul"],
    ["Taxa de sucesso", `${estatisticas.taxa_sucesso ?? 0}%`, "das execuções", "amarelo"],
    ["Credenciais", estatisticas.credenciais ?? 0, "cifradas no cofre", "marrom"],
  ];
  resumo.innerHTML = cartoes
    .map(
      ([rotulo, valor, ajuda, classe]) => `
        <div class="resumo-card ${classe}">
          <p class="resumo-rotulo">${escapar(rotulo)}</p>
          <p class="resumo-valor">${escapar(valor)}</p>
          <p class="resumo-ajuda">${escapar(ajuda)}</p>
        </div>
      `,
    )
    .join("");

  const ultimas = estatisticas.ultimas || [];
  const caixaExecucoes = document.getElementById("dashboard-execucoes");
  if (!ultimas.length) {
    caixaExecucoes.innerHTML = '<p class="vazio">Nenhuma execução ainda. Clique em Rodar em um fluxo.</p>';
  } else {
    caixaExecucoes.innerHTML = `<div class="lista-execucoes">${ultimas.map(linhaExecucao).join("")}</div>`;
  }

  const caixaConectores = document.getElementById("dashboard-conectores");
  caixaConectores.innerHTML = estado.conectores
    .slice(0, 6)
    .map(
      (conector) => `
        <div class="conector-mini">
          <span class="conector-mini-icone">${logoNo(conector)}</span>
          <div>
            <strong>${escapar(conector.nome)}</strong>
            <small>${escapar(conector.conjunto || conector.categoria)}</small>
          </div>
        </div>
      `,
    )
    .join("");
}

function linhaExecucao(execucao) {
  const status = execucao.status || "executando";
  return `
    <div class="execucao-linha">
      <div>
        <strong>${escapar(execucao.workflow_nome)}</strong>
        <small>${escapar(formatarData(execucao.inicio))} · ${escapar(execucao.gatilho)}</small>
      </div>
      <div style="align-items:center;display:flex;gap:8px">
        <span class="status status-${classeStatus(status)}">${escapar(rotuloStatus(status))}</span>
        <span class="mono" style="color:var(--texto-3);font-family:var(--fonte-mono);font-size:10px">${escapar(formatarDuracao(execucao.duracao_ms))}</span>
      </div>
    </div>
  `;
}

function renderizarConectores() {
  const total = estado.conectores.length;
  document.getElementById("contador-conectores").textContent = `${total} conectores`;
  const catalogo = document.getElementById("catalogo-conectores");
  if (!total) {
    catalogo.innerHTML = '<p class="vazio">Catálogo indisponível.</p>';
    return;
  }
  // A Lagoa (orquestrador da Capivara) abre a lista; o resto segue a ordem do catálogo.
  const ordenados = [...estado.conectores].sort((a, b) => (b.tipo === "lagoa") - (a.tipo === "lagoa"));
  catalogo.innerHTML = ordenados
    .map((conector) => {
      const credencial = conector.credencial_tipo
        ? `<span class="tag cred">${escapar(conector.credencial_tipo)}</span>`
        : "";
      const docs = conector.docs
        ? `<a class="link" href="${escapar(conector.docs)}" target="_blank" rel="noopener" style="margin-left:auto">Docs ↗</a>`
        : "";
      return `
        <article class="conector-card">
          <div class="conector-card-topo">
            <span class="conector-card-icone">${logoNo(conector)}</span>
            <div>
              <h3>${escapar(conector.nome)}</h3>
              <span class="tag">${escapar(conector.conjunto || conector.categoria)}</span>
            </div>
          </div>
          <p>${escapar(conector.descricao)}</p>
          <div class="conector-card-rodape">
            ${credencial}
            <span class="tag">${conector.entradas ?? 0} in · ${conector.saidas ?? 0} out</span>
            ${docs}
          </div>
        </article>
      `;
    })
    .join("");
}

function renderizarEndpoints() {
  const endpoints = [
    ["GET", "/api/health", "Saúde"],
    ["GET", "/api/conectores", "Catálogo"],
    ["GET", "/api/workflows", "Listar fluxos"],
    ["POST", "/api/workflows", "Criar fluxo"],
    ["PUT", "/api/workflows/{id}", "Atualizar fluxo"],
    ["POST", "/api/workflows/{id}/executar", "Executar"],
    ["POST", "/api/webhooks/{id}", "Webhook"],
    ["GET", "/api/execucoes", "Histórico"],
    ["GET", "/api/credenciais", "Credenciais"],
  ];
  document.getElementById("lista-endpoints").innerHTML = endpoints
    .map(
      ([metodo, caminho, descricao]) => `
        <div class="endpoint">
          <span class="metodo ${metodo.toLowerCase()}">${metodo}</span>
          <code>${escapar(caminho)}</code>
          <span>${escapar(descricao)}</span>
        </div>
      `,
    )
    .join("");

  const id = estado.workflowAtual?.id || "SEU_ID";
  document.getElementById("codigo-webhook").textContent = `curl -X POST ${window.location.origin}/api/webhooks/${id} \\
  -H "Content-Type: application/json" \\
  -d '{"nome":"Arthur","email":"arthur@exemplo.com"}'`;
}

function renderizarFluxos() {
  preencherSeletorWorkflows();
  if (!estado.workflows.length) {
    estado.workflowAtual = null;
    estado.editor.clear();
    limparInspetor();
    atualizarStatusWorkflow();
    return;
  }
  const existe = estado.workflows.some((workflow) => workflow.id === estado.workflowAtual?.id);
  if (!estado.workflowAtual || !existe) {
    carregarWorkflow(estado.workflows[0].id);
    return;
  }
  document.getElementById("seletor-workflow").value = estado.workflowAtual.id;
  atualizarStatusWorkflow();
}

function preencherSeletorWorkflows() {
  const seletor = document.getElementById("seletor-workflow");
  if (!estado.workflows.length) {
    seletor.innerHTML = '<option value="">Nenhum fluxo</option>';
    seletor.disabled = true;
    return;
  }
  seletor.disabled = false;
  seletor.innerHTML = estado.workflows
    .map((workflow) => `<option value="${escapar(workflow.id)}">${escapar(workflow.nome)}</option>`)
    .join("");
  if (estado.workflowAtual) seletor.value = estado.workflowAtual.id;
}

async function carregarWorkflow(id) {
  if (!id) return;
  try {
    const workflow = await api(`/api/workflows/${id}`);
    estado.carregando = true;
    estado.workflowAtual = workflow;
    estado.alterado = false;
    estado.noSelecionado = null;
    estado.editor.clear();
    if (workflow.grafo && Object.keys(workflow.grafo).length) {
      estado.editor.import(workflow.grafo);
    }
    estado.editor.zoom_reset();
    atualizarHtmlDosNos();
    estado.carregando = false;
    limparInspetor();
    preencherSeletorWorkflows();
    atualizarStatusWorkflow();
    renderizarEndpoints();
  } catch (erro) {
    estado.carregando = false;
    toast(erro.message, "erro");
  }
}

async function novoWorkflow() {
  const nome = window.prompt("Nome do novo fluxo:", "Novo fluxo");
  if (!nome || !nome.trim()) return;
  try {
    const workflow = await api("/api/workflows", {
      method: "POST",
      body: JSON.stringify({ nome: nome.trim(), descricao: "", grafo: {} }),
    });
    estado.workflows.unshift(workflow);
    await carregarWorkflow(workflow.id);
    trocarView("fluxos");
    await carregarEstatisticas();
    toast("Fluxo criado.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function salvarWorkflow(silencioso = false) {
  if (!estado.workflowAtual) {
    if (!silencioso) toast("Nenhum fluxo aberto.", "erro");
    return null;
  }
  try {
    const grafo = estado.editor.export();
    const atualizado = await api(`/api/workflows/${estado.workflowAtual.id}`, {
      method: "PUT",
      body: JSON.stringify({ grafo }),
    });
    estado.workflowAtual = atualizado;
    const indice = estado.workflows.findIndex((item) => item.id === atualizado.id);
    if (indice >= 0) estado.workflows[indice] = atualizado;
    estado.alterado = false;
    atualizarStatusWorkflow();
    if (!silencioso) toast("Fluxo salvo.");
    return atualizado;
  } catch (erro) {
    toast(erro.message, "erro");
    return null;
  }
}

async function executarWorkflow() {
  if (!estado.workflowAtual) return;
  const salvo = await salvarWorkflow(true);
  if (!salvo) return;
  try {
    const execucao = await api(`/api/workflows/${salvo.id}/executar`, {
      method: "POST",
      body: JSON.stringify({ entrada: {} }),
    });
    mostrarRun(execucao);
    await carregarEstatisticas();
    if (VIEW_ATUAL === "execucoes") await carregarExecucoes();
    if (execucao.status === "erro") toast(`Execução com erro: ${execucao.erro}`, "erro");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function excluirWorkflow() {
  if (!estado.workflowAtual) return;
  const confirmado = window.confirm(`Excluir o fluxo "${estado.workflowAtual.nome}"?`);
  if (!confirmado) return;
  try {
    await api(`/api/workflows/${estado.workflowAtual.id}`, { method: "DELETE" });
    estado.workflows = estado.workflows.filter((item) => item.id !== estado.workflowAtual.id);
    estado.workflowAtual = null;
    estado.editor.clear();
    limparInspetor();
    if (estado.workflows.length) await carregarWorkflow(estado.workflows[0].id);
    else renderizarFluxos();
    await carregarEstatisticas();
    toast("Fluxo removido.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

function adicionarNo(tipo, x, y) {
  if (!estado.workflowAtual) {
    toast("Crie ou abra um fluxo primeiro.", "erro");
    return;
  }
  const conector = estado.conectores.find((item) => item.tipo === tipo);
  if (!conector) return;
  const config = configPadrao(conector);
  const id = estado.editor.addNode(
    tipo,
    conector.entradas ?? 1,
    conector.saidas ?? 1,
    x,
    y,
    `wf-${classeCategoria(conector.categoria)}`,
    { tipo, nome: conector.nome, config },
    htmlNo(conector, config),
    false,
  );
  marcarAlterado();
  window.setTimeout(() => document.getElementById(`node-${id}`)?.click(), 20);
}

function selecionarNo(id) {
  const no = estado.editor.getNodeFromId(id);
  if (!no) return;
  const conector = estado.conectores.find((item) => item.tipo === no.data.tipo);
  if (!conector) return;
  estado.noSelecionado = String(id);
  renderizarInspetor(no, conector);
}

function limparInspetor() {
  estado.noSelecionado = null;
  document.getElementById("inspetor-vazio").classList.remove("oculto");
  document.getElementById("inspetor-conteudo").classList.add("oculto");
  document.getElementById("inspetor-conteudo").innerHTML = "";
}

function campoVisivel(campo, config) {
  const regras = campo.mostrar_se || {};
  return Object.entries(regras).every(([nome, valores]) => {
    const esperados = (Array.isArray(valores) ? valores : [valores]).map(String);
    return esperados.includes(String(config[nome] ?? ""));
  });
}

function campoControlaOutros(conector, nome) {
  if (conector.tipo === "gatilho_loja" && nome === "plataforma") return true;
  return (conector.campos || []).some(
    (campo) => campo.mostrar_se && Object.prototype.hasOwnProperty.call(campo.mostrar_se, nome),
  );
}

function renderizarInspetor(no, conector) {
  const config = no.data.config || {};
  const campos = (conector.campos || [])
    .filter((campo) => campoVisivel(campo, config))
    .map((campo) => {
      if (campo.tipo === "credencial") return renderizarCredencialNoCampo(campo, conector, config);
      return renderizarCampo(campo, config);
    })
    .join("");

  const docs = conector.docs
    ? `<p class="ajuda">Documentação: <a href="${escapar(conector.docs)}" target="_blank" rel="noopener">abrir ↗</a></p>`
    : "";

  document.getElementById("inspetor-vazio").classList.add("oculto");
  const conteudo = document.getElementById("inspetor-conteudo");
  conteudo.classList.remove("oculto");
  conteudo.innerHTML = `
    <div class="inspetor-cabecalho">
      <span class="chip">${escapar(conector.categoria)}</span>
      <h3>${escapar(conector.nome)}</h3>
      <p>${escapar(conector.descricao)}</p>
      ${docs}
    </div>
    ${campos || '<p class="ajuda">Este nó não tem configuração.</p>'}
    ${conector.tipo === "email" && (config.acao || "enviar") === "enviar" ? '<button class="botao-secundario" id="btn-previa-email" type="button">👁 Pré-visualizar e-mail</button>' : ""}
    ${conector.tipo === "gatilho_loja" ? '<div class="caixa-webhook-loja" id="webhook-loja"><p class="ajuda">Salve o fluxo para ver o endereço do webhook.</p></div>' : ""}
    <div class="inspetor-acoes">
      <button class="botao-perigo" id="btn-remover-no" type="button">Remover nó</button>
    </div>
  `;

  conteudo.querySelectorAll("[data-campo]").forEach((elemento) => {
    const evento = elemento.type === "checkbox" || elemento.tagName === "SELECT" ? "change" : "input";
    elemento.addEventListener(evento, () => {
      let valor = elemento.type === "checkbox" ? elemento.checked : elemento.value;
      if (elemento.dataset.tipoCampo === "number" && valor !== "") valor = Number(valor);
      const campo = elemento.dataset.campo;
      atualizarConfigNo(no.id, campo, valor);
      if (campoControlaOutros(conector, campo)) {
        const atualizado = estado.editor.getNodeFromId(no.id);
        if (atualizado) renderizarInspetor(atualizado, conector);
      } else if (["credencial", "tabela", "tabela_detalhes"].includes(campo)) {
        preencherSugestoesBanco(no.id, conector);
      }
    });
  });
  preencherSugestoesBanco(no.id, conector);

  document.getElementById("btn-previa-email")?.addEventListener("click", () => abrirPreviaEmail(no.id));
  if (conector.tipo === "gatilho_loja") mostrarWebhookLoja(config.plataforma || "nuvemshop");
  document.getElementById("btn-remover-no").addEventListener("click", () => {
    if (!window.confirm("Remover este nó do fluxo?")) return;
    estado.editor.removeNodeId(no.id);
    limparInspetor();
    marcarAlterado();
  });
}

function renderizarCampo(campo, config) {
  const valor = config[campo.nome] ?? campo.padrao ?? "";
  const id = `campo-${escapar(campo.nome)}`;
  const obrigatorio = campo.obrigatorio ? " *" : "";
  const ajuda = campo.ajuda ? `<span class="ajuda">${escapar(campo.ajuda)}</span>` : "";
  const base = `id="${id}" data-campo="${escapar(campo.nome)}" data-tipo-campo="${escapar(campo.tipo)}"`;

  if (campo.tipo === "select") {
    const opcoes = (campo.opcoes || [])
      .map(
        (opcao) =>
          `<option value="${escapar(opcao)}" ${String(valor) === String(opcao) ? "selected" : ""}>${escapar(opcao)}</option>`,
      )
      .join("");
    return `<div class="campo"><label for="${id}">${escapar(campo.rotulo)}${obrigatorio}</label><select ${base}>${opcoes}</select>${ajuda}</div>`;
  }

  if (campo.tipo === "textarea" || campo.tipo === "json") {
    return `<div class="campo"><label for="${id}">${escapar(campo.rotulo)}${obrigatorio}</label><textarea ${base} rows="4" placeholder="${escapar(campo.placeholder)}" spellcheck="false">${escapar(valorTexto(valor))}</textarea>${ajuda}</div>`;
  }

  if (campo.tipo === "tabela" || campo.tipo === "coluna") {
    const lista = `lista-${escapar(campo.nome)}`;
    return `<div class="campo"><label for="${id}">${escapar(campo.rotulo)}${obrigatorio}</label><input type="text" ${base} list="${lista}" autocomplete="off" value="${escapar(valorTexto(valor))}" placeholder="${escapar(campo.placeholder)}"><datalist id="${lista}"></datalist>${ajuda}</div>`;
  }

  if (campo.tipo === "workflow") {
    const atual = estado.workflowAtual?.id;
    const opcoes = estado.workflows
      .filter((fluxo) => fluxo.id !== atual)
      .map((fluxo) => `<option value="${escapar(fluxo.id)}" ${String(valor) === fluxo.id ? "selected" : ""}>${escapar(fluxo.nome)}</option>`)
      .join("");
    return `<div class="campo"><label for="${id}">${escapar(campo.rotulo)}${obrigatorio}</label><select ${base}><option value="">— escolha o fluxo —</option>${opcoes}</select>${ajuda}</div>`;
  }

  if (campo.tipo === "checkbox") {
    return `<div class="campo campo-check"><input type="checkbox" ${base} ${valor ? "checked" : ""}><label for="${id}">${escapar(campo.rotulo)}${obrigatorio}</label>${ajuda}</div>`;
  }

  const tipoHtml = campo.tipo === "senha" || campo.tipo === "password" ? "password" : campo.tipo === "number" ? "number" : campo.tipo === "url" ? "url" : campo.tipo === "email" ? "email" : "text";
  return `<div class="campo"><label for="${id}">${escapar(campo.rotulo)}${obrigatorio}</label><input type="${tipoHtml}" ${base} value="${escapar(valorTexto(valor))}" placeholder="${escapar(campo.placeholder)}">${ajuda}</div>`;
}

function renderizarCredencialNoCampo(campo, conector, config) {
  const tipo = conector.credencial_tipo || config.plataforma || "";
  const atual = config[campo.nome] || "";
  const opcoes = estado.credenciais.filter((credencial) => credencial.tipo === tipo);
  const htmlOpcoes = opcoes
    .map(
      (credencial) =>
        `<option value="${escapar(credencial.nome)}" ${credencial.nome === atual ? "selected" : ""}>${escapar(credencial.nome)}</option>`,
    )
    .join("");
  const vazio = opcoes.length
    ? ""
    : `<span class="ajuda">Nenhuma credencial do tipo <strong>${escapar(tipo)}</strong>. <button class="link" type="button" data-ir="credenciais">Criar agora</button></span>`;
  return `
    <div class="campo">
      <label for="campo-${escapar(campo.nome)}">${escapar(campo.rotulo)}</label>
      <select id="campo-${escapar(campo.nome)}" data-campo="${escapar(campo.nome)}" data-tipo-campo="credencial">
        <option value="">— sem credencial —</option>
        ${htmlOpcoes}
      </select>
      ${vazio || (campo.ajuda ? `<span class="ajuda">${escapar(campo.ajuda)}</span>` : "")}
    </div>
  `;
}

function valorTexto(valor) {
  if (valor === null || valor === undefined) return "";
  if (typeof valor === "object") return JSON.stringify(valor, null, 2);
  return String(valor);
}

function atualizarConfigNo(id, nome, valor) {
  const no = estado.editor.getNodeFromId(id);
  if (!no) return;
  const data = no.data;
  data.config = { ...(data.config || {}), [nome]: valor };
  estado.editor.updateNodeDataFromId(id, data);
  const conector = estado.conectores.find((item) => item.tipo === data.tipo);
  if (!conector) return;
  const html = htmlNo(conector, data.config);
  const modulo = estado.editor.module || "Home";
  const interno = estado.editor.drawflow?.drawflow?.[modulo]?.data?.[id];
  if (interno) interno.html = html;
  const conteudo = document.querySelector(`#node-${id} .drawflow_content_node`);
  if (conteudo) conteudo.innerHTML = html;
  marcarAlterado();
}

function atualizarHtmlDosNos() {
  const modulo = estado.editor.module || "Home";
  const dados = estado.editor.drawflow?.drawflow?.[modulo]?.data || {};
  for (const [id, no] of Object.entries(dados)) {
    const conector = estado.conectores.find((item) => item.tipo === no.data?.tipo);
    if (!conector) continue;
    const html = htmlNo(conector, no.data?.config || {});
    no.html = html;
    const conteudo = document.querySelector(`#node-${id} .drawflow_content_node`);
    if (conteudo) conteudo.innerHTML = html;
  }
}

async function carregarEstatisticas() {
  try {
    estado.estatisticas = await api("/api/estatisticas");
    if (VIEW_ATUAL === "dashboard") renderizarDashboard();
  } catch (erro) {
    console.error(erro);
  }
}

async function carregarExecucoes() {
  try {
    estado.execucoes = await api("/api/execucoes?limite=100");
    renderizarExecucoes();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

function renderizarExecucoes() {
  const corpo = document.getElementById("corpo-execucoes");
  if (!estado.execucoes.length) {
    corpo.innerHTML = '<tr><td colspan="6"><p class="vazio">Nenhuma execução registrada.</p></td></tr>';
    return;
  }
  corpo.innerHTML = estado.execucoes
    .map(
      (execucao) => `
        <tr>
          <td><span class="status status-${classeStatus(execucao.status)}">${escapar(rotuloStatus(execucao.status))}</span></td>
          <td><strong>${escapar(execucao.workflow_nome)}</strong><br><small class="mono">${escapar(execucao.id)}</small></td>
          <td><span class="tag">${escapar(execucao.gatilho)}</span>${execucao.reprocessada_de ? ' <span class="tag">reprocessada</span>' : ""}</td>
          <td class="mono">${escapar(formatarData(execucao.inicio))}</td>
          <td class="mono">${escapar(formatarDuracao(execucao.duracao_ms))}</td>
          <td class="celula-acoes">${execucao.status === "erro" && !execucao.simulacao && pode("workflows.executar") ? `<button class="acao" type="button" data-reprocessar="${escapar(execucao.id)}">↻ Reprocessar</button>` : ""}<button class="acao" type="button" data-execucao="${escapar(execucao.id)}">Detalhes</button></td>
        </tr>
      `,
    )
    .join("");
}

function mostrarRun(execucao) {
  estado.execucaoAtual = execucao;
  const painel = document.getElementById("run-panel");
  painel.classList.remove("oculto");
  document.getElementById("run-resumo").textContent = `${rotuloStatus(execucao.status)} · ${formatarDuracao(execucao.duracao_ms)} · ${execucao.id}`;
  document.getElementById("run-passos").innerHTML = renderizarTrace(execucao);
}

function renderizarTrace(execucao) {
  if (!execucao.passos || !execucao.passos.length) {
    return '<p class="vazio">Nenhum passo registrado nesta execução.</p>';
  }
  return execucao.passos
    .map((passo) => {
      const status = passo.status === "erro" ? "erro" : "concluido";
      const erro = passo.erro ? `<p class="passo-erro">${escapar(passo.erro)}</p>` : "";
      const detalhe = escapar(JSON.stringify({ entrada: passo.entrada, saida: passo.saida }, null, 2));
      return `
        <div class="passo ${status}">
          <div class="passo-corpo">
            <div class="passo-topo">
              <strong>${escapar(passo.node_nome || passo.tipo)}</strong>
              <span>${escapar(passo.tipo)}</span>
              <span>· ${escapar(formatarDuracao(passo.duracao_ms))}</span>
            </div>
            ${erro}
            <details>
              <summary>Entrada e saída</summary>
              <pre>${detalhe}</pre>
            </details>
          </div>
        </div>
      `;
    })
    .join("");
}

async function abrirExecucao(id) {
  try {
    const execucao = await api(`/api/execucoes/${id}`);
    document.getElementById("dialog-execucao-titulo").textContent = execucao.workflow_nome;
    document.getElementById("dialog-execucao-subtitulo").textContent = `${execucao.id} · ${formatarData(execucao.inicio)} · ${rotuloStatus(execucao.status)}`;
    const erro = execucao.erro ? `<p class="passo-erro">${escapar(execucao.erro)}</p>` : "";
    document.getElementById("dialog-execucao-corpo").innerHTML = `${erro}${renderizarTrace(execucao)}`;
    const dialog = document.getElementById("dialog-execucao");
    if (!dialog.open) dialog.showModal();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

function preencherTiposCredencial() {
  const seletor = document.getElementById("cred-tipo");
  if (!estado.modelos.length) {
    seletor.innerHTML = '<option value="http">http</option>';
    return;
  }
  seletor.innerHTML = estado.modelos
    .map((modelo) => `<option value="${escapar(modelo.tipo)}">${escapar(modelo.tipo)} — ${escapar(modelo.conector)}</option>`)
    .join("");
  atualizarModeloCredencial();
}

function atualizarModeloCredencial() {
  const tipo = document.getElementById("cred-tipo").value;
  const modelo = estado.modelos.find((item) => item.tipo === tipo);
  document.getElementById("cred-dados").value = JSON.stringify(modelo?.modelo || {}, null, 2);
  document.getElementById("cred-ajuda").textContent = modelo
    ? `Modelo do conector ${modelo.conector}.${modelo.docs ? ` Docs: ${modelo.docs}` : ""}`
    : "Informe um objeto JSON com os campos da credencial.";
}

function renderizarCredenciais() {
  preencherTiposCredencial();
  renderizarListaCredenciais();
}

function resumoDadosCredencial(dados) {
  const campos = Object.entries(dados || {}).filter(([chave]) => !["access_token", "refresh_token"].includes(chave));
  if (!campos.length) return "—";
  return campos
    .slice(0, 4)
    .map(([chave, valor]) => {
      const texto = typeof valor === "object" ? "{…}" : String(valor ?? "");
      const curto = texto.length > 28 ? `${texto.slice(0, 27)}…` : texto;
      return `<span class="cred-campo"><b>${escapar(chave)}</b> ${escapar(curto)}</span>`;
    })
    .join("") + (campos.length > 4 ? `<span class="cred-campo">+${campos.length - 4}</span>` : "");
}

function renderizarListaCredenciais() {
  const caixa = document.getElementById("lista-credenciais");
  if (!estado.credenciais.length) {
    caixa.innerHTML = '<p class="vazio">Nenhuma credencial cadastrada. Use “+ Nova credencial”.</p>';
    return;
  }
  const conectorDoTipo = Object.fromEntries(estado.modelos.map((m) => [m.tipo, m.conector]));
  const gerir = pode("credenciais.gerir");
  const linhas = [...estado.credenciais].sort((a, b) => a.nome.localeCompare(b.nome, "pt-BR"));
  caixa.innerHTML = `<div class="tabela-envolucro"><table class="tabela tabela-credenciais">
    <thead><tr><th>Nome</th><th>Tipo</th><th>Dados</th><th>ID</th><th></th></tr></thead>
    <tbody>${linhas
      .map(
        (credencial) => `
        <tr>
          <td><strong>${escapar(credencial.nome)}</strong></td>
          <td><span class="tag">${escapar(credencial.tipo)}</span>${conectorDoTipo[credencial.tipo] ? `<small class="cred-conector">${escapar(conectorDoTipo[credencial.tipo])}</small>` : ""}</td>
          <td><div class="cred-dados">${resumoDadosCredencial(credencial.dados)}</div></td>
          <td><code class="cred-id">${escapar(credencial.id)}</code></td>
          <td class="celula-acoes"><div class="acesso-acoes">
            ${TIPOS_OAUTH.includes(credencial.tipo) && gerir ? `<button type="button" class="acao" data-conectar-cred="${escapar(credencial.nome)}" data-tipo="${escapar(credencial.tipo)}">${credencial.dados?.access_token ? "Reconectar" : "Conectar loja"}</button>` : ""}
            ${gerir ? `<button type="button" class="acao perigo" data-remover-cred="${escapar(credencial.id)}">Remover</button>` : ""}
          </div></td>
        </tr>`,
      )
      .join("")}</tbody></table></div>`;
}

function abrirFormularioCredencial(abrir = true) {
  const formulario = document.getElementById("form-credencial");
  formulario.classList.toggle("oculto", !abrir);
  document.getElementById("btn-nova-credencial").classList.toggle("oculto", abrir || !pode("credenciais.gerir"));
  if (abrir) {
    preencherTiposCredencial();
    document.getElementById("cred-nome").focus();
  } else {
    formulario.reset();
  }
}

async function carregarCredenciais() {
  try {
    estado.credenciais = await api("/api/credenciais");
    renderizarListaCredenciais();
    if (estado.noSelecionado) selecionarNo(estado.noSelecionado);
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function removerCredencial(id) {
  const credencial = estado.credenciais.find((item) => item.id === id);
  if (!credencial) return;
  if (!window.confirm(`Remover a credencial "${credencial.nome}"?`)) return;
  try {
    await api(`/api/credenciais/${id}`, { method: "DELETE" });
    await carregarCredenciais();
    toast("Credencial removida.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

const DIAS_SEMANA_AGENDA = ["", "seg", "ter", "qua", "qui", "sex", "sab", "dom"];

function corStatusAgenda(status) {
  if (status === "concluido") return "var(--sucesso)";
  if (status === "erro") return "var(--perigo)";
  return "var(--info)";
}

function preencherWorkflowsAgendamento() {
  const seletor = document.getElementById("agenda-workflow");
  const anterior = seletor.value;
  seletor.innerHTML = estado.workflows.length
    ? estado.workflows
        .map((workflow) => `<option value="${escapar(workflow.id)}">${escapar(workflow.nome)}</option>`)
        .join("")
    : '<option value="">Nenhum fluxo</option>';
  seletor.disabled = !estado.workflows.length;
  if (anterior && estado.workflows.some((workflow) => workflow.id === anterior)) {
    seletor.value = anterior;
  }
}

function atualizarCamposAgendamento() {
  const tipo = document.getElementById("agenda-tipo").value;
  const campos = {
    intervalo: "campo-intervalo",
    diario: "campo-hora",
    cron: "campo-cron",
  };
  Object.entries(campos).forEach(([chave, campo]) => {
    document.getElementById(campo).classList.toggle("oculto", chave !== tipo);
  });
  document.getElementById("campo-dias").classList.toggle("oculto", tipo !== "cron");
  document.getElementById("agenda-intervalo").required = tipo === "intervalo";
  document.getElementById("agenda-hora").required = tipo === "diario";
  document.getElementById("agenda-cron").required = tipo === "cron";
}

function aplicarDiasAgenda() {
  const selecionados = Array.from(document.querySelectorAll("#agenda-dias input:checked"))
    .map((input) => Number(input.value))
    .sort((a, b) => a - b);
  let dia = "*";
  if (selecionados.length === 7) {
    dia = "*";
  } else if (selecionados.length === 5 && selecionados.every((valor) => valor >= 1 && valor <= 5)) {
    dia = "seg-sex";
  } else if (selecionados.length) {
    dia = selecionados.map((valor) => DIAS_SEMANA_AGENDA[valor]).join(",");
  }
  const campo = document.getElementById("agenda-cron");
  const partes = campo.value.trim().split(/\s+/);
  while (partes.length < 5) partes.push("*");
  partes[4] = dia;
  campo.value = partes.slice(0, 5).join(" ");
}

function expressaoAgendamento() {
  const tipo = document.getElementById("agenda-tipo").value;
  if (tipo === "intervalo") return `${Number(document.getElementById("agenda-intervalo").value) || 15}m`;
  if (tipo === "diario") return document.getElementById("agenda-hora").value || "09:00";
  return document.getElementById("agenda-cron").value.trim() || "0 9 * * *";
}

function novoAgendamento() {
  const formulario = document.getElementById("form-agendamento");
  formulario.reset();
  document.getElementById("agenda-intervalo").value = "15";
  document.getElementById("agenda-hora").value = "09:00";
  document.getElementById("agenda-cron").value = "0 9 * * seg-sex";
  document.getElementById("agenda-entrada").value = "{}";
  document.getElementById("agenda-ativo").checked = true;
  atualizarCamposAgendamento();
  preencherWorkflowsAgendamento();
  formulario.classList.remove("oculto");
  document.getElementById("agenda-nome").focus();
}

function aplicarVisaoAgenda() {
  const calendario = estado.visaoAgenda === "calendario";
  document.getElementById("tabela-agendamentos").classList.toggle("oculto", calendario);
  document.getElementById("calendario-agendamentos").classList.toggle("oculto", !calendario);
  document.getElementById("btn-agenda-lista").classList.toggle("ativo", !calendario);
  document.getElementById("btn-agenda-calendario").classList.toggle("ativo", calendario);
  if (calendario) renderizarCalendarioAgendamentos();
}

function mudarVisaoAgenda(visao) {
  estado.visaoAgenda = visao;
  aplicarVisaoAgenda();
}

function mudarMesAgenda(deslocamento) {
  const data = new Date(
    estado.calendarioAgenda.ano,
    estado.calendarioAgenda.mes - 1 + deslocamento,
    1,
  );
  estado.calendarioAgenda = { ano: data.getFullYear(), mes: data.getMonth() + 1 };
  renderizarCalendarioAgendamentos();
}

function irParaHojeAgenda() {
  const hoje = new Date();
  estado.calendarioAgenda = { ano: hoje.getFullYear(), mes: hoje.getMonth() + 1 };
  renderizarCalendarioAgendamentos();
}

function chaveDiaAgenda(data) {
  return `${data.getFullYear()}-${String(data.getMonth() + 1).padStart(2, "0")}-${String(data.getDate()).padStart(2, "0")}`;
}

function minutosDoDia(hhmm) {
  const partes = String(hhmm || "00:00").split(":");
  return Number(partes[0] || 0) * 60 + Number(partes[1] || 0);
}

function congelamentosNoDia(chave) {
  if (!chave) return [];
  const [ano, mes, dia] = chave.split("-").map((valor) => Number(valor));
  if (!ano || !mes || !dia) return [];
  const data = new Date(ano, mes - 1, dia);
  const diaSemana = ((data.getDay() + 6) % 7) + 1; // 1=Seg..7=Dom
  return (estado.congelamentos || []).filter((item) => {
    if (!item.ativo) return false;
    if (item.tipo === "data") return String(item.data || "") === chave;
    if (item.tipo === "semanal") return Number(item.dia_semana) === diaSemana;
    return false;
  });
}

function estadoCongelamentoDia(chave) {
  const itens = congelamentosNoDia(chave);
  if (!itens.length) return { congelado: false, parcial: false };
  const inicioDoDia = 0;
  const fimDoDia = 24 * 60;
  let coberto = 0;
  itens.forEach((item) => {
    const inicio = minutosDoDia(item.hora_inicio);
    const fim = minutosDoDia(item.hora_fim);
    if (fim <= inicio) {
      coberto += fimDoDia - inicio;
    } else {
      coberto += Math.max(0, Math.min(fimDoDia, fim) - Math.max(inicioDoDia, inicio));
    }
  });
  const congelado = coberto >= fimDoDia;
  return { congelado, parcial: !congelado };
}

function renderizarCalendarioAgendamentos() {
  const { ano, mes } = estado.calendarioAgenda;
  const titulo = new Intl.DateTimeFormat("pt-BR", { month: "long", year: "numeric" }).format(new Date(ano, mes - 1, 1));
  document.getElementById("cal-agenda-titulo").textContent = titulo.charAt(0).toUpperCase() + titulo.slice(1);
  document.getElementById("cal-agenda-legenda").innerHTML = ["concluido", "erro", "executando"]
    .map(
      (status) =>
        `<span><i style="--cor:${corStatusAgenda(status)}"></i>${escapar(status)}</span>`,
    )
    .join("");

  const porDia = new Map();
  estado.execucoesAgendadas.forEach((execucao) => {
    const chave = String(execucao.inicio || execucao.criado_em || "").slice(0, 10);
    if (!chave) return;
    if (!porDia.has(chave)) porDia.set(chave, []);
    porDia.get(chave).push(execucao);
  });

  const primeiro = new Date(ano, mes - 1, 1);
  const inicio = new Date(primeiro);
  inicio.setDate(1 - ((primeiro.getDay() + 6) % 7));
  const hojeChave = chaveDiaAgenda(new Date());
  let html = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
    .map((dia) => `<div class="cal-dia-semana">${dia}</div>`)
    .join("");

  for (let indice = 0; indice < 42; indice += 1) {
    const data = new Date(inicio);
    data.setDate(inicio.getDate() + indice);
    const chave = chaveDiaAgenda(data);
    const eventos = porDia.get(chave) || [];
    const estadoCong = estadoCongelamentoDia(chave);
    const classes = ["cal-dia"];
    if (data.getMonth() !== mes - 1) classes.push("fora");
    if (chave === hojeChave) classes.push("hoje");
    if (estadoCong.congelado) classes.push("congelado-dia");
    if (estadoCong.parcial) classes.push("congelado-parcial");
    const botoes = eventos
      .slice(0, 3)
      .map((execucao) => {
        const nome = escapar(execucao.workflow_nome || execucao.workflow_id || "Fluxo");
        const status = execucao.status || "concluido";
        const id = escapar(execucao.id);
        return `<button type="button" class="cal-evento" style="--cor:${corStatusAgenda(status)}" data-execucao="${id}" title="#${id} · ${nome}">#${id.slice(0, 6)} ${nome}</button>`;
      })
      .join("");
    const mais = eventos.length > 3 ? `<span class="cal-mais">+${eventos.length - 3}</span>` : "";
    const gelo = estadoCong.parcial ? '<span class="cal-gelo" title="Janela de congelamento neste dia (horário parcial)">🧊</span>' : "";
    html += `<div class="${classes.join(" ")}"><span class="cal-numero">${data.getDate()}</span>${gelo}${botoes}${mais}</div>`;
  }
  document.getElementById("cal-agenda-grade").innerHTML = html;
}

function renderizarTabelaAgendamentos() {
  const corpo = document.getElementById("corpo-agendamentos");
  if (!estado.agendamentos.length) {
    corpo.innerHTML = '<tr><td colspan="7" class="vazio">Nenhum agendamento cadastrado.</td></tr>';
    return;
  }
  corpo.innerHTML = estado.agendamentos
    .map((agendamento) => {
      const ativo = agendamento.ativo;
      const id = escapar(agendamento.id);
      const erro = agendamento.ultimo_erro
        ? `<code class="erro">${escapar(agendamento.ultimo_erro)}</code>`
        : "";
      return `
        <tr>
          <td class="mono">#${id.slice(0, 6)}</td>
          <td><strong>${escapar(agendamento.nome)}</strong><br><small>${escapar(agendamento.workflow_nome || agendamento.workflow_id)}</small></td>
          <td><span class="tag">${escapar(agendamento.tipo)}</span><br><code class="mono">${escapar(agendamento.expressao)}</code></td>
          <td class="mono">${formatarData(agendamento.proxima_execucao)}</td>
          <td>${agendamento.execucoes} exec.<br><small class="mono">Última: ${formatarData(agendamento.ultima_execucao)}</small>${erro}</td>
          <td><span class="tag ${ativo ? "ativo" : "pausado"}">${ativo ? "ativo" : "pausado"}</span></td>
          <td class="celula-acoes">
            <div class="acoes-tabela">
              <button type="button" class="acao" data-agenda-acao="rodar" data-id="${id}">Executar</button>
              <button type="button" class="acao" data-agenda-acao="${ativo ? "pausar" : "ativar"}" data-id="${id}">${ativo ? "Pausar" : "Ativar"}</button>
              <button type="button" class="acao perigo" data-agenda-acao="remover" data-id="${id}">Remover</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
}

const DIAS_CONGELAMENTO = ["", "Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"];

function atualizarCamposCongelamento() {
  const tipo = document.getElementById("cong-tipo").value;
  document.getElementById("campo-cong-dia").classList.toggle("oculto", tipo !== "semanal");
  document.getElementById("campo-cong-data").classList.toggle("oculto", tipo !== "data");
  document.getElementById("cong-dia-semana").required = tipo === "semanal";
  document.getElementById("cong-data").required = tipo === "data";
}

function novoCongelamento() {
  const formulario = document.getElementById("form-congelamento");
  formulario.reset();
  document.getElementById("cong-tipo").value = "semanal";
  document.getElementById("cong-dia-semana").value = "6";
  document.getElementById("cong-hora-inicio").value = "23:00";
  document.getElementById("cong-hora-fim").value = "06:00";
  document.getElementById("cong-ativo").checked = true;
  atualizarCamposCongelamento();
  formulario.classList.remove("oculto");
  document.getElementById("cong-nome").focus();
}

function descricaoCongelamento(item) {
  const quando =
    item.tipo === "data"
      ? formatarData(`${item.data}T00:00:00`)
      : DIAS_CONGELAMENTO[Number(item.dia_semana)] || "Semanal";
  const virada = item.hora_fim <= item.hora_inicio ? " · vira o dia" : "";
  return `${quando}, ${item.hora_inicio}–${item.hora_fim}${virada}`;
}

function renderizarCongelamentos() {
  const corpo = document.getElementById("corpo-congelamentos");
  if (!estado.congelamentos.length) {
    corpo.innerHTML = '<tr><td colspan="4" class="vazio">Nenhuma janela de congelamento cadastrada.</td></tr>';
    return;
  }
  corpo.innerHTML = estado.congelamentos
    .map((item) => {
      const id = escapar(item.id);
      return `
        <tr>
          <td><strong>${escapar(item.nome)}</strong><br><small>${escapar(item.tipo)}</small></td>
          <td>${escapar(descricaoCongelamento(item))}</td>
          <td><span class="tag ${item.ativo ? "ativo" : "pausado"}">${item.ativo ? "ativa" : "pausada"}</span></td>
          <td class="celula-acoes">
            <div class="acoes-tabela">
              <button type="button" class="acao" data-congelamento-acao="${item.ativo ? "pausar" : "ativar"}" data-id="${id}">${item.ativo ? "Pausar" : "Ativar"}</button>
              <button type="button" class="acao perigo" data-congelamento-acao="remover" data-id="${id}">Remover</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
}

function renderizarAgendamentos() {
  preencherWorkflowsAgendamento();
  renderizarTabelaAgendamentos();
  renderizarCongelamentos();
  aplicarVisaoAgenda();
}

async function carregarAgendamentos() {
  try {
    const [agendamentos, congelamentos, execucoes] = await Promise.all([
      api("/api/agendamentos"),
      api("/api/congelamentos"),
      api("/api/execucoes?limite=200"),
    ]);
    estado.agendamentos = agendamentos || [];
    estado.congelamentos = congelamentos || [];
    estado.execucoesAgendadas = (execucoes || []).filter((item) => item.gatilho === "agendado");
    renderizarAgendamentos();
    await carregarGatilhos();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function salvarAgendamento(evento) {
  evento.preventDefault();
  const nome = document.getElementById("agenda-nome").value.trim();
  const workflowId = document.getElementById("agenda-workflow").value;
  if (!workflowId) {
    toast("Crie um fluxo antes de agendar.", "erro");
    return;
  }
  let entrada;
  try {
    entrada = JSON.parse(document.getElementById("agenda-entrada").value || "{}");
  } catch {
    toast("Os dados de entrada precisam ser um JSON válido.", "erro");
    return;
  }
  if (!entrada || Array.isArray(entrada) || typeof entrada !== "object") {
    toast("Os dados de entrada devem ser um objeto JSON.", "erro");
    return;
  }
  try {
    await api("/api/agendamentos", {
      method: "POST",
      body: JSON.stringify({
        nome,
        workflow_id: workflowId,
        tipo: document.getElementById("agenda-tipo").value,
        expressao: expressaoAgendamento(),
        entrada,
        ativo: document.getElementById("agenda-ativo").checked,
      }),
    });
    document.getElementById("form-agendamento").classList.add("oculto");
    await carregarAgendamentos();
    toast("Agendamento salvo.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function acionarAgendamento(id, acao) {
  const agendamento = estado.agendamentos.find((item) => item.id === id);
  if (!agendamento) return;
  if (acao === "remover" && !window.confirm(`Remover o agendamento "${agendamento.nome}"?`)) {
    return;
  }
  try {
    if (acao === "rodar") {
      const execucao = await api(`/api/agendamentos/${id}/executar`, { method: "POST" });
      toast(
        execucao.status === "erro"
          ? `Execução com erro: ${execucao.erro || "ver trace"}`
          : "Agendamento executado agora.",
        execucao.status === "erro" ? "erro" : "ok",
      );
    } else if (acao === "pausar" || acao === "ativar") {
      await api(`/api/agendamentos/${id}`, {
        method: "PUT",
        body: JSON.stringify({ ativo: acao === "ativar" }),
      });
      toast(acao === "ativar" ? "Agendamento ativado." : "Agendamento pausado.");
    } else if (acao === "remover") {
      await api(`/api/agendamentos/${id}`, { method: "DELETE" });
      toast("Agendamento removido.");
    }
    await carregarAgendamentos();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function salvarCongelamento(evento) {
  evento.preventDefault();
  const tipo = document.getElementById("cong-tipo").value;
  const data = document.getElementById("cong-data").value;
  if (tipo === "data" && !data) {
    toast("Informe a data da janela.", "erro");
    return;
  }
  const inicio = document.getElementById("cong-hora-inicio").value;
  const fim = document.getElementById("cong-hora-fim").value;
  if (!inicio || !fim) {
    toast("Informe o início e o fim da janela.", "erro");
    return;
  }
  try {
    await api("/api/congelamentos", {
      method: "POST",
      body: JSON.stringify({
        nome: document.getElementById("cong-nome").value.trim(),
        tipo,
        data: tipo === "data" ? data : null,
        dia_semana: tipo === "semanal" ? Number(document.getElementById("cong-dia-semana").value) : null,
        hora_inicio: inicio,
        hora_fim: fim,
        ativo: document.getElementById("cong-ativo").checked,
      }),
    });
    document.getElementById("form-congelamento").classList.add("oculto");
    await carregarAgendamentos();
    toast("Janela de congelamento salva.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function acionarCongelamento(id, acao) {
  const item = estado.congelamentos.find((congelamento) => congelamento.id === id);
  if (!item) return;
  if (acao === "remover" && !window.confirm(`Remover a janela "${item.nome}"?`)) {
    return;
  }
  try {
    if (acao === "remover") {
      await api(`/api/congelamentos/${id}`, { method: "DELETE" });
      toast("Janela removida.");
    } else {
      await api(`/api/congelamentos/${id}/ativo`, {
        method: "POST",
        body: JSON.stringify({ ativo: acao === "ativar" }),
      });
      toast(acao === "ativar" ? "Janela ativada." : "Janela pausada.");
    }
    await carregarAgendamentos();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function verificarAgendamentosAgora() {
  try {
    const resultado = await api("/api/agendamentos/verificar", { method: "POST" });
    await carregarAgendamentos();
    toast(
      `${resultado.executados} executado(s), ${resultado.erros} erro(s), ${resultado.congelados || 0} congelado(s) — ${resultado.verificados} verificado(s).`,
    );
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

function pode(permissao) {
  if (!permissao) return true;
  if (!estado.eu) return false;
  if (estado.eu.admin) return true;
  return (estado.eu.permissoes || []).includes(permissao);
}

function podeView(view) {
  return pode(PERMISSAO_POR_VIEW[view]);
}

async function carregarEu() {
  try {
    estado.eu = await api("/api/auth/me");
  } catch (erro) {
    estado.eu = null;
    console.error(erro);
  }
  aplicarPermissoesUI();
}

function aplicarPermissoesUI() {
  document.querySelectorAll("[data-permissao]").forEach((elemento) => {
    elemento.classList.toggle("oculto", !pode(elemento.dataset.permissao));
  });
  document.querySelectorAll(".nav-link").forEach((botao) => {
    botao.classList.toggle("oculto", !podeView(botao.dataset.view));
  });

  const botoes = {
    "btn-hero-novo": "workflows.gerir",
    "btn-novo-fluxo": "workflows.gerir",
    "btn-salvar": "workflows.gerir",
    "btn-executar": "workflows.executar",
    "btn-excluir": "workflows.gerir",
    "btn-novo-agendamento": "agendamentos.gerir",
    "btn-verificar-agendamentos": "agendamentos.gerir",
    "btn-novo-congelamento": "agendamentos.gerir",
  };
  Object.entries(botoes).forEach(([id, permissao]) => {
    const botao = document.getElementById(id);
    if (botao) botao.classList.toggle("oculto", !pode(permissao));
  });

  const formularioCredencial = document.getElementById("form-credencial");
  if (formularioCredencial && !pode("credenciais.gerir")) formularioCredencial.classList.add("oculto");
  const botaoCredencial = document.getElementById("btn-nova-credencial");
  if (botaoCredencial) {
    botaoCredencial.classList.toggle(
      "oculto",
      !pode("credenciais.gerir") || !formularioCredencial?.classList.contains("oculto"),
    );
  }

  const nome = estado.eu?.nome || "Visitante";
  const email = estado.eu?.email || "faça login";
  document.getElementById("usuario-nome").textContent = nome;
  document.getElementById("usuario-email").textContent = email;
  document.getElementById("usuario-avatar").textContent = iniciaisUsuario(nome);
  // como na Lagoa: logado mostra "Sair" embaixo do nome; sem login, o modo/e-mail
  const logado = Boolean(estado.eu?.auth);
  document.getElementById("btn-sair").classList.toggle("oculto", !logado);
  document.getElementById("btn-sair").title = logado ? `Sair (${email})` : "Sair";
  document.getElementById("usuario-email").classList.toggle("oculto", logado);
}

function iniciaisUsuario(nome) {
  const partes = String(nome || "").trim().split(/\s+/).filter(Boolean);
  if (!partes.length) return "C";
  if (partes.length === 1) return partes[0].slice(0, 2).toUpperCase();
  return (partes[0][0] + partes[partes.length - 1][0]).toUpperCase();
}

async function entrar(evento) {
  evento.preventDefault();
  const erro = document.getElementById("erro-login");
  erro.textContent = "";
  try {
    await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        email: document.getElementById("login-email").value.trim(),
        senha: document.getElementById("login-senha").value,
      }),
    });
    document.getElementById("dialog-login").close();
    await carregarEu();
    await carregarTudo();
    const hash = location.hash.replace("#", "");
    const destino = Object.prototype.hasOwnProperty.call(TITULOS, hash) && podeView(hash) ? hash : "dashboard";
    trocarView(destino, false);
    toast(`Olá, ${estado.eu?.nome || "Capivara"}!`);
  } catch (falha) {
    erro.textContent = falha.message;
  }
}

async function sair() {
  try {
    await api("/api/auth/logout", { method: "POST" });
  } catch (erro) {
    console.error(erro);
  }
  estado.eu = { auth: true, autenticado: false, nome: "Visitante", email: "", permissoes: [] };
  estado.usuarios = [];
  estado.papeis = [];
  estado.permissoes = [];
  estado.empresas = [];
  estado.auditoria = [];
  aplicarPermissoesUI();
  document.getElementById("dialog-login").showModal();
}

async function carregarAcessos() {
  try {
    if (pode("usuarios.gerir")) {
      const [usuarios, papeis, permissoes, empresas] = await Promise.all([
        api("/api/usuarios"),
        api("/api/papeis"),
        api("/api/permissoes"),
        api("/api/empresas"),
      ]);
      estado.usuarios = usuarios || [];
      estado.papeis = papeis || [];
      estado.permissoes = permissoes || [];
      estado.empresas = empresas || [];
      renderizarUsuarios();
      renderizarPapeis();
      preencherPapeis();
      preencherPermissoes(document.getElementById("permissoes-papel"));
    }
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

function preencherPapeis() {
  const seletor = document.getElementById("usuario-form-papel");
  seletor.innerHTML = `<option value="">Sem papel</option>${estado.papeis
    .map((papel) => `<option value="${escapar(papel.id)}">${escapar(papel.nome)}</option>`)
    .join("")}`;
}

function preencherPermissoes(container, selecionadas = []) {
  if (!container) return;
  container.innerHTML = estado.permissoes
    .map(
      (item) => `
        <label>
          <input type="checkbox" value="${escapar(item.chave)}" ${selecionadas.includes(item.chave) ? "checked" : ""}>
          ${escapar(item.chave)} — ${escapar(item.descricao)}
        </label>
      `,
    )
    .join("");
}

function renderizarUsuarios() {
  const corpo = document.getElementById("corpo-usuarios");
  corpo.innerHTML = estado.usuarios
    .map(
      (usuario) => `
        <tr>
          <td><strong>${escapar(usuario.nome)}</strong></td>
          <td>${escapar(usuario.email)}</td>
          <td>${escapar(usuario.papeis.join(", ") || "—")}</td>
          <td><span class="tag ${usuario.admin ? "admin" : ""}">${usuario.admin ? "sim" : "não"}</span></td>
          <td><span class="tag ${usuario.ativo ? "ativo" : "inativo"}">${usuario.ativo ? "ativo" : "inativo"}</span></td>
          <td class="celula-acoes">
            <div class="acesso-acoes">
              <button type="button" data-acao-usuario="ativo" data-id-usuario="${escapar(usuario.id)}">${usuario.ativo ? "Desativar" : "Ativar"}</button>
              <button type="button" data-acao-usuario="admin" data-id-usuario="${escapar(usuario.id)}">${usuario.admin ? "Remover admin" : "Tornar admin"}</button>
              <button type="button" data-acao-usuario="senha" data-id-usuario="${escapar(usuario.id)}">Nova senha</button>
            </div>
          </td>
        </tr>
      `,
    )
    .join("");
}

function renderizarPapeis() {
  const alvo = document.getElementById("lista-papeis");
  alvo.innerHTML = `<div class="lista-simples">${estado.papeis
    .map(
      (papel) => `
        <div>
          <strong>${escapar(papel.nome)}</strong>
          <span class="tag">${papel.permissoes.length} permissões</span>
          <p class="papel-permissoes">${escapar(papel.permissoes.join(" · ") || "nenhuma")}</p>
          <div class="acesso-acoes">
            <button type="button" data-permissoes-papel="${escapar(papel.id)}">Editar permissões</button>
          </div>
        </div>
      `,
    )
    .join("")}</div>`;
}

async function acionarUsuario(id, acao) {
  const usuario = estado.usuarios.find((item) => item.id === id);
  if (!usuario) return;
  const corpo = {};
  if (acao === "ativo") corpo.ativo = !usuario.ativo;
  if (acao === "admin") corpo.admin = !usuario.admin;
  if (acao === "senha") {
    const senha = window.prompt(`Nova senha para ${usuario.email}:`);
    if (!senha) return;
    if (senha.length < 6) {
      toast("A senha precisa ter pelo menos 6 caracteres.", "erro");
      return;
    }
    corpo.senha = senha;
  }
  try {
    await api(`/api/usuarios/${id}/acao`, {
      method: "POST",
      body: JSON.stringify(corpo),
    });
    await carregarAcessos();
    toast("Usuário atualizado.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

function abrirPermissoes(id) {
  const papel = estado.papeis.find((item) => item.id === id);
  if (!papel) return;
  estado.papelEditando = papel;
  document.getElementById("dialog-permissoes-titulo").textContent = papel.nome;
  document.getElementById("dialog-permissoes-subtitulo").textContent = papel.descricao || "Permissões do papel";
  preencherPermissoes(
    document.getElementById("dialog-permissoes-lista"),
    papel.permissoes,
  );
  document.getElementById("dialog-permissoes").showModal();
}

async function salvarPermissoes() {
  if (!estado.papelEditando) return;
  const permissoes = Array.from(
    document.querySelectorAll("#dialog-permissoes-lista input:checked"),
  ).map((input) => input.value);
  try {
    await api(`/api/papeis/${estado.papelEditando.id}/permissoes`, {
      method: "POST",
      body: JSON.stringify({ permissoes }),
    });
    document.getElementById("dialog-permissoes").close();
    await carregarAcessos();
    toast("Permissões salvas.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function criarUsuario(evento) {
  evento.preventDefault();
  const papel = document.getElementById("usuario-form-papel").value;
  try {
    await api("/api/usuarios", {
      method: "POST",
      body: JSON.stringify({
        nome: document.getElementById("usuario-form-nome").value.trim(),
        email: document.getElementById("usuario-form-email").value.trim(),
        senha: document.getElementById("usuario-form-senha").value,
        admin: document.getElementById("usuario-form-admin").checked,
        papeis: papel ? [papel] : [],
      }),
    });
    document.getElementById("form-usuario").reset();
    await carregarAcessos();
    toast("Usuário criado.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function criarPapel(evento) {
  evento.preventDefault();
  const permissoes = Array.from(
    document.querySelectorAll("#permissoes-papel input:checked"),
  ).map((input) => input.value);
  try {
    await api("/api/papeis", {
      method: "POST",
      body: JSON.stringify({
        nome: document.getElementById("papel-form-nome").value.trim(),
        descricao: document.getElementById("papel-form-descricao").value.trim(),
        permissoes,
      }),
    });
    document.getElementById("form-papel").reset();
    await carregarAcessos();
    toast("Papel criado.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function criarEmpresa() {
  const campo = document.getElementById("empresa-form-nome");
  const nome = campo.value.trim();
  if (!nome) return;
  try {
    await api("/api/empresas", {
      method: "POST",
      body: JSON.stringify({ nome }),
    });
    campo.value = "";
    await carregarAcessos();
    toast("Empresa criada.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

function configurarEventos() {
  document.getElementById("form-login").addEventListener("submit", entrar);
  document.getElementById("btn-sair").addEventListener("click", sair);
  document.getElementById("form-usuario").addEventListener("submit", criarUsuario);
  document.getElementById("form-papel").addEventListener("submit", criarPapel);
  document.getElementById("btn-nova-empresa").addEventListener("click", criarEmpresa);
  document.getElementById("btn-fechar-permissoes").addEventListener("click", () => {
    document.getElementById("dialog-permissoes").close();
  });
  document.getElementById("btn-salvar-permissoes").addEventListener("click", salvarPermissoes);
  document.getElementById("dialog-permissoes").addEventListener("click", (evento) => {
    if (evento.target === evento.currentTarget) evento.currentTarget.close();
  });

  document.getElementById("btn-hero-novo").addEventListener("click", novoWorkflow);
  document.getElementById("btn-hero-exemplo").addEventListener("click", async () => {
    if (!estado.workflows.length) {
      toast("Nenhum fluxo de exemplo disponível.", "erro");
      return;
    }
    await carregarWorkflow(estado.workflows[0].id);
    trocarView("fluxos");
  });

  document.getElementById("btn-novo-fluxo").addEventListener("click", novoWorkflow);
  document.getElementById("btn-ativo").addEventListener("click", alternarAtivoWorkflow);
  document.getElementById("btn-banco-exemplo").addEventListener("click", criarBancoExemplo);
  document.getElementById("btn-verificar-gatilhos").addEventListener("click", verificarGatilhosAgora);
  document.getElementById("form-modelo").addEventListener("submit", usarModelo);
  document.getElementById("btn-fechar-modelo").addEventListener("click", () => document.getElementById("dialog-modelo").close());
  document.getElementById("btn-cancelar-modelo").addEventListener("click", () => document.getElementById("dialog-modelo").close());
  document.getElementById("form-descreva").addEventListener("submit", descrever);
  document.querySelectorAll(".exemplo-descreva").forEach((botao) => {
    botao.addEventListener("click", () => {
      document.getElementById("descreva-texto").value = botao.textContent.trim();
      descrever();
    });
  });
  document.getElementById("descreva-resultado").addEventListener("click", (evento) => {
    const usar = evento.target.closest("[data-usar-sugestao]");
    if (usar) usarSugestao(usar.dataset.usarSugestao, JSON.parse(usar.dataset.preenchimento || "{}"));
  });
  document.getElementById("busca-modelos").addEventListener("input", (evento) => {
    estado.buscaModelo = evento.target.value;
    renderizarModelos();
  });
  document.querySelectorAll("[data-canal-modelo]").forEach((botao) => {
    botao.addEventListener("click", () => {
      estado.filtroCanalModelo = botao.dataset.canalModelo;
      renderizarModelos();
    });
  });
  document.getElementById("btn-salvar").addEventListener("click", () => salvarWorkflow());
  document.getElementById("btn-executar").addEventListener("click", executarWorkflow);
  document.getElementById("btn-excluir").addEventListener("click", excluirWorkflow);
  document.getElementById("seletor-workflow").addEventListener("change", (evento) => carregarWorkflow(evento.target.value));

  document.getElementById("btn-atualizar-execucoes").addEventListener("click", carregarExecucoes);
  document.getElementById("btn-atualizar-agendamentos").addEventListener("click", carregarAgendamentos);
  document.getElementById("btn-verificar-agendamentos").addEventListener("click", verificarAgendamentosAgora);
  document.getElementById("btn-novo-agendamento").addEventListener("click", novoAgendamento);
  document.getElementById("agenda-cancelar").addEventListener("click", () => {
    document.getElementById("form-agendamento").classList.add("oculto");
  });
  document.getElementById("btn-novo-congelamento").addEventListener("click", novoCongelamento);
  document.getElementById("cong-tipo").addEventListener("change", atualizarCamposCongelamento);
  document.getElementById("cong-cancelar").addEventListener("click", () => {
    document.getElementById("form-congelamento").classList.add("oculto");
  });
  document.getElementById("form-congelamento").addEventListener("submit", salvarCongelamento);
  document.getElementById("btn-agenda-lista").addEventListener("click", () => mudarVisaoAgenda("lista"));
  document.getElementById("btn-agenda-calendario").addEventListener("click", () => mudarVisaoAgenda("calendario"));
  document.getElementById("cal-agenda-prev").addEventListener("click", () => mudarMesAgenda(-1));
  document.getElementById("cal-agenda-next").addEventListener("click", () => mudarMesAgenda(1));
  document.getElementById("cal-agenda-hoje").addEventListener("click", irParaHojeAgenda);
  document.getElementById("form-agendamento").addEventListener("submit", salvarAgendamento);
  document.getElementById("agenda-tipo").addEventListener("change", atualizarCamposAgendamento);
  document.querySelectorAll("#agenda-dias input").forEach((input) => {
    input.addEventListener("change", aplicarDiasAgenda);
  });
  document.getElementById("btn-fechar-run").addEventListener("click", () => {
    document.getElementById("run-panel").classList.add("oculto");
  });

  document.getElementById("btn-zoom-in").addEventListener("click", () => estado.editor.zoom_in());
  document.getElementById("btn-zoom-out").addEventListener("click", () => estado.editor.zoom_out());
  document.getElementById("btn-zoom-reset").addEventListener("click", () => estado.editor.zoom_reset());
  document.getElementById("busca-paleta").addEventListener("input", renderizarPaleta);

  const paleta = document.getElementById("paleta-lista");
  paleta.addEventListener("dragstart", (evento) => {
    const item = evento.target.closest(".paleta-item");
    if (!item) return;
    evento.dataTransfer.setData("application/x-capivara", item.dataset.tipo);
    evento.dataTransfer.effectAllowed = "copy";
  });
  paleta.addEventListener("click", (evento) => {
    const item = evento.target.closest(".paleta-item");
    if (!item) return;
    adicionarNo(item.dataset.tipo, 320, 240);
  });

  document.getElementById("form-credencial").addEventListener("submit", async (evento) => {
    evento.preventDefault();
    const nome = document.getElementById("cred-nome").value.trim();
    const tipo = document.getElementById("cred-tipo").value;
    let dados;
    try {
      dados = JSON.parse(document.getElementById("cred-dados").value);
    } catch {
      toast("Os dados da credencial precisam ser um JSON válido.", "erro");
      return;
    }
    if (!dados || Array.isArray(dados) || typeof dados !== "object") {
      toast("Os dados devem ser um objeto JSON.", "erro");
      return;
    }
    try {
      await api("/api/credenciais", {
        method: "POST",
        body: JSON.stringify({ nome, tipo, dados }),
      });
      abrirFormularioCredencial(false);
      await carregarCredenciais();
      toast("Credencial salva.");
    } catch (erro) {
      toast(erro.message, "erro");
    }
  });

  document.getElementById("cred-tipo").addEventListener("change", atualizarModeloCredencial);
  document.getElementById("btn-nova-credencial").addEventListener("click", () => abrirFormularioCredencial(true));
  document.getElementById("btn-cancelar-credencial").addEventListener("click", () => abrirFormularioCredencial(false));
  document.getElementById("btn-fechar-dialog").addEventListener("click", () => document.getElementById("dialog-execucao").close());
  document.getElementById("dialog-execucao").addEventListener("click", (evento) => {
    if (evento.target === evento.currentTarget) evento.currentTarget.close();
  });

  document.addEventListener("click", (evento) => {
    const ir = evento.target.closest("[data-ir]");
    if (ir) trocarView(ir.dataset.ir);
    const execucao = evento.target.closest("[data-execucao]");
    if (execucao) abrirExecucao(execucao.dataset.execucao);
    const remover = evento.target.closest("[data-remover-cred]");
    if (remover) removerCredencial(remover.dataset.removerCred);
    const agenda = evento.target.closest("[data-agenda-acao]");
    if (agenda) acionarAgendamento(agenda.dataset.id, agenda.dataset.agendaAcao);
    const usar = evento.target.closest("[data-usar-modelo]");
    if (usar) abrirModelo(usar.dataset.usarModelo);
    const gatilho = evento.target.closest("[data-gatilho-acao]");
    if (gatilho) acionarGatilho(gatilho.dataset.id, gatilho.dataset.gatilhoAcao);
    const congelamento = evento.target.closest("[data-congelamento-acao]");
    if (congelamento) acionarCongelamento(congelamento.dataset.id, congelamento.dataset.congelamentoAcao);
    const acaoUsuario = evento.target.closest("[data-acao-usuario]");
    if (acaoUsuario) acionarUsuario(acaoUsuario.dataset.idUsuario, acaoUsuario.dataset.acaoUsuario);
    const papelPermissoes = evento.target.closest("[data-permissoes-papel]");
    if (papelPermissoes) abrirPermissoes(papelPermissoes.dataset.permissoesPapel);
  });

  document.addEventListener("keydown", (evento) => {
    if ((evento.metaKey || evento.ctrlKey) && evento.key.toLowerCase() === "s") {
      evento.preventDefault();
      if (VIEW_ATUAL === "fluxos") salvarWorkflow();
    }
    if (evento.key === "Escape") {
      const dialog = document.getElementById("dialog-execucao");
      if (dialog.open) dialog.close();
      const permissoes = document.getElementById("dialog-permissoes");
      if (permissoes.open) permissoes.close();
      const modelo = document.getElementById("dialog-modelo");
      if (modelo.open) modelo.close();
      document.getElementById("run-panel").classList.add("oculto");
    }
    const digitando = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName);
    if (!digitando && (evento.key === "Delete" || evento.key === "Backspace") && estado.noSelecionado) {
      evento.preventDefault();
      estado.editor.removeNodeId(estado.noSelecionado);
      limparInspetor();
      marcarAlterado();
    }
  });
}

/* ---------------------------------------------------------------- banco de dados */

function fluxoTemGatilhoDeDados() {
  const modulo = estado.editor?.module || "Home";
  const nos = estado.editor?.drawflow?.drawflow?.[modulo]?.data || {};
  return Object.values(nos).some((no) => GATILHOS_DE_DADOS.includes(no.data?.tipo));
}

function sugestoesDoBanco(chave, caminho, corpo, extrair) {
  if (!estado.cacheBanco[chave]) {
    estado.cacheBanco[chave] = api(caminho, { method: "POST", body: JSON.stringify(corpo) })
      .then(extrair)
      .catch(() => {
        delete estado.cacheBanco[chave];
        return [];
      });
  }
  return estado.cacheBanco[chave];
}

function tabelasDoBanco(credencial) {
  if (!credencial || !pode("workflows.gerir")) return Promise.resolve([]);
  return sugestoesDoBanco(`t|${credencial}`, "/api/bancos/tabelas", { credencial }, (r) => r.tabelas || []);
}

function colunasDoBanco(credencial, tabela) {
  if (!credencial || !tabela || !pode("workflows.gerir")) return Promise.resolve([]);
  return sugestoesDoBanco(
    `c|${credencial}|${tabela}`,
    "/api/bancos/colunas",
    { credencial, tabela },
    (r) => (r.colunas || []).map((coluna) => coluna.nome),
  );
}

function preencherDatalist(lista, valores) {
  if (lista) lista.innerHTML = valores.map((valor) => `<option value="${escapar(valor)}"></option>`).join("");
}

async function preencherSugestoesBanco(idNo, conector) {
  if (conector.credencial_tipo !== "banco") return;
  const no = estado.editor.getNodeFromId(idNo);
  const config = no?.data?.config || {};
  if (!config.credencial) return;
  const conteudo = document.getElementById("inspetor-conteudo");
  for (const campo of conector.campos || []) {
    if (campo.tipo !== "tabela" && campo.tipo !== "coluna") continue;
    const lista = conteudo.querySelector(`#lista-${CSS.escape(campo.nome)}`);
    if (!lista) continue;
    if (campo.tipo === "tabela") {
      preencherDatalist(lista, await tabelasDoBanco(config.credencial));
    } else {
      const tabela = config[campo.tabela_campo || "tabela"];
      preencherDatalist(lista, await colunasDoBanco(config.credencial, tabela));
    }
  }
}

async function alternarAtivoWorkflow() {
  if (!estado.workflowAtual) return;
  if (estado.alterado && !(await salvarWorkflow(true))) return;
  const ativo = !estado.workflowAtual.ativo;
  try {
    await definirAtivoWorkflow(estado.workflowAtual.id, ativo);
    toast(ativo ? "Fluxo ativado: o gatilho começa a vigiar." : "Fluxo pausado.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function definirAtivoWorkflow(id, ativo) {
  const atualizado = await api(`/api/workflows/${id}`, {
    method: "PUT",
    body: JSON.stringify({ ativo }),
  });
  const indice = estado.workflows.findIndex((item) => item.id === id);
  if (indice >= 0) estado.workflows[indice] = atualizado;
  if (estado.workflowAtual?.id === id) {
    estado.workflowAtual = { ...estado.workflowAtual, ativo: atualizado.ativo };
    atualizarStatusWorkflow();
  }
  return atualizado;
}

/* ---------------------------------------------------------------- gatilhos de dados */

async function carregarGatilhos() {
  if (!pode("workflows.ver")) return;
  try {
    estado.gatilhos = (await api("/api/gatilhos")) || [];
    renderizarGatilhos();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

function renderizarGatilhos() {
  const corpo = document.getElementById("corpo-gatilhos");
  if (!estado.gatilhos.length) {
    corpo.innerHTML = '<tr><td colspan="7" class="vazio">Nenhum fluxo com gatilho de banco ou planilha. Comece por um <button type="button" class="link" data-ir="modelos">modelo</button>.</td></tr>';
    return;
  }
  corpo.innerHTML = estado.gatilhos
    .map((item) => {
      const id = escapar(item.workflow_id);
      const fonte = item.tipo === "gatilho_planilha" ? "planilha" : "banco";
      const janela = item.janela_envio ? `<br><small>só ${escapar(item.janela_envio)}</small>` : "";
      const erro = item.ultimo_erro ? `<code class="erro">${escapar(truncar(item.ultimo_erro, 120))}</code>` : "";
      const aguardando = item.ativo && !item.iniciado ? '<br><small>marca o ponto de partida na 1ª verificação</small>' : "";
      return `
        <tr>
          <td><strong>${escapar(item.workflow_nome)}</strong></td>
          <td><span class="tag">${fonte}</span><br><small>${escapar(item.resumo)}</small></td>
          <td>a cada ${item.intervalo_minutos} min${janela}</td>
          <td class="mono">${formatarData(item.ultima_verificacao)}</td>
          <td>${item.disparos} disparo(s)${item.erros ? `<br><small>${item.erros} com erro</small>` : ""}</td>
          <td><span class="tag ${item.ativo ? "ativo" : "pausado"}">${item.ativo ? "ativo" : "pausado"}</span>${aguardando}${erro}</td>
          <td class="celula-acoes">
            <div class="acoes-tabela">
              <button type="button" class="acao" data-gatilho-acao="abrir" data-id="${id}">Abrir</button>
              <button type="button" class="acao" data-gatilho-acao="verificar" data-id="${id}">Verificar</button>
              <button type="button" class="acao" data-gatilho-acao="${item.ativo ? "pausar" : "ativar"}" data-id="${id}">${item.ativo ? "Pausar" : "Ativar"}</button>
              <button type="button" class="acao perigo" data-gatilho-acao="reiniciar" data-id="${id}">Recomeçar</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
}

async function acionarGatilho(id, acao) {
  const item = estado.gatilhos.find((gatilho) => gatilho.workflow_id === id);
  if (!item) return;
  try {
    if (acao === "abrir") {
      await carregarWorkflow(id);
      trocarView("fluxos");
      return;
    }
    if (acao === "verificar") {
      const resultado = await api(`/api/gatilhos/${id}/verificar`, { method: "POST" });
      if (resultado.ultimo_erro && resultado.erros) toast(`Erro no gatilho: ${resultado.ultimo_erro}`, "erro");
      else toast(`Verificado: ${resultado.disparos} disparo(s).`);
    } else if (acao === "ativar" || acao === "pausar") {
      await definirAtivoWorkflow(id, acao === "ativar");
      toast(acao === "ativar" ? "Gatilho ativado." : "Gatilho pausado.");
    } else if (acao === "reiniciar") {
      const ok = window.confirm(
        `Recomeçar o gatilho de "${item.workflow_nome}"? Ele marca um novo ponto de partida e esquece o que já viu.`,
      );
      if (!ok) return;
      await api(`/api/gatilhos/${id}/reiniciar`, { method: "POST" });
      toast("Gatilho recomeçado.");
    }
    await carregarGatilhos();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function verificarGatilhosAgora() {
  try {
    const resultado = await api("/api/gatilhos/verificar", { method: "POST" });
    toast(`${resultado.verificados} gatilho(s) verificados · ${resultado.disparos} disparo(s).`);
    await carregarGatilhos();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

/* ---------------------------------------------------------------- modelos prontos */

async function carregarModelos() {
  try {
    if (!estado.modelosProntos.length) estado.modelosProntos = (await api("/api/modelos")) || [];
    renderizarModelos();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

function renderizarModelos() {
  const filtro = estado.filtroCanalModelo;
  document.querySelectorAll("[data-canal-modelo]").forEach((botao) => {
    botao.classList.toggle("ativo", botao.dataset.canalModelo === filtro);
  });
  document.getElementById("btn-banco-exemplo").disabled = !pode("workflows.gerir") || !pode("credenciais.gerir");
  const termo = estado.buscaModelo
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
  const casaBusca = (modelo) => {
    if (!termo) return true;
    const texto = `${modelo.titulo} ${modelo.descricao} ${modelo.area} ${modelo.canal_nome} ${(modelo.passos || []).join(" ")}`
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
    return termo.split(/\s+/).every((palavra) => texto.includes(palavra));
  };
  const areas = [...new Set(estado.modelosProntos.map((modelo) => modelo.area))];
  const filtroArea = estado.filtroAreaModelo;
  const barraAreas = document.getElementById("filtro-areas-modelos");
  barraAreas.innerHTML = ["", ...areas]
    .map((area) => {
      const total = estado.modelosProntos.filter((m) => (!area || m.area === area) && (!filtro || m.canal === filtro) && casaBusca(m)).length;
      return `<button type="button" class="chip-conjunto ${area === filtroArea ? "ativo" : ""}" data-area-modelo="${escapar(area)}">${escapar(area || "Todas as áreas")} <small>${total}</small></button>`;
    })
    .join("");
  barraAreas.querySelectorAll("[data-area-modelo]").forEach((botao) => {
    botao.addEventListener("click", () => {
      estado.filtroAreaModelo = botao.dataset.areaModelo;
      renderizarModelos();
    });
  });

  const icones = { email: "✉", whatsapp: "✆", dados: "⇄", equipe: "⚑" };
  const cartao = (modelo) => `
        <article class="modelo-card canal-${escapar(modelo.canal)}">
          <div class="modelo-card-topo">
            <span class="modelo-icone">${icones[modelo.canal] || "◇"}</span>
            <div>
              <h3>${escapar(modelo.titulo)}</h3>
              <span class="tag">${escapar(modelo.canal_nome)}</span>
              <span class="tag">${escapar(modelo.gatilho)}</span>
              ${modelo.bloqueado ? `<span class="tag plano-pago" title="Pacote por setor: disponível a partir do plano ${escapar(modelo.plano_minimo)}">🔒 ${escapar(modelo.plano_minimo)}</span>` : ""}
            </div>
          </div>
          <p>${escapar(modelo.descricao)}</p>
          <ol class="modelo-passos">${(modelo.passos || []).map((passo) => `<li>${escapar(passo)}</li>`).join("")}</ol>
          <div class="modelo-card-rodape">
            <button type="button" class="botao-primario" data-usar-modelo="${escapar(modelo.id)}" ${pode("workflows.gerir") ? "" : "disabled"}>Usar modelo</button>
          </div>
        </article>
      `;
  const grade = document.getElementById("grade-modelos");
  const itens = estado.modelosProntos.filter(
    (modelo) =>
      (!filtro || modelo.canal === filtro) && (!filtroArea || modelo.area === filtroArea) && casaBusca(modelo),
  );
  if (!itens.length) {
    grade.innerHTML = '<p class="vazio">Nenhum modelo com esse filtro.</p>';
    return;
  }
  grade.innerHTML = areas
    .map((area) => {
      const daArea = itens.filter((modelo) => modelo.area === area);
      if (!daArea.length) return "";
      return `
        <section class="grupo-area">
          <h3 class="titulo-area">${escapar(area)} <small>${daArea.length} modelo(s)</small></h3>
          <div class="grade-modelos-area">${daArea.map(cartao).join("")}</div>
        </section>
      `;
    })
    .join("");
}

function campoModelo(parametro, valores = {}) {
  if (Object.prototype.hasOwnProperty.call(valores, parametro.nome)) {
    parametro = { ...parametro, padrao: valores[parametro.nome] };
  }
  const id = `modelo-param-${escapar(parametro.nome)}`;
  const base = `id="${id}" data-param="${escapar(parametro.nome)}" data-tipo-param="${escapar(parametro.tipo)}" ${parametro.obrigatorio ? "required" : ""}`;
  const ajuda = parametro.ajuda ? `<span class="ajuda">${escapar(parametro.ajuda)}</span>` : "";
  const rotulo = `${escapar(parametro.rotulo)}${parametro.obrigatorio ? " *" : ""}`;
  if (parametro.tipo === "credencial") {
    const opcoes = estado.credenciais.filter((credencial) => credencial.tipo === parametro.credencial_tipo);
    const sugestao = opcoes.length === 1 ? opcoes[0].nome : "";
    const html = opcoes
      .map((credencial) => `<option value="${escapar(credencial.nome)}" ${credencial.nome === sugestao ? "selected" : ""}>${escapar(credencial.nome)}</option>`)
      .join("");
    const vazio = opcoes.length
      ? ajuda
      : `<span class="ajuda">Nenhuma credencial do tipo <strong>${escapar(parametro.credencial_tipo)}</strong>. Crie em <button type="button" class="link" data-ir="credenciais" data-fechar-modelo>Credenciais</button>.</span>`;
    return `<label>${rotulo}<select ${base}><option value="">— escolha —</option>${html}</select>${vazio}</label>`;
  }
  if (parametro.tipo === "textarea") {
    return `<label class="campo-largo">${rotulo}<textarea ${base} rows="5" spellcheck="false">${escapar(parametro.padrao ?? "")}</textarea>${ajuda}</label>`;
  }
  const lista = parametro.lista ? `list="lista-${escapar(parametro.nome)}"` : "";
  const datalist = parametro.lista ? `<datalist id="lista-${escapar(parametro.nome)}"></datalist>` : "";
  const tipo = parametro.tipo === "number" ? "number" : "text";
  return `<label>${rotulo}<input type="${tipo}" ${base} ${lista} autocomplete="off" value="${escapar(parametro.padrao ?? "")}">${datalist}${ajuda}</label>`;
}

function abrirModelo(id, valores = {}) {
  const modelo = estado.modelosProntos.find((item) => item.id === id);
  if (!modelo) return;
  estado.modeloAtual = modelo;
  document.getElementById("dialog-modelo-titulo").textContent = `${modelo.titulo} · ${modelo.canal_nome}`;
  document.getElementById("dialog-modelo-subtitulo").textContent = modelo.descricao;
  document.getElementById("modelo-nome").value = `${modelo.titulo} (${modelo.canal_nome})`;

  const grupos = {};
  for (const parametro of modelo.parametros) {
    (grupos[parametro.grupo] ||= []).push(parametro);
  }
  document.getElementById("modelo-campos").innerHTML = Object.entries(grupos)
    .map(
      ([grupo, parametros]) => `
        <fieldset class="grupo-modelo">
          <legend>${escapar(grupo)}</legend>
          <div class="grade-campos-modelo">${parametros.map((p) => campoModelo(p, valores)).join("")}</div>
        </fieldset>
      `,
    )
    .join("");

  const caixa = document.getElementById("modelo-whatsapp");
  const sugestao = modelo.whatsapp_template;
  caixa.classList.toggle("oculto", !sugestao);
  if (sugestao) {
    caixa.innerHTML = `
      <strong>Template para cadastrar no WhatsApp Manager</strong>
      <p>Pela regra da API oficial da Meta, a primeira mensagem para o cliente precisa ser um template aprovado. Crie um com estes dados (categoria <strong>${escapar(sugestao.categoria)}</strong>, idioma pt_BR):</p>
      <p class="mono">Nome: ${escapar(sugestao.nome)}</p>
      <pre class="codigo">${escapar(sugestao.corpo)}</pre>
      ${sugestao.categoria === "MARKETING" ? "<p class=\"ajuda\">Mensagem de marketing: envie só para quem aceitou receber (opt-in).</p>" : ""}
    `;
  }

  const formulario = document.getElementById("form-modelo");
  formulario.querySelectorAll("[data-param]").forEach((campo) => {
    const nome = campo.dataset.param;
    if (nome === "credencial_banco" || nome.startsWith("tabela_")) {
      campo.addEventListener("change", atualizarSugestoesModelo);
    }
  });
  formulario.querySelectorAll("[data-fechar-modelo]").forEach((botao) => {
    botao.addEventListener("click", () => document.getElementById("dialog-modelo").close());
  });
  document.getElementById("dialog-modelo").showModal();
  atualizarSugestoesModelo();
}

async function atualizarSugestoesModelo() {
  const modelo = estado.modeloAtual;
  const formulario = document.getElementById("form-modelo");
  const valor = (nome) => formulario.querySelector(`[data-param="${CSS.escape(nome)}"]`)?.value.trim() || "";
  const credencial = valor("credencial_banco");
  if (!modelo || !credencial) return;
  const tabelas = await tabelasDoBanco(credencial);
  for (const parametro of modelo.parametros) {
    const lista = formulario.querySelector(`#lista-${CSS.escape(parametro.nome)}`);
    if (!lista) continue;
    if (parametro.lista === "tabelas") preencherDatalist(lista, tabelas);
    if (parametro.lista === "colunas") {
      preencherDatalist(lista, await colunasDoBanco(credencial, valor(parametro.tabela_param)));
    }
  }
}

async function usarModelo(evento) {
  evento.preventDefault();
  const modelo = estado.modeloAtual;
  if (!modelo) return;
  const parametros = {};
  document.querySelectorAll("#form-modelo [data-param]").forEach((campo) => {
    const valor = campo.value;
    parametros[campo.dataset.param] = campo.dataset.tipoParam === "number" && valor !== "" ? Number(valor) : valor;
  });
  try {
    const workflow = await api(`/api/modelos/${modelo.id}/usar`, {
      method: "POST",
      body: JSON.stringify({ nome: document.getElementById("modelo-nome").value.trim(), parametros }),
    });
    document.getElementById("dialog-modelo").close();
    estado.workflows.unshift(workflow);
    await carregarWorkflow(workflow.id);
    trocarView("fluxos");
    await carregarEstatisticas();
    toast("Fluxo criado e pausado. Clique em ▶ Rodar para testar com o registro mais recente e depois em Ativar.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function criarBancoExemplo() {
  try {
    const resultado = await api("/api/modelos/banco-exemplo", { method: "POST" });
    estado.cacheBanco = {};
    await carregarCredenciais();
    toast(`Lojinha criada: ${resultado.tabelas.clientes} clientes e ${resultado.tabelas.pedidos} pedidos (credencial ${resultado.credencial}).`);
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

/* ---------------------------------------------------------------- descreva o que quer criar */

const NOMES_CANAL = { email: "E-mail", whatsapp: "WhatsApp", teams: "Teams", slack: "Slack" };

function resumoEntendi(entendi) {
  const itens = [];
  if (entendi.canal) itens.push(["Canal", NOMES_CANAL[entendi.canal] || entendi.canal]);
  if (entendi.publico) itens.push(["Para", entendi.publico === "equipe" ? "a equipe" : "o cliente"]);
  if (entendi.prazo) {
    const { quantidade, unidade, quando } = entendi.prazo;
    const sufixo = quando === "antes" ? " antes" : quando === "depois" ? " depois" : "";
    itens.push(["Prazo", quantidade === 0 && unidade === "dias" ? "no dia" : `${quantidade} ${unidade}${sufixo}`]);
  }
  if (entendi.agenda) {
    const { frequencia, dia, hora } = entendi.agenda;
    const dias = { seg: "segunda", ter: "terça", qua: "quarta", qui: "quinta", sex: "sexta", sab: "sábado", dom: "domingo" };
    let quando = frequencia === "diario" ? "todo dia" : frequencia === "semanal" ? "toda semana" : "todo mês";
    if (frequencia === "mensal" && dia) quando = `todo dia ${dia}`;
    if (frequencia === "semanal" && dia) quando = `toda ${dias[dia] || dia}`;
    itens.push(["Quando", hora ? `${quando} às ${hora}` : quando]);
  }
  if (entendi.status) itens.push(["Quando virar", entendi.status]);
  return itens
    .map(([rotulo, valor]) => `<span class="entendi-chip"><small>${escapar(rotulo)}</small>${escapar(valor)}</span>`)
    .join("");
}

async function descrever(evento) {
  evento?.preventDefault();
  const texto = document.getElementById("descreva-texto").value.trim();
  const alvo = document.getElementById("descreva-resultado");
  if (!texto) {
    document.getElementById("descreva-texto").focus();
    return;
  }
  alvo.classList.remove("oculto");
  alvo.innerHTML = '<p class="vazio">Entendendo…</p>';
  try {
    const resultado = await api("/api/intencao", { method: "POST", body: JSON.stringify({ texto }) });
    renderizarSugestoes(resultado);
  } catch (erro) {
    alvo.innerHTML = `<p class="vazio">${escapar(erro.message)}</p>`;
  }
}

function renderizarSugestoes(resultado) {
  const alvo = document.getElementById("descreva-resultado");
  const sugestoes = resultado.sugestoes || [];
  const chips = resumoEntendi(resultado.entendi || {});
  const titulo = !sugestoes.length || resultado.confianca === "baixa"
    ? sugestoes.length
      ? "Ainda não temos um modelo exato para isso. Os mais parecidos:"
      : "Ainda não temos um modelo para isso."
    : resultado.confianca === "alta"
      ? "Achamos o modelo:"
      : "Talvez seja um destes:";
  const podeCriar = pode("workflows.gerir");
  const cartoes = sugestoes
    .map((sugestao, indice) => {
      const preenchimento = escapar(JSON.stringify(sugestao.preenchimento || {}));
      const botoes = sugestao.variantes
        .map((variante) => {
          const principal = variante.id === sugestao.recomendado;
          return `<button type="button" class="${principal ? "botao-primario" : "botao-secundario"}" data-usar-sugestao="${escapar(variante.id)}" data-preenchimento="${preenchimento}" ${podeCriar ? "" : "disabled"}>${principal ? "Usar · " : ""}${escapar(variante.canal_nome)}</button>`;
        })
        .join("");
      return `
        <article class="sugestao-card ${indice === 0 && resultado.confianca !== "baixa" ? "destaque" : ""}">
          <span class="tag">${escapar(sugestao.area)}</span>
          <h3>${escapar(sugestao.titulo)}</h3>
          <p>${escapar(sugestao.descricao)}</p>
          <div class="sugestao-botoes">${botoes}</div>
        </article>
      `;
    })
    .join("");
  alvo.innerHTML = `
    <div class="descreva-cabecalho">
      <h3>${escapar(titulo)}</h3>
      ${chips ? `<div class="entendi"><span class="entendi-rotulo">Entendi:</span>${chips}</div>` : ""}
    </div>
    ${cartoes ? `<div class="sugestoes">${cartoes}</div>` : ""}
    <p class="descreva-rodape">Não é isso?
      <button class="link" type="button" data-ir="modelos">Ver todos os modelos</button> ·
      <button class="link" type="button" onclick="novoWorkflow()">Começar do zero</button>
    </p>
  `;
}

async function usarSugestao(id, preenchimento) {
  try {
    if (!estado.modelosProntos.length) estado.modelosProntos = (await api("/api/modelos")) || [];
    abrirModelo(id, preenchimento);
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

window.permitirSoltar = function permitirSoltar(evento) {
  evento.preventDefault();
  evento.dataTransfer.dropEffect = "copy";
};

window.soltarNo = function soltarNo(evento) {
  evento.preventDefault();
  const tipo = evento.dataTransfer.getData("application/x-capivara");
  if (!tipo || !estado.editor) return;
  const area = estado.editor.precanvas.getBoundingClientRect();
  const x = (evento.clientX - area.left) / estado.editor.zoom;
  const y = (evento.clientY - area.top) / estado.editor.zoom;
  adicionarNo(tipo, x, y);
};

// ====================================================================== pacote janeiro/2027
// Simulação, versões, reprocessamento, jornadas, marketing (métricas, marca, LGPD,
// WhatsApp, IA) e plano do SaaS.

function moeda(valor) {
  return Number(valor || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

function percentual(valor) {
  return valor === null || valor === undefined ? "—" : `${String(valor).replace(".", ",")}%`;
}

function linhaVazia(colunas, texto) {
  return `<tr><td colspan="${colunas}"><p class="vazio">${escapar(texto)}</p></td></tr>`;
}

function configurarExtras() {
  document.getElementById("btn-simular").addEventListener("click", simularWorkflow);
  document.getElementById("btn-versoes").addEventListener("click", abrirVersoes);
  document.getElementById("btn-reprocessar-erros").addEventListener("click", reprocessarErros);
  document.getElementById("btn-atualizar-jornadas").addEventListener("click", carregarJornadas);
  document.getElementById("btn-descreva-ia").addEventListener("click", descreverComIA);
  document.querySelectorAll("[data-fechar-dialog]").forEach((botao) =>
    botao.addEventListener("click", () => botao.closest("dialog").close()));
  document.addEventListener("click", (evento) => {
    const alvo = (seletor) => evento.target.closest(seletor);
    if (alvo("[data-reprocessar]")) reprocessarExecucao(alvo("[data-reprocessar]").dataset.reprocessar);
    if (alvo("[data-restaurar-versao]")) restaurarVersao(alvo("[data-restaurar-versao]").dataset.restaurarVersao);
    if (alvo("[data-sair-jornada]")) sairJornada(alvo("[data-sair-jornada]").dataset.sairJornada);
    if (alvo("[data-reinscrever]")) {
      const botao = alvo("[data-reinscrever]");
      reinscrever(botao.dataset.canal, botao.dataset.reinscrever);
    }
    if (alvo("[data-aba-mkt]")) trocarAbaMarketing(alvo("[data-aba-mkt]").dataset.abaMkt);
    if (alvo("[data-mudar-plano]")) {
      const botao = alvo("[data-mudar-plano]");
      mudarPlanoEmpresa(botao.dataset.mudarPlano, botao.closest("tr").querySelector("select").value);
    }
  });
  document.getElementById("metricas-dias").addEventListener("change", carregarMetricas);
  document.getElementById("form-marca").addEventListener("submit", salvarMarca);
  document.getElementById("form-marca").addEventListener("input", () => atualizarPreviaMarca());
  document.getElementById("form-supressao").addEventListener("submit", adicionarSupressao);
  let atraso = null;
  document.getElementById("supressao-busca").addEventListener("input", () => {
    window.clearTimeout(atraso);
    atraso = window.setTimeout(carregarSupressoes, 300);
  });
  document.getElementById("form-ia").addEventListener("submit", salvarIA);
  document.getElementById("previa-entrada").addEventListener("input", () => {
    window.clearTimeout(atraso);
    atraso = window.setTimeout(() => estado.previaNo && abrirPreviaEmail(estado.previaNo), 400);
  });
}

async function carregarRecursosExtras() {
  try {
    const planos = await api("/api/saas/planos");
    document.getElementById("nav-plano").classList.toggle("oculto", !planos.ativo);
  } catch {
    /* sem SaaS */
  }
  if (!pode("workflows.ver")) return;
  try {
    const ia = await api("/api/ia/config");
    estado.iaConfig = ia;
    document.getElementById("btn-descreva-ia").classList.toggle("oculto", !ia.ativa || !pode("workflows.gerir"));
  } catch {
    /* IA desligada */
  }
}

// ---------------------------------------------------------------- simulação, versões, reprocessar
async function simularWorkflow() {
  if (!estado.workflowAtual) return;
  const salvo = await salvarWorkflow(true);
  if (!salvo) return;
  const texto = window.prompt(
    "Dados de exemplo para a simulação (JSON). Nada será enviado: e-mails, WhatsApp e APIs só mostram o que fariam.",
    '{"nome": "Ana", "email": "ana@exemplo.com"}',
  );
  if (texto === null) return;
  let entrada = {};
  try {
    entrada = texto.trim() ? JSON.parse(texto) : {};
  } catch {
    toast("Os dados de exemplo precisam ser um JSON válido.", "erro");
    return;
  }
  try {
    const execucao = await api(`/api/workflows/${salvo.id}/simular`, { method: "POST", body: JSON.stringify({ entrada }) });
    mostrarRun(execucao);
    toast(execucao.status === "erro" ? `Simulação com erro: ${execucao.erro}` : "Simulação concluída: nada foi enviado.", execucao.status === "erro" ? "erro" : "ok");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function abrirVersoes() {
  if (!estado.workflowAtual) return;
  try {
    const dados = await api(`/api/workflows/${estado.workflowAtual.id}/versoes`);
    document.getElementById("corpo-versoes").innerHTML = dados.versoes.length
      ? dados.versoes.map((versao) => `
        <tr>
          <td><strong>v${versao.versao}</strong>${versao.versao === dados.atual ? ' <span class="tag">atual</span>' : ""}</td>
          <td>${escapar(versao.nome)}</td>
          <td>${versao.nos}</td>
          <td>${escapar(versao.autor || "—")}</td>
          <td class="mono">${escapar(formatarData(versao.criado_em))}</td>
          <td class="celula-acoes">${versao.versao !== dados.atual && pode("workflows.gerir") ? `<button class="acao" type="button" data-restaurar-versao="${versao.versao}">Voltar para esta</button>` : ""}</td>
        </tr>`).join("")
      : linhaVazia(6, "Ainda não há versões salvas.");
    document.getElementById("dialog-versoes").showModal();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function restaurarVersao(versao) {
  if (!estado.workflowAtual) return;
  if (!window.confirm(`Voltar o fluxo para a versão ${versao}? A versão atual continua no histórico.`)) return;
  try {
    const fluxo = await api(`/api/workflows/${estado.workflowAtual.id}/versoes/${versao}/restaurar`, { method: "POST" });
    document.getElementById("dialog-versoes").close();
    estado.alterado = false;
    estado.workflows = await api("/api/workflows");
    await carregarWorkflow(fluxo.id);
    toast(`Fluxo voltou para a versão ${versao} (salvo como v${fluxo.versao}).`);
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function reprocessarExecucao(id) {
  try {
    const execucao = await api(`/api/execucoes/${id}/reprocessar`, { method: "POST" });
    toast(execucao.status === "erro" ? `Reprocessada, mas deu erro de novo: ${execucao.erro}` : "Execução reprocessada.", execucao.status === "erro" ? "erro" : "ok");
    await carregarExecucoes();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function reprocessarErros() {
  if (!window.confirm("Rodar de novo as execuções com erro das últimas 24 horas (até 20)?")) return;
  try {
    const resultado = await api("/api/execucoes/reprocessar-erros", { method: "POST", body: JSON.stringify({}) });
    toast(`${resultado.reprocessadas} reprocessada(s): ${resultado.concluido || 0} ok, ${resultado.erro || 0} com erro.`);
    await carregarExecucoes();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

// ---------------------------------------------------------------- jornadas
async function carregarJornadas() {
  try {
    const dados = await api("/api/jornadas");
    const r = dados.resumo || {};
    document.getElementById("jornadas-resumo").innerHTML = [
      ["Aguardando", r.aguardando || 0, "pessoas no meio de uma jornada"],
      ["Continuaram", r.concluida || 0, "seguiram para o próximo passo"],
      ["Compraram e saíram", r.saiu || 0, "saíram ao converter"],
      ["Tiradas", r.cancelada || 0, "saíram à mão ou por descadastro"],
    ].map(([rotulo, valor, ajuda]) => `
      <div class="resumo-card"><p class="resumo-rotulo">${rotulo}</p><p class="resumo-valor">${valor}</p><p class="resumo-ajuda">${ajuda}</p></div>`).join("");
    document.getElementById("corpo-jornadas").innerHTML = dados.esperas.length
      ? dados.esperas.map((espera) => `
        <tr>
          <td><strong>${escapar(espera.contato || "—")}</strong></td>
          <td>${escapar(espera.workflow_nome || espera.workflow_id)}</td>
          <td class="mono">${escapar(formatarData(espera.retomar_em))}</td>
          <td>${espera.sair_se_converteu ? "sim" : "não"}</td>
          <td class="celula-acoes"><button class="acao" type="button" data-sair-jornada="${escapar(espera.id)}">Tirar da jornada</button></td>
        </tr>`).join("")
      : linhaVazia(5, "Ninguém esperando. Use o nó 'Esperar (jornada)' num fluxo para criar sequências por contato.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function sairJornada(id) {
  if (!window.confirm("Tirar este contato da jornada? Os próximos passos não serão enviados.")) return;
  try {
    await api("/api/jornadas/sair", { method: "POST", body: JSON.stringify({ espera_id: id }) });
    await carregarJornadas();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

// ---------------------------------------------------------------- marketing
function trocarAbaMarketing(aba) {
  estado.abaMkt = aba;
  document.querySelectorAll("[data-aba-mkt]").forEach((botao) => botao.classList.toggle("ativo", botao.dataset.abaMkt === aba));
  document.querySelectorAll(".aba-mkt").forEach((painel) => painel.classList.toggle("oculto", painel.dataset.aba !== aba));
  carregarMarketing();
}

function carregarMarketing() {
  const aba = estado.abaMkt || "metricas";
  if (aba === "metricas") carregarMetricas();
  if (aba === "marca") carregarMarca();
  if (aba === "descadastros") carregarSupressoes();
  if (aba === "whatsapp") carregarMensagensWhatsApp();
  if (aba === "ia") carregarIA();
}

async function carregarMetricas() {
  const dias = document.getElementById("metricas-dias").value;
  try {
    const dados = await api(`/api/metricas?dias=${dias}`);
    const t = dados.totais;
    document.getElementById("metricas-resumo").innerHTML = [
      ["Execuções", t.execucoes, `${t.erros} com erro`],
      ["E-mails", t.emails, "enviados no período"],
      ["WhatsApp", t.whatsapp, "mensagens enviadas"],
      ["Conversões", t.conversoes, moeda(t.valor)],
    ].map(([rotulo, valor, ajuda]) => `
      <div class="resumo-card"><p class="resumo-rotulo">${rotulo}</p><p class="resumo-valor">${Number(valor).toLocaleString("pt-BR")}</p><p class="resumo-ajuda">${escapar(ajuda)}</p></div>`).join("");
    document.getElementById("corpo-metricas").innerHTML = dados.fluxos.length
      ? dados.fluxos.map((f) => `
        <tr>
          <td><strong>${escapar(f.nome)}</strong>${f.aguardando ? `<br><small>${f.aguardando} em jornada</small>` : ""}</td>
          <td class="num">${f.execucoes}${f.erros ? ` <small class="texto-erro">(${f.erros} erro)</small>` : ""}</td>
          <td class="num">${f.email.enviados}</td>
          <td class="num">${percentual(f.email.taxa_abertura)}</td>
          <td class="num">${percentual(f.email.taxa_clique)}</td>
          <td class="num">${f.whatsapp.enviados}</td>
          <td class="num">${f.whatsapp.lidos}</td>
          <td class="num">${f.conversoes}${f.taxa_conversao !== null ? ` <small>(${percentual(f.taxa_conversao)})</small>` : ""}</td>
          <td class="num">${moeda(f.valor)}</td>
        </tr>`).join("")
      : linhaVazia(9, "Sem execuções no período.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function carregarMarca() {
  try {
    const marca = await api("/api/marca");
    document.getElementById("marca-nome").value = marca.nome;
    document.getElementById("marca-cor").value = marca.cor;
    document.getElementById("marca-logo").value = marca.logo_url;
    document.getElementById("marca-rodape").value = marca.rodape;
    document.getElementById("marca-endereco").value = marca.endereco;
    atualizarPreviaMarca();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

function dadosMarca() {
  return {
    nome: document.getElementById("marca-nome").value,
    cor: document.getElementById("marca-cor").value,
    logo_url: document.getElementById("marca-logo").value,
    rodape: document.getElementById("marca-rodape").value,
    endereco: document.getElementById("marca-endereco").value,
  };
}

async function atualizarPreviaMarca() {
  window.clearTimeout(estado.timerMarca);
  estado.timerMarca = window.setTimeout(async () => {
    // A prévia da aba Marca usa a marca salva; ao salvar, atualiza.
    const previa = await api("/api/email/previa", {
      method: "POST",
      body: JSON.stringify({
        config: { usar_marca: true, marketing: true, titulo: "Novidades da semana", assunto: "Novidades",
          corpo: "Olá, {{ entrada.nome }}!\n\nChegaram produtos novos na loja. **Frete grátis** até domingo.",
          botao_texto: "Ver novidades", botao_url: "https://exemplo.com.br" },
        entrada: { nome: "Ana" },
      }),
    }).catch(() => null);
    if (previa) document.getElementById("marca-previa").srcdoc = previa.html;
  }, 250);
}

async function salvarMarca(evento) {
  evento.preventDefault();
  try {
    await api("/api/marca", { method: "PUT", body: JSON.stringify(dadosMarca()) });
    toast("Marca salva.");
    atualizarPreviaMarca();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function carregarSupressoes() {
  const busca = encodeURIComponent(document.getElementById("supressao-busca").value.trim());
  try {
    const lista = await api(`/api/supressoes?busca=${busca}`);
    const podeGerir = pode("marketing.gerir");
    document.getElementById("corpo-supressoes").innerHTML = lista.length
      ? lista.map((item) => `
        <tr>
          <td><strong>${escapar(item.contato)}</strong></td>
          <td><span class="tag">${escapar(item.canal)}</span></td>
          <td>${escapar(item.motivo || "—")}</td>
          <td>${escapar(item.origem || "—")}</td>
          <td class="mono">${escapar(formatarData(item.criado_em))}</td>
          <td class="celula-acoes">${podeGerir ? `<button class="acao" type="button" data-canal="${escapar(item.canal)}" data-reinscrever="${escapar(item.contato)}">Reinscrever</button>` : ""}</td>
        </tr>`).join("")
      : linhaVazia(6, "Ninguém na lista.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function adicionarSupressao(evento) {
  evento.preventDefault();
  try {
    await api("/api/supressoes", {
      method: "POST",
      body: JSON.stringify({
        canal: document.getElementById("supressao-canal").value,
        contato: document.getElementById("supressao-contato").value.trim(),
        motivo: document.getElementById("supressao-motivo").value.trim(),
      }),
    });
    document.getElementById("supressao-contato").value = "";
    document.getElementById("supressao-motivo").value = "";
    await carregarSupressoes();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function reinscrever(canal, contato) {
  if (!window.confirm(`${contato} voltará a receber marketing por ${canal}. Só faça isso com o consentimento da pessoa.`)) return;
  try {
    await api(`/api/supressoes/${encodeURIComponent(canal)}/${encodeURIComponent(contato)}`, { method: "DELETE" });
    await carregarSupressoes();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function carregarMensagensWhatsApp() {
  document.getElementById("url-webhook-whatsapp").textContent = `${window.location.origin}/api/whatsapp/webhook`;
  try {
    const lista = await api("/api/whatsapp/mensagens");
    document.getElementById("corpo-mensagens-wa").innerHTML = lista.length
      ? lista.map((m) => `
        <tr>
          <td><strong>${escapar(m.nome || m.de)}</strong><br><small class="mono">${escapar(m.de)}</small></td>
          <td>${escapar(m.texto || `(${m.tipo})`)}</td>
          <td class="mono">${escapar(formatarData(m.recebido_em))}</td>
        </tr>`).join("")
      : linhaVazia(3, "Nenhuma mensagem recebida ainda.");
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function carregarIA() {
  try {
    const config = await api("/api/ia/config");
    const seletor = document.getElementById("ia-credencial");
    seletor.innerHTML = '<option value="">— escolha —</option>' + estado.credenciais
      .map((c) => `<option value="${escapar(c.nome)}" ${c.nome === config.credencial ? "selected" : ""}>${escapar(c.nome)} (${escapar(c.tipo)})</option>`)
      .join("");
    document.getElementById("ia-provedor").value = config.provedor || "";
    document.getElementById("ia-modelo").value = config.modelo || "";
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function salvarIA(evento) {
  evento.preventDefault();
  try {
    const config = await api("/api/ia/config", {
      method: "PUT",
      body: JSON.stringify({
        provedor: document.getElementById("ia-provedor").value,
        credencial: document.getElementById("ia-credencial").value,
        modelo: document.getElementById("ia-modelo").value,
      }),
    });
    toast(config.ativa ? "IA configurada: o botão ✨ aparece em Visão geral." : "IA desligada.");
    carregarRecursosExtras();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

async function descreverComIA() {
  const texto = document.getElementById("descreva-texto").value.trim();
  if (!texto) {
    document.getElementById("descreva-texto").focus();
    return;
  }
  const botao = document.getElementById("btn-descreva-ia");
  botao.disabled = true;
  botao.textContent = "✨ Pensando…";
  try {
    const resultado = await api("/api/intencao/ia", { method: "POST", body: JSON.stringify({ texto }) });
    toast(`${resultado.titulo} (${resultado.canal}): ${resultado.explicacao}`);
    await usarSugestao(resultado.modelo_id, resultado.parametros);
  } catch (erro) {
    toast(erro.message, "erro");
  } finally {
    botao.disabled = false;
    botao.textContent = "✨ Preencher com IA";
  }
}

async function abrirPreviaEmail(noId) {
  const no = estado.editor.getNodeFromId(noId);
  if (!no) return;
  estado.previaNo = noId;
  let entrada = {};
  try {
    entrada = JSON.parse(document.getElementById("previa-entrada").value || "{}");
  } catch {
    return; // ainda digitando o JSON
  }
  try {
    const previa = await api("/api/email/previa", { method: "POST", body: JSON.stringify({ config: no.data.config || {}, entrada }) });
    document.getElementById("previa-assunto").textContent = previa.assunto || "(sem assunto)";
    document.getElementById("previa-iframe").srcdoc = previa.html;
    const dialogo = document.getElementById("dialog-previa");
    if (!dialogo.open) dialogo.showModal();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}

// ---------------------------------------------------------------- plano (SaaS)
async function carregarPlano() {
  const alvo = document.getElementById("plano-conteudo");
  try {
    const dados = await api("/api/saas/minha-empresa");
    if (dados.operador) {
      const [planos, empresas] = await Promise.all([api("/api/saas/planos"), pode("planos.gerir") ? api("/api/saas/empresas") : []]);
      const opcoes = (atual) => planos.planos.map((p) => `<option value="${escapar(p.id)}" ${p.id === atual ? "selected" : ""}>${escapar(p.nome)}</option>`).join("");
      alvo.innerHTML = `
        <div class="card">
          <div class="card-cabecalho"><div><h3>Planos</h3><p class="subtitulo">Valores e limites valem para todas as empresas. Ajuste pela API <code>PUT /api/saas/planos/{id}</code>.</p></div></div>
          <div class="tabela-envolucro"><table class="tabela"><thead><tr><th>Plano</th><th>Preço/mês</th><th>Execuções/mês</th><th>Fluxos</th><th>Usuários</th></tr></thead><tbody>
          ${planos.planos.map((p) => `<tr><td><strong>${escapar(p.nome)}</strong></td><td class="num">${moeda(p.preco_mensal)}</td><td class="num">${p.limite_execucoes ?? "∞"}</td><td class="num">${p.limite_fluxos ?? "∞"}</td><td class="num">${p.limite_usuarios ?? "∞"}</td></tr>`).join("")}
          </tbody></table></div>
        </div>
        <div class="card">
          <div class="card-cabecalho"><div><h3>Empresas</h3><p class="subtitulo">Uso do mês e situação da assinatura de cada cliente.</p></div></div>
          <div class="tabela-envolucro"><table class="tabela"><thead><tr><th>Empresa</th><th>Situação</th><th>Execuções</th><th>Fluxos</th><th>Próx. cobrança</th><th>Plano</th></tr></thead><tbody>
          ${empresas.length ? empresas.map((e) => `<tr><td><strong>${escapar(e.nome)}</strong></td><td><span class="status status-${e.assinatura.status === "ativa" ? "concluido" : "erro"}">${escapar(e.assinatura.status)}</span></td><td class="num">${e.uso.execucoes_mes}</td><td class="num">${e.uso.fluxos}</td><td class="mono">${escapar(e.assinatura.proxima_cobranca || "—")}</td><td class="celula-acoes"><select>${opcoes(e.assinatura.plano_id)}</select><button class="acao" type="button" data-mudar-plano="${escapar(e.id)}">Aplicar</button></td></tr>`).join("") : linhaVazia(6, "Nenhuma empresa cadastrada (Acessos → Empresas).")}
          </tbody></table></div>
        </div>`;
      return;
    }
    const { assinatura, uso, limites, cobrancas } = dados;
    const barra = (rotulo, valor, limite) => {
      const total = limite ?? null;
      const largura = total ? Math.min(100, Math.round((100 * valor) / total)) : 0;
      return `<div class="uso-linha"><span>${rotulo}</span><strong>${valor}${total !== null ? ` / ${total}` : " (ilimitado)"}</strong><div class="uso-barra"><span style="width:${largura}%"></span></div></div>`;
    };
    alvo.innerHTML = `
      <div class="grid-duas">
        <div class="card">
          <h3>Plano ${escapar(assinatura.plano.nome)}</h3>
          <p class="subtitulo">${assinatura.plano.preco_mensal ? `${moeda(assinatura.plano.preco_mensal)} por mês` : "Gratuito"} · situação: <strong>${escapar(assinatura.status)}</strong></p>
          ${barra("Execuções neste mês", uso.execucoes_mes, limites.execucoes_mes)}
          ${barra("Fluxos", uso.fluxos, limites.fluxos)}
          ${barra("Usuários", uso.usuarios, limites.usuarios)}
          <p class="ajuda">Simulações não contam no limite. Para mudar de plano, fale com a gente.</p>
        </div>
        <div class="card">
          <h3>Cobranças</h3>
          ${cobrancas.length ? cobrancas.map((c) => `
            <div class="cobranca"><strong>${escapar(c.referencia)}</strong> · ${moeda(c.valor)} · <span class="status status-${c.status === "paga" ? "concluido" : "executando"}">${escapar(c.status)}</span>
            ${c.status !== "paga" && c.qr_code ? `<label class="ajuda">PIX copia e cola</label><textarea readonly rows="2" class="mono">${escapar(c.qr_code)}</textarea>` : ""}</div>`).join("") : '<p class="vazio">Nenhuma cobrança.</p>'}
        </div>
      </div>`;
  } catch (erro) {
    alvo.innerHTML = `<p class="vazio">${escapar(erro.message)}</p>`;
  }
}

async function mudarPlanoEmpresa(empresaId, planoId) {
  try {
    await api(`/api/saas/empresas/${empresaId}/plano`, { method: "POST", body: JSON.stringify({ plano_id: planoId }) });
    toast("Plano atualizado.");
    carregarPlano();
  } catch (erro) {
    toast(erro.message, "erro");
  }
}


// ====================================================================== lojas: webhook e conexão guiada
const TIPOS_OAUTH = ["nuvemshop", "shopify", "mercado_pago", "bling", "melhor_envio"];

async function mostrarWebhookLoja(plataforma) {
  const caixa = document.getElementById("webhook-loja");
  if (!caixa || !estado.workflowAtual?.id) return;
  try {
    const info = await api(`/api/lojas/url/${estado.workflowAtual.id}?plataforma=${encodeURIComponent(plataforma)}`);
    caixa.innerHTML = `
      <label>Endereço do webhook</label>
      <code class="url-webhook">${escapar(info.url)}</code>
      <div class="barra-acoes">
        <button class="botao-secundario" type="button" id="btn-copiar-webhook">Copiar</button>
        ${info.registro_pela_api ? '<button class="botao-secundario" type="button" id="btn-registrar-webhook">Registrar na loja</button>' : ""}
      </div>
      <p class="ajuda">${info.registro_pela_api ? "Registrar na loja cadastra o webhook pela API (precisa da loja conectada)." : "Cadastre este endereço no painel do app da plataforma."}
      ${info.assinada ? " A assinatura de cada aviso é conferida com o segredo da credencial." : " Esta plataforma não assina os avisos: o endereço é secreto, não compartilhe."}
      Eventos comuns: <code>${escapar(info.eventos_sugeridos)}</code>.</p>`;
    document.getElementById("btn-copiar-webhook").addEventListener("click", async () => {
      await navigator.clipboard.writeText(info.url);
      toast("Endereço copiado.");
    });
    document.getElementById("btn-registrar-webhook")?.addEventListener("click", async () => {
      try {
        await salvarWorkflow(true);
        const r = await api(`/api/lojas/registrar/${estado.workflowAtual.id}`, { method: "POST" });
        toast(r.ok ? "Webhook registrado na loja." : `A loja respondeu: ${r.criados.map((c) => `${c.evento} ${c.status}`).join(", ")}`, r.ok ? "ok" : "erro");
      } catch (erro) {
        toast(erro.message, "erro");
      }
    });
  } catch (erro) {
    caixa.innerHTML = `<p class="ajuda">${escapar(erro.message)}</p>`;
  }
}

document.addEventListener("click", async (evento) => {
  const botao = evento.target.closest("[data-conectar-cred]");
  if (!botao) return;
  try {
    const r = await api(`/api/oauth/${botao.dataset.tipo}/iniciar?credencial=${encodeURIComponent(botao.dataset.conectarCred)}`);
    window.open(r.url, "_blank", "noopener");
    toast(`Autorize na loja. Cadastre no app da plataforma o retorno: ${r.retorno}`);
  } catch (erro) {
    toast(erro.message, "erro");
  }
});
