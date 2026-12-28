// Rotina V330 · Flask: tema, menu recolhível, arrastar arquivo, andamento, procurar e ordenar nas tabelas e filtros.

// Tema claro / escuro (fica guardado no navegador)
document.getElementById("trocar-tema")?.addEventListener("click", () => {
  const novo = document.documentElement.dataset.tema === "escuro" ? "claro" : "escuro";
  document.documentElement.dataset.tema = novo;
  localStorage.setItem("tema", novo);
});

// Menu lateral: recolher (só ícones) ou expandir; fica guardado no navegador
document.getElementById("recolher-menu")?.addEventListener("click", () => {
  const novo = document.documentElement.dataset.menu === "recolhido" ? "aberto" : "recolhido";
  document.documentElement.dataset.menu = novo;
  localStorage.setItem("menu", novo);
  setTimeout(() => typeof aperta === "function" && aperta(), 250);
});

// Nome da coluna em cada célula (na tela estreita, cada linha vira um cartão "coluna: valor")
document.querySelectorAll(".tabela-cartao table.tabela").forEach((tabela) => {
  const nomes = [...tabela.querySelectorAll("thead th")].map((th) => th.textContent.trim());
  tabela.querySelectorAll("tbody tr").forEach((tr) => {
    [...tr.children].forEach((td, i) => { td.dataset.coluna = nomes[i] ?? ""; });
  });
});

// Alinhamento: coluna de números à direita (título e valores) e título que só quebra entre palavras ou depois do _
document.querySelectorAll(".tabela-cartao table.tabela").forEach((tabela) => {
  const linhas = [...tabela.tBodies[0].rows];
  tabela.querySelectorAll("thead th").forEach((th, i) => {
    if (!th.children.length) {
      const partes = th.textContent.split("_");
      th.replaceChildren(...partes.flatMap((p, k) => (k < partes.length - 1 ? [`${p}_`, document.createElement("wbr")] : [p])));
    }
    const valores = linhas.map((tr) => tr.cells[i]?.textContent.trim() ?? "").filter(Boolean);
    if (valores.every((v) => v.length <= 10)) linhas.forEach((tr) => tr.cells[i]?.classList.add("curta"));
    if (valores.length && valores.every((v) => /^-?\d{1,7}(\.\d+)?$/.test(v))) {
      th.classList.add("num");
      linhas.forEach((tr) => tr.cells[i]?.classList.add("num"));
    }
  });
});

// Tabela sem rolagem para o lado: se não cabe, quebra dentro das palavras das células; em último caso, nos títulos
// Na tabela editável, antes disso, saem da tela as colunas menos usadas, uma a uma, até caber
const MENOS_USADAS = ["Dias a adicionar SLA", "npgi", "Data de criação", "Criteria Order", "canal", "Tipo", "Data base",
                      "Data NF", "packed", "Detalhe_Analise"];
const semEspaco = document.head.appendChild(document.createElement("style"));
const escondeColunas = (r, t) => {
  const titulos = [...t.tHead.rows[0].cells].map((th) => th.textContent), fora = [];
  semEspaco.textContent = "";
  for (const nome of MENOS_USADAS) {
    if (r.scrollWidth <= r.clientWidth + 1) break;
    const i = titulos.indexOf(nome);
    if (i < 0) continue;
    fora.push(nome);
    semEspaco.textContent += `table.editavel tr > :nth-child(${i + 1}) { display: none; }`;
  }
  const aviso = document.getElementById("sem-espaco");
  if (aviso) aviso.textContent = fora.length ? `Sem espaço nesta largura (recolha o menu ou aumente a janela para ver): ${fora.join(", ")}.` : "";
};
const aperta = () => document.querySelectorAll(".tabela-cartao .rolagem").forEach((r) => {
  const t = r.querySelector("table");
  if (!t) return;
  t.classList.remove("apertada", "muito-apertada");
  if (t.classList.contains("editavel")) escondeColunas(r, t);
  if (r.scrollWidth > r.clientWidth + 1) t.classList.add("apertada");
  if (r.scrollWidth > r.clientWidth + 1) t.classList.add("muito-apertada");
});
aperta();
addEventListener("resize", aperta);
document.querySelector(".lateral")?.addEventListener("transitionend", aperta);
document.querySelector(".app")?.addEventListener("transitionend", aperta);

// Área de soltar arquivo: mostra o nome escolhido e realça ao arrastar
document.querySelectorAll(".soltar").forEach((area) => {
  const input = area.querySelector("input[type=file]");
  const legenda = area.querySelector("small");
  const mostra = () => {
    const f = input.files[0];
    area.classList.toggle("com-arquivo", !!f);
    legenda.textContent = f ? `${f.name} · ${(f.size / 1024 / 1024).toFixed(1)} MB` : legenda.dataset.padrao;
  };
  input.addEventListener("change", mostra);
  ["dragenter", "dragover"].forEach((e) => area.addEventListener(e, () => area.classList.add("arrastando")));
  ["dragleave", "drop"].forEach((e) => area.addEventListener(e, () => area.classList.remove("arrastando")));
});

// Enviar planilha sem arquivo: o botão "Enviar e tratar" pede o arquivo; os outros não
document.querySelector(".form-planilha")?.addEventListener("submit", (ev) => {
  const input = ev.target.querySelector("input[type=file]");
  if (ev.submitter?.value === "envio" && !input.files.length) {
    ev.preventDefault();
    input.closest(".soltar").classList.add("arrastando");
    setTimeout(() => input.closest(".soltar").classList.remove("arrastando"), 900);
  }
});

// Barra de andamento (consulta em lotes ou planilha por aba): pergunta ao servidor e recarrega quando termina
const andamento = document.getElementById("andamento");
if (andamento) {
  const barra = andamento.querySelector(".barra div");
  const texto = document.getElementById("texto-andamento");
  const pergunta = async () => {
    try {
      const r = await (await fetch(andamento.dataset.url)).json();
      barra.style.width = `${Math.max(4, Math.round((100 * r.feitos) / r.total))}%`;
      texto.textContent = `${andamento.dataset.rotulo || "Lote"} ${r.feitos} de ${r.total}`;
      if (r.fim) return location.reload();
    } catch (e) { /* tenta de novo */ }
    setTimeout(pergunta, 1000);
  };
  setTimeout(pergunta, 500);
}

// Procurar dentro de cada tabela (em qualquer coluna)
document.querySelectorAll(".tabela-cartao").forEach((cartao) => {
  const filtro = cartao.querySelector(".filtro");
  const tabela = cartao.querySelector("table");
  if (!filtro || !tabela) return;
  filtro.addEventListener("input", () => {
    const t = filtro.value.trim().toLowerCase();
    tabela.querySelectorAll("tbody tr").forEach((tr) => {
      tr.style.display = !t || tr.textContent.toLowerCase().includes(t) ? "" : "none";
    });
  });
});

// Ordenar clicando no cabeçalho (número como número; vazios no fim). Não vale nos agrupamentos.
document.querySelectorAll(".tabela-cartao table.tabela").forEach((tabela) => {
  const ths = tabela.querySelectorAll("thead th");
  ths.forEach((th, i) => {
    th.addEventListener("click", () => {
      const asc = !th.classList.contains("asc");
      ths.forEach((x) => x.classList.remove("asc", "desc"));
      th.classList.add(asc ? "asc" : "desc");
      const corpo = tabela.querySelector("tbody");
      const valor = (tr) => tr.children[i]?.dataset.v ?? tr.children[i]?.textContent.trim() ?? "";
      const linhas = [...corpo.rows];
      const numerico = linhas.every((tr) => valor(tr) === "" || !isNaN(Number(valor(tr))));
      linhas.sort((a, b) => {
        const x = valor(a), y = valor(b);
        if (x === "" || y === "") return x === y ? 0 : x === "" ? 1 : -1;
        const c = numerico ? Number(x) - Number(y) : x.localeCompare(y, "pt-BR", { numeric: true });
        return asc ? c : -c;
      });
      corpo.append(...linhas);
    });
  });
});

// Filtros: só um aberto por vez, fecha ao clicar fora, e procura de valor dentro da lista
const filtros = document.querySelectorAll(".filtro-coluna");
filtros.forEach((d) => d.addEventListener("toggle", () => {
  if (d.open) filtros.forEach((o) => o !== d && (o.open = false));
  d.querySelector(".procura-opcao")?.focus();
}));
document.addEventListener("click", (ev) => {
  if (!ev.target.closest(".filtro-coluna")) filtros.forEach((d) => (d.open = false));
});
document.querySelectorAll(".procura-opcao").forEach((busca) => {
  busca.addEventListener("input", () => {
    const t = busca.value.trim().toLowerCase();
    busca.parentElement.querySelectorAll("label").forEach((l) => {
      l.style.display = !t || l.textContent.toLowerCase().includes(t) ? "" : "none";
    });
  });
  busca.addEventListener("keydown", (ev) => ev.key === "Enter" && ev.preventDefault());
});
