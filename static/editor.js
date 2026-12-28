// Edição de Justificativa e Responsavel na tabela, como no Excel. Cada alteração vai para o servidor na hora.
(() => {
  const dadosEl = document.getElementById("edicao-dados");
  const tabela = document.querySelector("table.editavel");
  if (!dadosEl || !tabela) return;
  const cfg = JSON.parse(dadosEl.textContent);
  const $ = (id) => document.getElementById(id);
  const grade = tabela.closest(".rolagem"), corpo = tabela.tBodies[0];
  const COLS = ["Justificativa", "Responsavel"];
  const estado = $("estado"), botaoDesfazer = $("desfazer"), procura = document.querySelector(".tabela-cartao .filtro");
  grade.tabIndex = 0;

  // ------------------------------------------------ salvar
  const linhaDe = new Map([...corpo.rows].map((tr) => [Number(tr.dataset.i), tr]));
  const celula = (tr, c) => tr.querySelector(`td.ed[data-col="${COLS[c]}"]`);
  let fila = Promise.resolve(), pendentes = 0;
  const soma = (id, n) => { const e = $(id); if (e) e.textContent = (Number(e.textContent.replace(/\./g, "")) + n).toLocaleString("pt-BR"); };
  const diz = (texto, falhou = false) => { estado.textContent = texto; estado.classList.toggle("falhou", falhou); };

  // manda um pedido por vez, na ordem; volta() desfaz na tela se o servidor recusar
  const manda = (url, pedido, volta) => {
    pendentes++;
    diz("Salvando…");
    fila = fila.then(async () => {
      try {
        const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ planilha: cfg.planilha, aba: cfg.aba, ...pedido }) });
        const j = await r.json().catch(() => ({ erro: `o servidor respondeu ${r.status}` }));
        if (!r.ok) throw new Error(j.erro);
        pendentes--;
        const fora = j.celulas.some((c) => c.aba !== cfg.aba || !linhaDe.has(c.i));
        if (fora && !pendentes) return location.reload();   // mudou linha que não está na tela
        j.celulas.forEach((c) => {
          if (c.aba !== cfg.aba || !linhaDe.has(c.i)) return;
          const td = celula(linhaDe.get(c.i), COLS.indexOf(c.col));
          td.classList.toggle("editada", c.editada);
          if (!pendentes && !td.querySelector("input")) td.textContent = c.valor;
        });
        if (j.extras) mostraExtras(j);
        soma("n-sem", j.sem); soma("n-com", -j.sem);
        botaoDesfazer.disabled = !j.desfazer;
        if (!pendentes) diz(`Salvo · ${j.alteradas} ${j.alteradas === 1 ? "célula alterada" : "células alteradas"}`);
      } catch (e) {
        pendentes--;
        volta?.();
        diz(`Não salvou: ${e.message === "Failed to fetch" ? "o app não respondeu" : e.message}`, true);
      }
    });
  };
  addEventListener("beforeunload", (ev) => { if (pendentes) ev.preventDefault(); });

  // justificativas fora das regras: a lista de sugestões e as etiquetas com o × para remover
  const mostraExtras = ({ extras, opcoes }) => {
    $("extras-n").textContent = extras.length;
    $("extras").replaceChildren(...extras.map((texto) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "etiqueta"; b.title = "Remover da lista";
      b.append(texto, Object.assign(document.createElement("b"), { textContent: "×" }));
      b.addEventListener("click", () => mudaExtras({ remover: texto }));
      return b;
    }));
    if (opcoes) $("op-Justificativa").replaceChildren(...opcoes.map((v) => Object.assign(document.createElement("option"), { value: v })));
  };
  const mudaExtras = async (pedido) => {
    try {
      const r = await fetch(cfg.justificativas, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ planilha: cfg.planilha, ...pedido }) });
      const j = await r.json().catch(() => ({ erro: `o servidor respondeu ${r.status}` }));
      if (!r.ok) throw new Error(j.erro);
      mostraExtras(j);
      if (pedido.adicionar) $("extra-nova").value = "";
      diz(pedido.adicionar ? "Justificativa adicionada à lista" : "Justificativa removida da lista");
    } catch (e) { diz(`Não mudei a lista: ${e.message}`, true); }
  };
  const adiciona = () => { const v = $("extra-nova").value.trim(); if (v) mudaExtras({ adicionar: v }); };
  $("extra-adicionar").addEventListener("click", adiciona);
  $("extra-nova").addEventListener("keydown", (ev) => { if (ev.key === "Enter") adiciona(); });
  mostraExtras({ extras: cfg.extras });

  // [[tr, coluna, valor]] como uma alteração só
  const altera = (lista) => {
    const mudam = lista.map(([tr, c, v]) => [tr, c, v.split(/\s+/).filter(Boolean).join(" ").slice(0, cfg.maximo), celula(tr, c).textContent])
      .filter(([, , novo, antes]) => novo !== antes);
    if (!mudam.length) return;
    mudam.forEach(([tr, c, novo]) => { celula(tr, c).textContent = novo; });
    manda(cfg.editar, { celulas: mudam.map(([tr, c, novo]) => ({ i: Number(tr.dataset.i), col: COLS[c], valor: novo })) },
      () => mudam.forEach(([tr, c, novo, antes]) => { const td = celula(tr, c); if (td.textContent === novo) td.textContent = antes; }));
  };
  const desfaz = () => { if (!botaoDesfazer.disabled || pendentes) manda(cfg.desfazer, {}); };
  botaoDesfazer.addEventListener("click", desfaz);

  // ------------------------------------------------ seleção
  let ativa = null, ancora = null, pintadas = [], editor = null, arrastando = false;
  const visiveis = () => [...corpo.rows].filter((tr) => tr.style.display !== "none");
  const faixa = () => {   // linhas e colunas selecionadas, na ordem da tela
    const v = visiveis(), a = v.indexOf(ancora.tr), b = v.indexOf(ativa.tr);
    if (b < 0) return { linhas: [], cols: [] };
    const de = a < 0 ? b : Math.min(a, b), ate = a < 0 ? b : Math.max(a, b);
    const c0 = Math.min(ancora.c, ativa.c), c1 = Math.max(ancora.c, ativa.c);
    return { linhas: v.slice(de, ate + 1), cols: c0 === c1 ? [c0] : [0, 1] };
  };
  const pinta = () => {
    pintadas.forEach((td) => td.classList.remove("selecionada", "ativa"));
    pintadas = [];
    if (!ativa) return;
    const { linhas, cols } = faixa();
    linhas.forEach((tr) => cols.forEach((c) => { const td = celula(tr, c); td.classList.add("selecionada"); pintadas.push(td); }));
    const td = celula(ativa.tr, ativa.c);
    td.classList.add("ativa"); pintadas.push(td);
  };
  const vai = (tr, c, estende = false) => {
    ativa = { tr, c };
    if (!estende || !ancora) ancora = ativa;
    pinta();
    const td = celula(tr, c), topo = tabela.tHead.offsetHeight, r = td.getBoundingClientRect(), g = grade.getBoundingClientRect();
    if (r.top < g.top + topo) grade.scrollTop -= g.top + topo - r.top;
    else if (r.bottom > g.bottom) grade.scrollTop += r.bottom - g.bottom + 4;
  };
  const anda = (dl, dc, estende) => {
    const v = visiveis(), n = v.indexOf(ativa.tr);
    if (n < 0) return;
    vai(v[Math.max(0, Math.min(v.length - 1, n + dl))], Math.max(0, Math.min(1, ativa.c + dc)), estende);
  };

  // ------------------------------------------------ digitar na célula
  const fecha = (salva) => {
    if (!editor) return;
    const { input, tr, c, antes } = editor;
    editor = null;   // antes de tirar o campo: a saída dele dispara blur
    const valor = input.value;
    celula(tr, c).textContent = antes;
    if (salva) altera([[tr, c, valor]]);
  };
  const edita = (inicio) => {
    const { tr, c } = ativa, td = celula(tr, c), antes = td.textContent, input = document.createElement("input");
    input.value = inicio ?? antes;
    input.maxLength = cfg.maximo;
    input.setAttribute("list", `op-${COLS[c]}`);
    editor = { input, tr, c, antes };
    td.append(input);
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
    input.addEventListener("blur", () => fecha(true));
    input.addEventListener("keydown", (ev) => {
      ev.stopPropagation();
      if (!["Enter", "Tab", "Escape"].includes(ev.key) || ev.isComposing) return;
      ev.preventDefault();
      fecha(ev.key !== "Escape");
      grade.focus({ preventScroll: true });
      if (ev.key === "Enter") anda(ev.shiftKey ? -1 : 1, 0);
      if (ev.key === "Tab") anda(0, ev.shiftKey ? -1 : 1);
    });
  };

  corpo.addEventListener("mousedown", (ev) => {
    const td = ev.target.closest("td.ed");
    if (!td || ev.button || ev.target.tagName === "INPUT") return;
    ev.preventDefault();
    fecha(true);
    grade.focus({ preventScroll: true });
    vai(td.parentElement, COLS.indexOf(td.dataset.col), ev.shiftKey);
    arrastando = true;
  });
  corpo.addEventListener("mouseover", (ev) => {
    const td = arrastando && ev.target.closest("td.ed");
    if (td) vai(td.parentElement, COLS.indexOf(td.dataset.col), true);
  });
  addEventListener("mouseup", () => { arrastando = false; });
  corpo.addEventListener("dblclick", (ev) => { if (ev.target.closest("td.ed") && ativa && !editor) edita(); });

  const preenche = (valor) => { const { linhas, cols } = faixa(); altera(linhas.flatMap((tr) => cols.map((c) => [tr, c, valor]))); };
  grade.addEventListener("keydown", (ev) => {
    if (ev.target !== grade) return;
    const ctrl = ev.ctrlKey || ev.metaKey, k = ev.key;
    if (ctrl && k.toLowerCase() === "z") { ev.preventDefault(); return desfaz(); }
    if (!ativa || ev.altKey) return;
    const setas = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1], PageUp: [-20, 0], PageDown: [20, 0] };
    if (setas[k]) { ev.preventDefault(); const [l, c] = setas[k]; return anda(ctrl && l ? l * 1e6 : l, c, ev.shiftKey); }
    if (ctrl && k.toLowerCase() === "d") {
      ev.preventDefault();
      const { linhas, cols } = faixa();
      return altera(linhas.slice(1).flatMap((tr) => cols.map((c) => [tr, c, celula(linhas[0], c).textContent])));
    }
    if (ctrl) return;
    if (k === "Enter" || k === "F2") { ev.preventDefault(); return edita(); }
    if (k === "Tab") {   // na ponta, o Tab sai da tabela
      if ((ev.shiftKey && ativa.c === 0) || (!ev.shiftKey && ativa.c === 1)) return;
      ev.preventDefault(); return anda(0, ev.shiftKey ? -1 : 1);
    }
    if (k === "Delete" || k === "Backspace") { ev.preventDefault(); return preenche(""); }
    if (k.length === 1) { ev.preventDefault(); edita(k); }
  });

  // ------------------------------------------------ copiar e colar (com o Excel também)
  const naGrade = () => document.activeElement === grade && ativa && !editor;
  document.addEventListener("copy", (ev) => {
    if (!naGrade()) return;
    ev.preventDefault();
    const { linhas, cols } = faixa();
    ev.clipboardData.setData("text/plain", linhas.map((tr) => cols.map((c) => celula(tr, c).textContent).join("\t")).join("\r\n"));
  });
  document.addEventListener("paste", (ev) => {
    if (!naGrade()) return;
    ev.preventDefault();
    const m = ev.clipboardData.getData("text/plain").replace(/\r/g, "").replace(/\n$/, "").split("\n").map((l) => l.split("\t"));
    if (m.length === 1 && m[0].length === 1) return preenche(m[0][0]);
    const { linhas, cols } = faixa(), v = visiveis(), l0 = v.indexOf(linhas[0]);
    const sobra = m.length > v.length - l0 || m.some((l) => l.length > 2 - cols[0]);
    if (sobra) return diz("Não colei: o que foi copiado não cabe a partir desta célula (só Justificativa e Responsavel)", true);
    altera(m.flatMap((l, i) => l.map((valor, j) => [v[l0 + i], cols[0] + j, valor])));
  });

  // ------------------------------------------------ marcar linhas e aplicar em lote
  const todas = $("marca-todas"), doFiltro = $("marca-filtro");
  let filtroTodo = false;
  const caixa = (tr) => tr.cells[0].firstElementChild;
  const marcadas = () => visiveis().filter((tr) => caixa(tr).checked);
  // orders separadas por vírgula: as marcadas; sem nenhuma marcada, as da busca ou todas as do filtro
  let orders = [];
  const listaOrders = () => {
    const m = filtroTodo ? [] : marcadas(), busca = !filtroTodo && procura?.value.trim();
    const linhas = m.length ? m : busca ? visiveis() : null;
    orders = [...new Set((linhas ? linhas.map((tr) => tr.querySelector("td.order").textContent) : cfg.orders).filter(Boolean))];
    $("orders-copiar").textContent = `Copiar orders (${orders.length.toLocaleString("pt-BR")})`;
    $("orders-copiar").disabled = !orders.length;
  };
  $("orders-copiar").addEventListener("click", async (ev) => {
    const botao = ev.currentTarget, lista = orders.join(",");
    let ok = true;
    try { await navigator.clipboard.writeText(lista); }
    catch {   // pela rede (http) não há clipboard: copia de um campo temporário
      const campo = document.createElement("textarea");
      campo.value = lista;
      campo.style.cssText = "position:fixed;top:0;opacity:0";
      document.body.append(campo);
      campo.select();
      ok = document.execCommand("copy");
      campo.remove();
    }
    botao.textContent = ok ? "Copiado" : "Não copiou";
    setTimeout(listaOrders, 1500);
  });
  const conta = () => {
    const n = filtroTodo ? Number(doFiltro.dataset.linhas) : marcadas().length;
    $("marcadas").textContent = n ? `${n.toLocaleString("pt-BR")} ${n === 1 ? "linha marcada" : "linhas marcadas"}` : "Nenhuma linha marcada";
    $("lote-aplicar").disabled = $("lote-limpar").disabled = !n;
    todas.checked = n > 0 && (filtroTodo || n === visiveis().length);
    listaOrders();
  };
  tabela.tHead.rows[0].cells[0].addEventListener("click", (ev) => ev.stopImmediatePropagation(), true);   // não ordena
  todas.addEventListener("change", () => { filtroTodo = false; const m = todas.checked; visiveis().forEach((tr) => { caixa(tr).checked = m; }); conta(); });
  let ultima = null;
  corpo.addEventListener("click", (ev) => {
    if (!ev.target.matches(".marca-linha input")) return;
    filtroTodo = false;
    const tr = ev.target.closest("tr"), v = visiveis(), a = v.indexOf(ultima), b = v.indexOf(tr);
    if (ev.shiftKey && a >= 0) v.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((x) => { caixa(x).checked = ev.target.checked; });
    ultima = tr;
    conta();
  });
  procura?.addEventListener("input", () => { filtroTodo = false; conta(); });
  doFiltro.addEventListener("click", () => {
    if (procura?.value) { procura.value = ""; procura.dispatchEvent(new Event("input")); }
    visiveis().forEach((tr) => { caixa(tr).checked = true; });
    filtroTodo = true;
    conta();
  });
  const lote = (valores) => {
    if (!Object.keys(valores).length) return diz("Escolha a justificativa ou o responsável para aplicar", true);
    if (filtroTodo) return manda(cfg.editar, { filtros: cfg.filtros, linhas: Number(doFiltro.dataset.linhas), valores });
    altera(marcadas().flatMap((tr) => Object.entries(valores).map(([col, v]) => [tr, COLS.indexOf(col), v])));
  };
  $("lote-aplicar").addEventListener("click", () => {
    const j = $("lote-just").value.trim(), r = $("lote-resp").value.trim();
    lote({ ...(j && { Justificativa: j }), ...(r && { Responsavel: r }) });
  });
  $("lote-limpar").addEventListener("click", () => lote({ Justificativa: "", Responsavel: "" }));
  conta();   // o navegador pode lembrar as caixas ao recarregar
})();
