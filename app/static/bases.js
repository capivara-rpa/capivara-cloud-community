/* Minhas bases: a jornada "o que você quer salvar?" e a tabela editável.
   Script clássico, carregado depois do app.js (usa api, escapar, toast, estado e trocarView). */
const Bases = (() => {
  const s = {
    tabelas: [], copias: null, tipos: {}, assuntos: [], credencial: null, limites: { tabelas: null, linhas: 0, excel: true },
    passo: "inicio", // inicio | campos | tabela
    nova: null, // { rotulo, singular, sugestoes, colunas, arquivo, amostra, total }
    atual: null, // resposta de GET /api/bases/{tabela}
    filtro: { busca: "", ordem: "", decrescente: false, conferir: false, pagina: 1 },
    marcadas: new Set(),
    recemCriada: false,
    pedido: 0,
  };
  const raiz = () => document.getElementById("bases-raiz");
  const janela = () => document.getElementById("dialog-base");
  const podeGerir = () => pode("bases.gerir");
  const podeApagar = () => pode("bases.apagar");
  const post = (caminho, corpo, method = "POST") => api(caminho, { method, body: JSON.stringify(corpo || {}) });
  const url = (resto = "") => `/api/bases/${encodeURIComponent(s.atual.nome)}${resto}`;
  const plural = (n, um, varios) => `${Number(n).toLocaleString("pt-BR")} ${Number(n) === 1 ? um : varios}`;

  async function tentar(funcao) {
    try {
      return await funcao();
    } catch (erro) {
      toast(erro.message, "erro");
      return undefined;
    }
  }

  /* ------------------------------------------------------------ valores na tela */

  function mostrar(coluna, valor) {
    if (valor === null || valor === undefined || valor === "") return "";
    if (coluna.tipo === "dinheiro" && typeof valor === "number") return moeda(valor);
    if (coluna.tipo === "numero" && typeof valor === "number") return valor.toLocaleString("pt-BR", { maximumFractionDigits: 6 });
    if (coluna.tipo === "data" && /^\d{4}-\d{2}-\d{2}/.test(valor)) return valor.slice(0, 10).split("-").reverse().join("/");
    return String(valor);
  }

  function celulaHtml(coluna, valor) {
    const texto = escapar(mostrar(coluna, valor));
    if (!texto) return "";
    if (coluna.tipo === "lista" || coluna.tipo === "sim_nao") return `<span class="bs-pilula">${texto}</span>`;
    return texto;
  }

  function quando(texto) {
    // o histórico vem no horário do Cloud, sem fuso: só muda a ordem dos pedaços
    const p = String(texto || "").split(/[- :.T]/);
    return p.length >= 5 ? `${p[2]}/${p[1]} às ${p[3]}:${p[4]}` : "";
  }

  const icone = (tipo) => `<i class="bs-tipo" data-tipo="${tipo}" aria-hidden="true">${escapar(s.tipos[tipo]?.icone || "Aa")}</i>`;
  const opcoesTipo = (atual) => Object.entries(s.tipos)
    .map(([id, t]) => `<option value="${id}" ${id === atual ? "selected" : ""}>${escapar(t.nome)}</option>`).join("");

  /* ------------------------------------------------------------ início */

  async function abrirView() {
    if (!s.atual && s.passo === "inicio") raiz().innerHTML = `<p class="vazio">Carregando…</p>`;
    const dados = await tentar(() => api("/api/bases"));
    if (!dados) return;
    Object.assign(s, { tabelas: dados.tabelas, copias: dados.copias, tipos: dados.tipos, assuntos: dados.assuntos, credencial: dados.credencial, limites: dados.limites });
    s.recemCriada = false;
    if (s.passo === "tabela" && s.atual) return recarregar();
    if (s.passo === "campos") return desenharCampos();
    desenharInicio();
  }

  function desenharInicio() {
    s.passo = "inicio";
    s.atual = null;
    const usados = new Set(s.tabelas.map((t) => t.rotulo));
    const ideias = s.assuntos.filter((a) => !usados.has(a)).slice(0, 7);
    const primeira = !s.tabelas.length;
    const teto = s.limites.tabelas;
    const cheio = teto !== null && s.tabelas.length >= teto;
    const pergunta = podeGerir() && !cheio ? `
      <div class="hero descreva bs-hero">
        <div class="hero-texto descreva-texto">
          <span class="eyebrow">MINHAS BASES</span>
          <h2>O que você quer salvar?</h2>
          <p>${primeira
            ? "Não precisa ter banco de dados nem sistema. Conte o que quer guardar e a Capivara monta a tabela, pronta para usar nos fluxos."
            : "Cada tabela nova já fica disponível como fonte de dados nos seus fluxos."}</p>
          <form class="descreva-caixa" data-bs-form="assunto" autocomplete="off">
            <input name="frase" maxlength="200" placeholder="Ex.: fornecedores" aria-label="O que você quer salvar?" required>
            <button class="botao-primario" type="submit">Continuar</button>
          </form>
          <div class="descreva-exemplos">
            <span>Mais comuns:</span>
            ${ideias.map((a) => `<button type="button" class="exemplo-descreva" data-bs="assunto" data-valor="${escapar(a)}">${escapar(a)}</button>`).join("")}
          </div>
          ${s.limites.excel ? `<div class="descreva-links">
            <button class="link" type="button" data-bs="planilha-nova">Já tenho isso em uma planilha</button>
          </div>` : ""}
        </div>
        <div class="hero-mascote descreva-mascote"><img src="/static/img/capivara.svg" alt=""></div>
      </div>` : "";

    const cartoes = s.tabelas.map((t) => `
      <button type="button" class="bs-cartao" data-bs="abrir" data-valor="${escapar(t.nome)}">
        <span class="bs-cartao-topo"><strong>${escapar(t.rotulo)}</strong>
          ${t.fluxos.length ? `<span class="tag ativo">${plural(t.fluxos.length, "fluxo", "fluxos")}</span>` : `<span class="tag">sem fluxo</span>`}</span>
        <span class="bs-cartao-num">${Number(t.linhas).toLocaleString("pt-BR")}<small>${t.linhas === 1 ? "linha" : "linhas"}</small></span>
        <span class="bs-cartao-cols">${t.colunas.slice(0, 5).map((c) => escapar(c.rotulo)).join(" · ")}${t.colunas.length > 5 ? ` · +${t.colunas.length - 5}` : ""}</span>
        <small class="bs-suave">Mudou em ${quando(t.atualizado_em)}</small>
      </button>`).join("");

    raiz().innerHTML = `${pergunta}${teto !== null ? avisoTeto(cheio) : ""}
      ${primeira ? comoFunciona() : `
      <div class="bs-titulo"><h3>Suas tabelas</h3>
        ${s.limites.excel ? `<a class="botao-secundario" href="/api/bases/excel" download>Baixar tudo em Excel</a>` : ""}</div>
      <div class="bs-cartoes">${cartoes}</div>
      ${cartaoCopias()}`}`;
    if (primeira) raiz().querySelector("input[name=frase]")?.focus();
  }

  const avisoTeto = (cheio) => `
    <p class="bs-teto${cheio ? " cheio" : ""}"><span class="tag plano-pago">🔒 Gratuito</span>
      ${s.tabelas.length} de ${s.limites.tabelas} tabelas, com até ${s.limites.linhas.toLocaleString("pt-BR")} registros cada.
      Nos planos pagos: tabelas sem limite, mais registros e planilhas do Excel.</p>`;

  const comoFunciona = () => `
    <ol class="bs-passos">
      <li><b>Conte o que quer salvar</b><span>Fornecedores, clientes, contas a receber…</span></li>
      <li><b>Escolha as informações</b><span>Nome, telefone, CNPJ. A Capivara reconhece o tipo de cada uma.</span></li>
      <li><b>Use nos fluxos</b><span>A tabela vira fonte de dados na hora, sem configurar conexão.</span></li>
    </ol>`;

  function cartaoCopias() {
    const c = s.copias || {};
    return `<div class="card bs-copias">
      <div><h3>Cópias de segurança</h3>
        <p class="subtitulo">${c.ultima
          ? `Última cópia em ${formatarData(c.ultima)}. A Capivara guarda uma por dia, das últimas ${c.total > 14 ? c.total : 14}.`
          : "A primeira cópia é feita quando você começar a usar as tabelas."}</p>
        <p class="bs-nuvem"><span class="tag ${c.nuvem ? "ativo" : "pausado"}">${c.nuvem ? "ligada" : "ainda não disponível"}</span> Cópia no servidor da Capivara</p>
      </div>
      ${podeGerir() ? `<button type="button" class="botao-secundario" data-bs="copiar">Fazer cópia agora</button>` : ""}
    </div>`;
  }

  /* ------------------------------------------------------------ jornada: campos */

  async function responderAssunto(frase) {
    const entendido = await tentar(() => post("/api/bases/entender", { frase }));
    if (!entendido) return;
    s.nova = { ...entendido, colunas: [], arquivo: null, amostra: null, total: 0 };
    s.passo = "campos";
    desenharCampos();
  }

  const jaTem = (rotulo) => s.nova.colunas.some((c) => semAcento(c.rotulo) === semAcento(rotulo));
  const semAcento = (t) => String(t).normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

  const EXEMPLOS = {
    texto: ["…", "…"], numero: ["10", "25"], dinheiro: ["R$ 150,00", "R$ 89,90"], data: ["05/01/2027", "18/02/2027"],
    telefone: ["(11) 98765-4321", "(13) 3333-4444"], email: ["ana@exemplo.com", "beto@exemplo.com"],
    documento: ["11.222.333/0001-81", "123.456.789-09"], cep: ["01310-100", "11010-000"], sim_nao: ["sim", "não"],
  };

  function previa() {
    const n = s.nova;
    if (!n.colunas.length) return `<div class="bs-previa-vazia"><img src="/static/img/capivara.svg" alt="" width="90"><p>Sua tabela aparece aqui conforme você responde.</p></div>`;
    const linhas = n.amostra
      ? n.amostra.map((li) => n.colunas.map((c) => celulaHtml(c, li[c.chave])))
      : [0, 1].map((i) => n.colunas.map((c) => {
          const nome = /^(nome|cliente|contato)$/.test(semAcento(c.rotulo)) ? ["Ana Souza", "Beto Lima"] : null;
          const valor = c.tipo === "lista" ? (c.opcoes || [])[i] : (nome || EXEMPLOS[c.tipo] || [])[i];
          return `<span class="bs-exemplo">${escapar(valor || "…")}</span>`;
        }));
    return `<div class="tabela-envolucro"><table class="tabela">
      <thead><tr>${n.colunas.map((c) => `<th>${escapar(c.rotulo)}</th>`).join("")}</tr></thead>
      <tbody>${linhas.map((li) => `<tr>${li.map((v) => `<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      <p class="ajuda">${n.amostra ? `Primeiras linhas da sua planilha, de ${plural(n.total, "linha", "linhas")}.` : "Dados de exemplo, só para você ver como fica."}</p>`;
  }

  function desenharCampos() {
    const n = s.nova;
    const sugestoes = (n.sugestoes || []).filter((c) => !jaTem(c.rotulo));
    raiz().innerHTML = `
      <button type="button" class="link bs-voltar" data-bs="inicio">← Minhas bases</button>
      <div class="bs-jornada">
        <div class="card bs-conversa">
          ${n.arquivo
            ? `<h2>Confira o que encontrei na planilha</h2>
               <p class="subtitulo">Ajuste nomes e tipos, ou tire o que não precisa.</p>`
            : `<h2>O que você quer guardar de cada ${escapar(n.singular)}?</h2>
               <p class="subtitulo">Escreva tudo de uma vez, separado por vírgula.</p>`}
          <label class="bs-nome">Nome da tabela<input data-bs-campo="rotulo" value="${escapar(n.rotulo)}" maxlength="60" placeholder="Ex.: Clientes"></label>
          ${n.arquivo ? "" : `
          <form class="bs-entrada" data-bs-form="campos" autocomplete="off">
            <input name="frase" maxlength="2000" placeholder="Ex.: nome, endereço, telefone, CNPJ" aria-label="Informações que você quer guardar">
            <button class="botao-secundario" type="submit">Adicionar</button>
          </form>
          ${sugestoes.length ? `<div class="bs-sugestoes"><span>Sugestões:</span>
            ${sugestoes.map((c) => `<button type="button" class="chip-conjunto" data-bs="sugestao" data-valor="${escapar(c.rotulo)}">+ ${escapar(c.rotulo)}</button>`).join("")}
            ${sugestoes.length > 1 ? `<button type="button" class="link" data-bs="sugestao-todas">Usar todas</button>` : ""}</div>` : ""}`}
          <ul class="bs-colunas">${n.colunas.map((c, i) => `
            <li>${icone(c.tipo)}
              <input value="${escapar(c.rotulo)}" data-bs-col="${i}" data-prop="rotulo" maxlength="60" aria-label="Nome da coluna">
              <select data-bs-col="${i}" data-prop="tipo" aria-label="Tipo de ${escapar(c.rotulo)}">${opcoesTipo(c.tipo)}</select>
              <button type="button" class="acao perigo" data-bs="tirar-coluna" data-valor="${i}" aria-label="Tirar ${escapar(c.rotulo)}">×</button>
              ${c.tipo === "lista" ? `<input class="bs-opcoes" value="${escapar((c.opcoes || []).join(", "))}" data-bs-col="${i}" data-prop="opcoes" placeholder="Opções separadas por vírgula" aria-label="Opções da lista">` : ""}
            </li>`).join("")}</ul>
          <div class="bs-fim">
            <button type="button" class="botao-primario" data-bs="criar" ${n.colunas.length ? "" : "disabled"}>${n.arquivo ? `Criar com ${plural(n.total, "linha", "linhas")}` : "Criar tabela"}</button>
          </div>
        </div>
        <div class="card bs-previa" aria-live="polite">${previa()}</div>
      </div>`;
    if (!n.arquivo) raiz().querySelector(".bs-entrada input")?.focus();
  }

  async function responderCampos(frase) {
    if (!frase.trim()) return;
    const lido = await tentar(() => post("/api/bases/entender-campos", { frase, assunto: s.nova.rotulo }));
    if (!lido) return;
    lido.colunas.filter((c) => !jaTem(c.rotulo)).forEach((c) => s.nova.colunas.push(c));
    desenharCampos();
  }

  async function criar() {
    const n = s.nova;
    const pendente = raiz().querySelector(".bs-entrada input")?.value.trim();
    if (pendente) await responderCampos(pendente);
    const colunas = n.colunas.map(({ rotulo, tipo, opcoes, origem }) => ({ rotulo, tipo, opcoes: tipo === "lista" ? opcoes : null, origem }));
    const criada = await tentar(() => post("/api/bases", { rotulo: n.rotulo, colunas, arquivo: n.arquivo }));
    if (!criada) return;
    s.nova = null;
    s.recemCriada = true;
    esquecerConexao();
    await abrirTabela(criada.nome);
  }

  /* A lista de tabelas/colunas sugerida nos fluxos fica em cache: mudou aqui, recarrega lá. */
  async function esquecerConexao() {
    estado.cacheBanco = {};
    if (!pode("credenciais.ver")) return;
    try {
      estado.credenciais = await api("/api/credenciais");
      renderizarListaCredenciais();
    } catch { /* a tela de credenciais recarrega sozinha */ }
  }

  /* ------------------------------------------------------------ tabela */

  async function abrirTabela(nome) {
    s.passo = "tabela";
    s.marcadas.clear();
    s.filtro = { busca: "", ordem: "", decrescente: false, conferir: false, pagina: 1 };
    s.atual = { nome };
    await recarregar();
  }

  async function recarregar() {
    const pedido = ++s.pedido;
    const dados = await tentar(() => api(`${url()}?${new URLSearchParams(s.filtro)}`));
    if (pedido !== s.pedido) return;
    if (!dados) {
      s.atual = null;
      s.passo = "inicio";
      return abrirView();
    }
    s.atual = dados;
    desenharTabela();
  }

  function desenharTabela() {
    const t = s.atual;
    const f = s.filtro;
    const gerir = podeGerir();
    const apagar = podeApagar();
    const teto = t.limites;
    const cheia = t.total >= teto.linhas;
    const foco = document.activeElement?.id === "bs-busca" ? document.activeElement.selectionStart : null;
    const cabeca = t.colunas.map((c) => `
      <th><button type="button" data-bs="coluna" data-valor="${escapar(c.nome)}" title="${escapar(s.tipos[c.tipo]?.nome || "")}">
        ${icone(c.tipo)}<span>${escapar(c.rotulo)}</span>${f.ordem === c.nome ? `<b>${f.decrescente ? "↓" : "↑"}</b>` : ""}</button></th>`).join("");
    const nova = gerir && !cheia && !f.busca && !f.conferir && f.pagina === 1 ? `
      <tr class="bs-linha-nova"><td class="bs-marca">+</td>${t.colunas.map((c, i) =>
        `<td tabindex="0" data-cel="nova" data-col="${escapar(c.nome)}">${i === 0 ? `<span class="bs-exemplo">Novo registro</span>` : ""}</td>`).join("")}<td></td></tr>` : "";
    const corpo = t.linhas.map((li) => `
      <tr class="${s.marcadas.has(li.id) ? "marcada" : ""}"><td class="bs-marca">${apagar ? `<input type="checkbox" data-bs-marca="${li.id}" ${s.marcadas.has(li.id) ? "checked" : ""} aria-label="Selecionar linha">` : ""}</td>
      ${t.colunas.map((c) => celulaTd(li, c)).join("")}<td></td></tr>`).join("");

    raiz().innerHTML = `
      <button type="button" class="link bs-voltar" data-bs="inicio">← Minhas bases</button>
      ${s.recemCriada ? faixaPronta(t) : ""}
      <div class="bs-titulo">
        <div><h2>${escapar(t.rotulo)} ${gerir ? `<button type="button" class="acao" data-bs="renomear">Renomear</button>` : ""}</h2>
          <p class="subtitulo">${teto.excel ? plural(t.total, "linha", "linhas") : `${t.total.toLocaleString("pt-BR")} de ${teto.linhas.toLocaleString("pt-BR")} registros`}${t.fluxos.length
            ? ` · usada em ${t.fluxos.map((x) => `<button type="button" class="link" data-bs="ir-fluxo" data-valor="${escapar(x.id)}">${escapar(x.nome)}</button>`).join(", ")}`
            : " · disponível nos fluxos pela conexão <b>" + escapar(t.credencial) + "</b>"}</p></div>
        <div class="bs-acoes">
          ${teto.excel ? `<a class="botao-secundario" href="${url("/excel")}" download>Baixar Excel</a>` : ""}
          ${gerir && teto.excel ? `<button type="button" class="botao-secundario" data-bs="importar">Importar planilha</button>` : ""}
          ${gerir ? `<button type="button" class="botao-secundario" data-bs="tratar">Arrumar dados</button>` : ""}
          ${gerir && pode("workflows.gerir") ? `<button type="button" class="botao-primario" data-bs="fluxo">⚡ Usar em um fluxo</button>` : ""}
        </div>
      </div>
      <div class="bs-corpo">
        <div class="card bs-grade">
          <div class="bs-barra">
            <input id="bs-busca" type="search" placeholder="Buscar em toda a tabela" value="${escapar(f.busca)}" aria-label="Buscar">
            ${t.conferir || f.conferir ? `<button type="button" class="chip-conjunto bs-conferir ${f.conferir ? "ativo" : ""}" data-bs="conferir">⚠ ${plural(t.conferir, "linha para conferir", "linhas para conferir")}</button>` : ""}
            ${s.marcadas.size ? `<button type="button" class="botao-perigo" data-bs="apagar-linhas">Apagar ${plural(s.marcadas.size, "linha", "linhas")}</button>` : ""}
          </div>
          <div class="tabela-envolucro bs-rolagem"><table class="tabela bs-tabela">
            <thead><tr><th class="bs-marca">${apagar && t.linhas.length ? `<input type="checkbox" data-bs-marca="todas" aria-label="Selecionar a página" ${t.linhas.every((li) => s.marcadas.has(li.id)) ? "checked" : ""}>` : ""}</th>
              ${cabeca}<th>${gerir ? `<button type="button" data-bs="nova-coluna" title="Nova coluna">+ Coluna</button>` : ""}</th></tr></thead>
            <tbody>${nova}${corpo}</tbody></table></div>
          ${!t.linhas.length ? `<p class="vazio">${f.busca || f.conferir ? "Nenhuma linha encontrada." : `Clique em “Novo registro” para digitar${teto.excel ? ", ou use Importar planilha" : ""}.`}</p>` : ""}
          ${t.paginas > 1 ? `<div class="bs-paginas"><button type="button" class="acao" data-bs="pagina" data-valor="${t.pagina - 1}" ${t.pagina <= 1 ? "disabled" : ""}>Anterior</button>
            <span>Página ${t.pagina} de ${t.paginas}</span>
            <button type="button" class="acao" data-bs="pagina" data-valor="${t.pagina + 1}" ${t.pagina >= t.paginas ? "disabled" : ""}>Próxima</button></div>` : ""}
        </div>
        <aside class="card bs-etapas"><h3>Histórico</h3>
          <p class="subtitulo">Mudanças em massa podem ser desfeitas.</p>
          <ol>${t.etapas.map((e) => `<li><b>${escapar(e.descricao)}</b><small>${quando(e.quando)}${e.autor ? ` · ${escapar(e.autor)}` : ""}</small>
            ${gerir ? `<button type="button" class="link" data-bs="voltar" data-valor="${e.id}">Desfazer até aqui</button>` : ""}</li>`).join("") || `<li class="bs-suave">Nada por enquanto.</li>`}</ol>
          ${apagar ? `<button type="button" class="link bs-apagar" data-bs="apagar-tabela">Apagar esta tabela</button>` : ""}
        </aside>
      </div>`;
    if (foco !== null) {
      const busca = document.getElementById("bs-busca");
      busca.focus();
      busca.setSelectionRange(foco, foco);
    }
  }

  function celulaTd(linha, c) {
    const aviso = linha.avisos[c.nome];
    const numero = c.tipo === "numero" || c.tipo === "dinheiro" ? " num" : "";
    return `<td tabindex="${podeGerir() ? 0 : -1}" class="bs-cel${numero}${aviso ? " aviso" : ""}" data-cel="${linha.id}" data-col="${escapar(c.nome)}" ${aviso ? `title="Confira: ${escapar(aviso)}"` : ""}>${celulaHtml(c, linha.valores[c.nome])}</td>`;
  }

  const faixaPronta = (t) => `
    <div class="bs-pronta" role="status">
      <div><strong>Pronto! ${escapar(t.rotulo)} já é uma fonte de dados.</strong>
        <span>Ela aparece nos fluxos e nos modelos na conexão “${escapar(t.credencial)}”.</span></div>
      <button type="button" class="acao" data-bs="fechar-faixa">Entendi</button>
    </div>`;

  /* ------------------------------------------------------------ edição na célula */

  let salvando = null; // promessa da célula em gravação; devolve o id se criou uma linha

  async function editar(td) {
    if (!td || td.querySelector(".bs-editor") || !podeGerir()) return;
    if (salvando) {
      // a gravação pode redesenhar a tabela: espera e reencontra a célula. Se a linha nova
      // acabou de ser criada, o clique na coluna ao lado continua nela, não cria outra.
      const { cel, col } = td.dataset;
      const criada = await salvando;
      td = raiz().querySelector(`td[data-cel="${cel === "nova" && criada ? criada : cel}"][data-col="${CSS.escape(col)}"]`);
      if (!td || td.querySelector(".bs-editor")) return;
    }
    const coluna = s.atual.colunas.find((c) => c.nome === td.dataset.col);
    const nova = td.dataset.cel === "nova";
    const linha = nova ? null : s.atual.linhas.find((li) => String(li.id) === td.dataset.cel);
    const valor = linha ? linha.valores[coluna.nome] : null;
    const largura = td.offsetWidth;
    let campo;
    const opcoes = coluna.tipo === "lista" ? coluna.opcoes || [] : coluna.tipo === "sim_nao" ? ["sim", "não"] : null;
    if (opcoes) {
      campo = document.createElement("select");
      const todas = ["", ...opcoes];
      if (valor && !todas.includes(valor)) todas.push(valor);
      campo.innerHTML = todas.map((o) => `<option ${o === (valor || "") ? "selected" : ""}>${escapar(o)}</option>`).join("");
    } else {
      campo = document.createElement("input");
      const iso = /^\d{4}-\d{2}-\d{2}$/.test(valor || "");
      if (coluna.tipo === "data" && (!valor || iso)) campo.type = "date";
      campo.value = campo.type === "date" ? valor || "" : typeof valor === "number" ? String(valor).replace(".", ",") : valor ?? "";
    }
    campo.className = "bs-editor";
    campo.setAttribute("aria-label", coluna.rotulo);
    td.style.minWidth = `${largura}px`;
    td.replaceChildren(campo);
    campo.focus();
    campo.select?.();
    const original = campo.value;
    let acabou = false;

    const sair = (salvar, mover) => {
      if (acabou) return;
      acabou = true;
      const tarefa = gravar(salvar).finally(() => { if (salvando === tarefa) salvando = null; });
      salvando = tarefa;
      if (mover) tarefa.then((criada) => focar(criada || td.dataset.cel, coluna.nome, mover));
    };
    const gravar = async (salvar) => {
      const novo = campo.value;
      const mudou = salvar && novo !== original;
      td.innerHTML = celulaHtml(coluna, valor);
      let criada = null;
      if (mudou) {
        const feito = await tentar(() => (nova
          ? post(url("/linhas"), { valores: { [coluna.nome]: novo } })
          : post(url(`/linhas/${linha.id}`), { valores: { [coluna.nome]: novo } }, "PUT")));
        if (feito && nova) {
          criada = String(feito.id);
          await recarregar();
        } else if (feito) {
          const aviso = feito.avisos[coluna.nome];
          const antes = Object.keys(linha.avisos).length > 0;
          linha.valores[coluna.nome] = feito.valores[coluna.nome];
          if (aviso) linha.avisos[coluna.nome] = aviso;
          else delete linha.avisos[coluna.nome];
          if (antes !== Object.keys(linha.avisos).length > 0) await recarregar();
          else td.outerHTML = celulaTd(linha, coluna);
        }
      } else if (nova) {
        desenharTabela();
      }
      return criada;
    };
    campo.addEventListener("blur", () => sair(true));
    campo.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.stopPropagation(); sair(false, "aqui"); }
      if (e.key === "Enter") { e.preventDefault(); sair(true, nova ? "aqui" : "baixo"); }
      if (e.key === "Tab") { e.preventDefault(); sair(true, e.shiftKey ? "esquerda" : "direita"); }
    });
  }

  function focar(id, coluna, direcao) {
    const td = raiz().querySelector(`td[data-cel="${id}"][data-col="${CSS.escape(coluna)}"]`);
    if (!td) return;
    const posicao = [...td.parentElement.children].indexOf(td);
    const alvo = { aqui: td, direita: td.nextElementSibling, esquerda: td.previousElementSibling, baixo: td.parentElement.nextElementSibling?.children[posicao] }[direcao];
    if (!alvo?.dataset.cel) return td.focus();
    alvo.focus();
    if (direcao === "direita" || direcao === "esquerda") editar(alvo);
  }

  /* ------------------------------------------------------------ janelas */

  function abrirJanela(titulo, texto, corpo, botao) {
    const d = janela();
    d.innerHTML = `<div class="modal-topo"><div><h2>${escapar(titulo)}</h2><p>${escapar(texto)}</p></div>
      <button type="button" data-bs="fechar" aria-label="Fechar">×</button></div>
      <form class="formulario bs-form" data-bs-form="janela">${corpo}
        ${botao ? `<div class="modal-acoes"><button type="button" class="botao-secundario" data-bs="fechar">Cancelar</button>
        <button type="submit" class="botao-primario">${escapar(botao)}</button></div>` : ""}</form>`;
    if (!d.open) d.showModal();
    return d.querySelector("form");
  }
  const fechar = () => janela().close();
  let aoEnviar = null;

  function janelaRenomear() {
    const form = abrirJanela("Renomear tabela", "Muda só o nome na tela. Os fluxos continuam funcionando.",
      `<label>Nome<input name="rotulo" value="${escapar(s.atual.rotulo)}" maxlength="60" required></label>`, "Salvar");
    aoEnviar = () => post(url(), { rotulo: form.rotulo.value }, "PATCH");
  }

  function camposColuna(c) {
    return `<label>Nome<input name="rotulo" value="${escapar(c?.rotulo || "")}" maxlength="60" required></label>
      <label>Tipo<select name="tipo">${c ? "" : `<option value="">Descobrir pelo nome</option>`}${opcoesTipo(c?.tipo)}</select></label>
      <label class="bs-so-lista">Opções da lista, separadas por vírgula<input name="opcoes" value="${escapar((c?.opcoes || []).join(", "))}" placeholder="Em aberto, Pago"></label>`;
  }
  function ligarTipo(form) {
    const ver = () => form.querySelector(".bs-so-lista").classList.toggle("oculto", form.tipo.value !== "lista");
    form.tipo.addEventListener("change", ver);
    ver();
  }
  const listaOpcoes = (texto) => texto.split(",").map((o) => o.trim()).filter(Boolean);

  function janelaColuna(nome) {
    const c = s.atual.colunas.find((x) => x.nome === nome);
    const form = abrirJanela(c.rotulo, `Nome usado nos fluxos: ${c.nome}`, `
      <div class="bs-botoes"><button type="button" class="botao-secundario" data-bs="ordenar" data-valor="${escapar(nome)}">↑ Ordenar</button>
        <button type="button" class="botao-secundario" data-bs="ordenar" data-valor="${escapar(nome)}" data-desc="1">↓ Ordenar ao contrário</button>
        ${podeGerir() ? `<button type="button" class="botao-secundario" data-bs="tratar" data-valor="${escapar(nome)}">Arrumar dados</button>` : ""}
        ${podeApagar() ? `<button type="button" class="botao-perigo" data-bs="apagar-coluna" data-valor="${escapar(nome)}">Apagar coluna</button>` : ""}</div>
      ${podeGerir() ? camposColuna(c) : ""}`, podeGerir() ? "Salvar" : "");
    if (!podeGerir()) return;
    ligarTipo(form);
    aoEnviar = async () => {
      const opcoes = form.tipo.value === "lista" ? listaOpcoes(form.opcoes.value) : [];
      await post(url(`/colunas/${encodeURIComponent(nome)}`), {
        rotulo: form.rotulo.value, tipo: form.tipo.value,
        opcoes: opcoes.length && opcoes.join() !== (c.opcoes || []).join() ? opcoes : null,
      }, "PATCH");
      esquecerConexao();
    };
  }

  function janelaNovaColuna() {
    const form = abrirJanela("Nova coluna", "Mais uma informação para guardar.", camposColuna(null), "Adicionar");
    ligarTipo(form);
    form.rotulo.focus();
    aoEnviar = async () => {
      await post(url("/colunas"), { rotulo: form.rotulo.value, tipo: form.tipo.value || null, opcoes: listaOpcoes(form.opcoes.value).length ? listaOpcoes(form.opcoes.value) : null });
      esquecerConexao();
    };
  }

  const TRATAMENTOS = [
    ["duplicados", "Tirar repetidos", "Fica o registro mais antigo, completado com o que só o repetido tinha."],
    ["espacos", "Tirar espaços sobrando", "No começo, no fim e os duplos no meio."],
    ["maiusculas", "Maiúsculas e minúsculas", "MARIA DA SILVA vira Maria da Silva."],
    ["substituir", "Trocar um texto por outro", "Em todas as linhas de uma vez."],
    ["preencher", "Preencher vazios", "Coloca um valor onde não tem nada."],
    ["separar", "Separar uma coluna em duas", "Nome completo vira nome e sobrenome."],
    ["juntar", "Juntar colunas", "Rua e número viram endereço."],
    ["vazias", "Apagar linhas vazias", "As que não têm nenhuma informação."],
  ];

  function janelaTratar(coluna = "") {
    aoEnviar = null;
    const form = abrirJanela("Arrumar dados", "Você vê o resultado antes de aplicar, e dá para desfazer.", `
      <label>O que fazer<select name="acao">${TRATAMENTOS.filter(([id]) => podeApagar() || !["duplicados", "vazias"].includes(id)).map(([id, nome]) => `<option value="${id}">${nome}</option>`).join("")}</select></label>
      <p class="ajuda" id="bs-tr-ajuda"></p>
      <fieldset class="bs-quais"><legend id="bs-tr-legenda"></legend>${s.atual.colunas.map((c) => `
        <label class="campo-check"><input type="checkbox" name="coluna" value="${escapar(c.nome)}" ${c.nome === coluna ? "checked" : ""}>${escapar(c.rotulo)}</label>`).join("")}</fieldset>
      <div id="bs-tr-opcoes"></div><div id="bs-tr-previa" class="bs-tr-previa" aria-live="polite"></div>`, "Aplicar");
    const marcar = () => [...form.querySelectorAll("[name=coluna]:checked")].map((x) => x.value);
    const opcoes = () => Object.fromEntries([...form.querySelectorAll("[data-op]")].map((x) => [x.dataset.op, x.value]));
    const botao = form.querySelector("[type=submit]");
    let espera = null;
    let numero = 0;
    const verPrevia = () => {
      window.clearTimeout(espera);
      botao.disabled = true;
      const meu = ++numero;
      espera = window.setTimeout(async () => {
        const caixa = document.getElementById("bs-tr-previa");
        if (!caixa) return;
        if (form.acao.value !== "vazias" && !marcar().length) { caixa.innerHTML = ""; return; }
        try {
          const r = await post(url("/tratar"), { acao: form.acao.value, colunas: marcar(), opcoes: opcoes() });
          if (meu !== numero) return;
          const sai = ["duplicados", "vazias"].includes(form.acao.value);
          botao.disabled = !r.mudam;
          caixa.innerHTML = r.mudam
            ? `<strong>${sai ? plural(r.mudam, "linha sai", "linhas saem") : plural(r.mudam, "linha muda", "linhas mudam")}</strong>
               <ul>${r.exemplos.map((e) => `<li><s>${escapar(e.antes ?? "(vazio)")}</s>${e.depois === null && sai ? "" : ` → <b>${escapar(e.depois ?? "(vazio)")}</b>`}</li>`).join("")}</ul>`
            : `<span class="bs-suave">Nada para mudar.</span>`;
        } catch (erro) {
          if (meu === numero) caixa.innerHTML = `<span class="bs-suave">${escapar(erro.message)}</span>`;
        }
      }, 250);
    };
    const montar = () => {
      const acao = form.acao.value;
      document.getElementById("bs-tr-ajuda").textContent = TRATAMENTOS.find(([id]) => id === acao)[2];
      document.getElementById("bs-tr-legenda").textContent = acao === "duplicados" ? "É repetido quando tiver igual" : "Em quais colunas";
      form.querySelector(".bs-quais").classList.toggle("oculto", acao === "vazias");
      document.getElementById("bs-tr-opcoes").innerHTML = {
        maiusculas: `<label>Como deixar<select data-op="modo"><option value="nome">Maria da Silva</option><option value="tudo">MARIA DA SILVA</option><option value="nada">maria da silva</option></select></label>`,
        substituir: `<div class="bs-dupla"><label>Trocar<input data-op="de"></label><label>Por<input data-op="para"></label></div>`,
        preencher: `<label>Valor<input data-op="valor"></label>`,
        separar: `<div class="bs-dupla"><label>Onde separar<select data-op="separador"><option value=" ">No primeiro espaço</option><option value=",">Na vírgula</option><option value="-">No traço</option><option value="/">Na barra</option></select></label><label>Nome da nova coluna<input data-op="rotulo" placeholder="Sobrenome"></label></div>`,
        juntar: `<div class="bs-dupla"><label>Entre elas<select data-op="separador"><option value=" ">Espaço</option><option value=", ">Vírgula</option><option value=" - ">Traço</option></select></label><label>Nome da nova coluna<input data-op="rotulo" placeholder="Endereço completo"></label></div>`,
      }[acao] || "";
      verPrevia();
    };
    form.addEventListener("change", (e) => {
      if (e.target.name === "acao") return montar();
      if (e.target.name === "coluna" && form.acao.value === "separar" && e.target.checked) {
        form.querySelectorAll("[name=coluna]").forEach((x) => { x.checked = x === e.target; });
      }
      verPrevia();
    });
    form.addEventListener("input", (e) => { if (e.target.dataset.op) verPrevia(); });
    montar();
    aoEnviar = async () => {
      const r = await post(url("/tratar"), { acao: form.acao.value, colunas: marcar(), opcoes: opcoes(), aplicar: true });
      esquecerConexao();
      toast(`${r.descricao}. Para voltar atrás, use o Histórico.`);
    };
  }

  function janelaFluxo() {
    const datas = s.atual.colunas.filter((c) => c.tipo === "data");
    const um = escapar(s.atual.singular);
    const form = abrirJanela("Usar em um fluxo", "A conexão já vai pronta. Depois é só escolher o que o fluxo faz.", `
      <fieldset class="bs-quando"><legend>Quando o fluxo deve rodar?</legend>
        <label><input type="radio" name="quando" value="novo" checked><span><b>Quando entrar um registro novo</b>Cada ${um} que você cadastrar.</span></label>
        <label><input type="radio" name="quando" value="mudou"><span><b>Quando um registro mudar</b>Qualquer alteração em um ${um} já salvo.</span></label>
        ${datas.length ? `<label><input type="radio" name="quando" value="prazo"><span><b>Quando uma data estiver chegando</b>
          <span class="bs-prazo"><input type="number" name="dias" value="3" min="0" max="365" aria-label="Dias antes"> dias antes de <select name="coluna" aria-label="Data">${datas.map((c) => `<option value="${escapar(c.nome)}">${escapar(c.rotulo)}</option>`).join("")}</select></span></span></label>` : ""}
      </fieldset>
      <p class="ajuda">Prefere um fluxo já montado? Em Modelos, escolha a conexão “${escapar(s.atual.credencial)}”. <button type="button" class="link" data-bs="modelos">Ver modelos</button></p>`, "Criar fluxo");
    form.querySelectorAll(".bs-prazo input, .bs-prazo select").forEach((x) => x.addEventListener("focus", () => { form.quando.value = "prazo"; }));
    aoEnviar = async () => {
      const fluxo = await post(url("/fluxo"), { quando: form.quando.value, coluna: form.coluna?.value, dias: Number(form.dias?.value || 3) });
      estado.workflows.unshift(fluxo);
      fechar();
      trocarView("fluxos"); // antes de carregar: o editor mede os blocos para desenhar as ligações
      await carregarWorkflow(fluxo.id);
      toast("Fluxo criado e pausado. Troque o segundo bloco pela ação que você quer e clique em Ativar.");
      return "saiu";
    };
  }

  function janelaImportar(novaTabela) {
    const t = novaTabela ? null : s.atual;
    const form = abrirJanela(novaTabela ? "Começar por uma planilha" : `Importar para ${t.rotulo}`,
      novaTabela ? "A Capivara lê as colunas e monta a tabela para você conferir." : "As colunas são casadas pelo nome. As que não existirem são criadas.", `
      <label class="bs-solta"><input type="file" accept=".xlsx,.xlsm,.csv,.txt,.tsv"><b>Escolha ou arraste uma planilha</b><span>.xlsx ou .csv, até 10 MB</span></label>
      <label>Ou copie do Excel e cole aqui<textarea name="colado" rows="4" placeholder="Com a linha dos títulos"></textarea></label>
      ${t && t.total ? `<label>Se o registro já existir<select name="chave"><option value="">Adicionar mesmo assim</option>
        ${t.colunas.map((c) => `<option value="${escapar(c.nome)}" ${c.tipo === "documento" ? "selected" : ""}>Atualizar quem tiver o mesmo ${escapar(c.rotulo)}</option>`).join("")}</select></label>` : ""}`,
      novaTabela ? "Continuar" : "Importar");
    const solta = form.querySelector(".bs-solta");
    const campo = form.querySelector("[type=file]");
    const mostrarNome = () => { if (campo.files[0]) solta.querySelector("b").textContent = campo.files[0].name; };
    campo.addEventListener("change", mostrarNome);
    ["dragover", "dragleave", "drop"].forEach((tipo) => solta.addEventListener(tipo, (e) => {
      e.preventDefault();
      solta.classList.toggle("sobre", tipo === "dragover");
      if (tipo === "drop" && e.dataTransfer.files.length) { campo.files = e.dataTransfer.files; mostrarNome(); }
    }));
    aoEnviar = async () => {
      const arquivo = campo.files[0]
        ? { nome: campo.files[0].name, base64: await emBase64(campo.files[0]) }
        : form.colado.value.trim() ? { nome: "colado.tsv", base64: await emBase64(new Blob([form.colado.value])) } : null;
      if (!arquivo) throw new Error("Escolha uma planilha ou cole os dados.");
      if (novaTabela) {
        const visto = await post("/api/bases/espiar", arquivo);
        const nome = arquivo.nome === "colado.tsv" ? "" : arquivo.nome.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ");
        s.nova = { rotulo: nome, singular: "registro", sugestoes: [], arquivo, total: visto.total, amostra: visto.amostra, colunas: visto.colunas.map((c) => ({ ...c, chave: c.nome })) };
        s.passo = "campos";
        fechar();
        desenharCampos();
        return "saiu";
      }
      const r = await post(url("/importar"), { arquivo, chave: form.chave?.value || null });
      esquecerConexao();
      toast([`${plural(r.inseridas, "linha adicionada", "linhas adicionadas")}`, r.atualizadas ? plural(r.atualizadas, "atualizada", "atualizadas") : "", r.colunas_novas.length ? `colunas novas: ${r.colunas_novas.join(", ")}` : ""].filter(Boolean).join(" · "));
    };
  }

  const emBase64 = (blob) => new Promise((ok, falhou) => {
    const leitor = new FileReader();
    leitor.onload = () => ok(String(leitor.result).split(",", 2)[1] || "");
    leitor.onerror = () => falhou(new Error("Não consegui ler o arquivo."));
    leitor.readAsDataURL(blob);
  });

  /* ------------------------------------------------------------ cliques e envios */

  const ACOES = {
    inicio: () => { s.passo = "inicio"; s.atual = null; s.nova = null; s.recemCriada = false; abrirView(); },
    assunto: (v) => responderAssunto(v),
    "planilha-nova": () => janelaImportar(true),
    abrir: (v) => abrirTabela(v),
    copiar: () => tentar(async () => { s.copias = await post("/api/bases/copia"); desenharInicio(); toast("Cópia guardada."); }),
    sugestao: (v) => { s.nova.colunas.push(s.nova.sugestoes.find((c) => c.rotulo === v)); desenharCampos(); },
    "sugestao-todas": () => { s.nova.sugestoes.filter((c) => !jaTem(c.rotulo)).forEach((c) => s.nova.colunas.push(c)); desenharCampos(); },
    "tirar-coluna": (v) => { s.nova.colunas.splice(Number(v), 1); desenharCampos(); },
    criar,
    "fechar-faixa": () => { s.recemCriada = false; desenharTabela(); },
    fechar,
    renomear: janelaRenomear,
    coluna: (v) => janelaColuna(v),
    "nova-coluna": janelaNovaColuna,
    tratar: (v) => janelaTratar(v),
    importar: () => janelaImportar(false),
    fluxo: janelaFluxo,
    modelos: () => { fechar(); trocarView("modelos"); },
    "ir-fluxo": (v) => { trocarView("fluxos"); carregarWorkflow(v); },
    conferir: () => { s.filtro.conferir = !s.filtro.conferir; s.filtro.pagina = 1; recarregar(); },
    pagina: (v) => { s.filtro.pagina = Number(v); recarregar(); },
    ordenar: (v, botao) => { Object.assign(s.filtro, { ordem: v, decrescente: Boolean(botao.dataset.desc), pagina: 1 }); fechar(); recarregar(); },
    voltar: async (v) => {
      if (!window.confirm("A tabela volta a ser como era antes desta mudança. O que foi digitado depois dela também volta atrás. Continuar?")) return;
      if (await tentar(() => post(url(`/etapas/${v}/voltar`)))) { s.marcadas.clear(); esquecerConexao(); await recarregar(); toast("Pronto, voltou."); }
    },
    "apagar-linhas": async () => {
      const ids = [...s.marcadas];
      if (!window.confirm(`Apagar ${plural(ids.length, "linha", "linhas")}? Dá para desfazer pelo Histórico.`)) return;
      if (await tentar(() => post(url("/linhas/apagar"), { ids }))) { s.marcadas.clear(); recarregar(); }
    },
    "apagar-coluna": async (v) => {
      const c = s.atual.colunas.find((x) => x.nome === v);
      const uso = s.atual.fluxos.length ? ` Esta tabela é usada em: ${s.atual.fluxos.map((x) => x.nome).join(", ")}.` : "";
      if (!window.confirm(`Apagar a coluna ${c.rotulo}?${uso} Dá para desfazer pelo Histórico.`)) return;
      if (await tentar(() => post(url(`/colunas/${encodeURIComponent(v)}`), {}, "DELETE"))) {
        if (s.filtro.ordem === v) s.filtro.ordem = "";
        fechar(); esquecerConexao(); recarregar();
      }
    },
    "apagar-tabela": async () => {
      const uso = s.atual.fluxos.length ? ` Estes fluxos vão parar de funcionar: ${s.atual.fluxos.map((x) => x.nome).join(", ")}.` : "";
      if (!window.confirm(`Apagar a tabela ${s.atual.rotulo} com ${plural(s.atual.total, "linha", "linhas")}?${uso} Uma cópia de segurança é guardada antes.`)) return;
      if (await tentar(() => post(url(), {}, "DELETE"))) { esquecerConexao(); toast("Tabela apagada."); ACOES.inicio(); }
    },
  };

  function aoClicar(e) {
    const botao = e.target.closest("[data-bs]");
    if (botao) return ACOES[botao.dataset.bs]?.(botao.dataset.valor, botao);
    const td = e.target.closest("td[data-cel]");
    if (td && !e.target.closest(".bs-editor")) editar(td);
  }

  async function aoSubmeter(e) {
    const form = e.target.closest("[data-bs-form]");
    if (!form) return;
    e.preventDefault();
    if (form.dataset.bsForm === "assunto") return responderAssunto(form.frase.value);
    if (form.dataset.bsForm === "campos") return responderCampos(form.frase.value);
    const botao = form.querySelector("[type=submit]");
    if (!aoEnviar || botao?.disabled) return;
    botao.disabled = true;
    try {
      const resultado = await aoEnviar();
      if (janela().open) fechar();
      if (resultado !== "saiu") await recarregar();
    } catch (erro) {
      toast(erro.message, "erro");
    } finally {
      botao.disabled = false;
    }
  }

  function aoMudar(e) {
    const marca = e.target.dataset?.bsMarca;
    if (marca) {
      const ids = marca === "todas" ? s.atual.linhas.map((li) => li.id) : [Number(marca)];
      ids.forEach((id) => (e.target.checked ? s.marcadas.add(id) : s.marcadas.delete(id)));
      return desenharTabela();
    }
    if (e.target.dataset?.bsCampo === "rotulo") s.nova.rotulo = e.target.value;
    if (e.target.dataset?.bsCol === undefined) return;
    const c = s.nova.colunas[Number(e.target.dataset.bsCol)];
    const { prop } = e.target.dataset;
    c[prop] = prop === "opcoes" ? listaOpcoes(e.target.value) : e.target.value;
    if (prop === "tipo" && c.tipo === "lista" && !c.opcoes?.length) c.opcoes = ["Opção 1", "Opção 2"];
    desenharCampos();
  }

  document.addEventListener("DOMContentLoaded", () => {
    let espera = null;
    for (const alvo of [raiz(), janela()]) {
      alvo.addEventListener("click", aoClicar);
      alvo.addEventListener("submit", aoSubmeter);
    }
    raiz().addEventListener("change", aoMudar);
    raiz().addEventListener("input", (e) => {
      // digitado e não confirmado também vale ao clicar em Criar
      if (e.target.dataset.bsCampo === "rotulo") s.nova.rotulo = e.target.value;
      if (e.target.id !== "bs-busca") return;
      window.clearTimeout(espera);
      espera = window.setTimeout(() => { s.filtro.busca = e.target.value; s.filtro.pagina = 1; recarregar(); }, 250);
    });
    raiz().addEventListener("keydown", (e) => {
      if (e.target.matches("td[data-cel]") && (e.key === "Enter" || e.key === "F2")) { e.preventDefault(); editar(e.target); }
    });
  });

  return { abrirView };
})();
