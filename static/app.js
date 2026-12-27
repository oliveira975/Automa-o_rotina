// Barra de andamento (consulta em lotes ou planilha por aba): pergunta ao servidor a cada segundo e recarrega a página quando a consulta termina.
const andamento = document.getElementById("andamento");
if (andamento) {
  const barra = andamento.querySelector(".barra div");
  const texto = document.getElementById("texto-andamento");
  const pergunta = async () => {
    try {
      const r = await (await fetch(andamento.dataset.url)).json();
      barra.style.width = `${Math.round((100 * r.feitos) / r.total)}%`;
      texto.textContent = `${andamento.dataset.rotulo || "Lote"} ${r.feitos} de ${r.total}`;
      if (r.fim) return location.reload();
    } catch (e) { /* tenta de novo */ }
    setTimeout(pergunta, 1000);
  };
  setTimeout(pergunta, 500);
}

// Filtro de cada tabela: esconde as linhas que não têm o texto digitado (em qualquer coluna).
document.querySelectorAll(".bloco").forEach((bloco) => {
  const filtro = bloco.querySelector(".filtro");
  const tabela = bloco.querySelector("table");
  if (!filtro || !tabela) return;
  filtro.addEventListener("input", () => {
    const t = filtro.value.trim().toLowerCase();
    tabela.querySelectorAll("tbody tr").forEach((tr) => {
      tr.style.display = !t || tr.textContent.toLowerCase().includes(t) ? "" : "none";
    });
  });
});

// Ordenar clicando no cabeçalho (número como número, data dd/mm ou ISO como texto ordenável).
document.querySelectorAll("table.tabela").forEach((tabela) => {
  const ths = tabela.querySelectorAll("thead th");
  ths.forEach((th, i) => {
    th.addEventListener("click", () => {
      const asc = !th.classList.contains("asc");
      ths.forEach((x) => x.classList.remove("asc", "desc"));
      th.classList.add(asc ? "asc" : "desc");
      const corpo = tabela.querySelector("tbody");
      const valor = (tr) => tr.children[i]?.textContent.trim() ?? "";
      const linhas = [...corpo.rows];
      const numerico = linhas.every((tr) => valor(tr) === "" || !isNaN(Number(valor(tr))));
      linhas.sort((a, b) => {
        const x = valor(a), y = valor(b);
        if (x === "" || y === "") return x === y ? 0 : x === "" ? 1 : -1;   // vazios sempre no fim
        const c = numerico ? Number(x) - Number(y) : x.localeCompare(y, "pt-BR", { numeric: true });
        return asc ? c : -c;
      });
      corpo.append(...linhas);
    });
  });
});
