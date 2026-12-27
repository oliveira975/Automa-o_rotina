import os
from contextlib import nullcontext
import pandas as pd
import streamlit as st

import banco  # conexão com o banco e o .env (também usado pelo app Flask)
import consultas
import regras  # a planilha tratada: regras, agrupamentos e Excel (também usado pelo app Flask)


st.set_page_config(page_title="Rotina V330", layout="wide", initial_sidebar_state="collapsed")

PASTA_PROJETO = banco.PASTA_PROJETO
PLANILHA_PADRAO = os.path.join(PASTA_PROJETO, "Base Justificativa peças.xlsx")


@st.cache_resource
def engine():
    return banco.criar_engine()


@st.cache_data(ttl=600, show_spinner="Aplicando as regras...")
def processar(conteudo):
    """A planilha tratada (regras.processar). Fica em cache por 10 min: trocar de página ou mexer nos filtros não
    refaz. Devolve ({aba: tabela}, se tem Data NF, erro de alguma consulta ou None)."""
    return regras.processar(conteudo, engine())


def guardar_planilha():
    """O upload some quando se troca de página: guarda o arquivo na sessão para as outras páginas."""
    f = st.session_state.get("planilha")
    if f is not None:
        st.session_state["planilha_enviada"] = (f.getvalue(), f.name)


def planilha():
    """A planilha das páginas de tabela e agrupamentos: a enviada (guardada na sessão) ou, sem envio, a da pasta
    do projeto. Devolve (abas, tem Data NF, erro) ou None, depois de mostrar o aviso, se não deu."""
    st.file_uploader("Planilha de entrada (.xlsx, aba Export)", type=["xlsx"], key="planilha", on_change=guardar_planilha)
    if "planilha_enviada" in st.session_state:
        conteudo, origem = st.session_state["planilha_enviada"]
    elif os.path.exists(PLANILHA_PADRAO):
        with open(PLANILHA_PADRAO, "rb") as f:
            conteudo, origem = f.read(), f"{os.path.basename(PLANILHA_PADRAO)} (da pasta do projeto)"
    else:
        st.info("Envie a planilha para começar. A página Consultar orders funciona sem planilha.")
        return None
    try:
        abas, tem_data_nf, erro = processar(conteudo)
    except ValueError as e:   # aba Export ou colunas faltando
        st.error(f"Não consegui usar {origem}: {e}")
        return None
    except Exception as e:  # noqa: BLE001
        st.error(f"Não consegui abrir {origem} como planilha do Excel: {e}")
        return None
    c1, c2 = st.columns([5, 1])
    c1.caption(f"Planilha: **{origem}** · {sum(len(t) for t in abas.values())} linhas")
    if "planilha_enviada" in st.session_state and c2.button("Usar a da pasta", key="sem_planilha_enviada"):
        del st.session_state["planilha_enviada"]
        st.rerun()
    return abas, tem_data_nf, erro


st.markdown("""
<style>
.block-container {
    padding: 1rem 1rem 0rem 1rem;
    max-width: 100%;
}
</style>
""", unsafe_allow_html=True)
def limpar_filtros():
    for chave in list(st.session_state):
        if chave.startswith("f_"):
            st.session_state[chave] = []


# ---------------- Páginas de tabela: B2C (ECOM PURE / ECOM PP / SAC), ECOM PERSONA e B2B
def tabela(chave):
    """Tabela da aba chave (B2C, ECOM PERSONA ou B2B) com filtros na barra lateral (separados por página).
    No Excel, a aba desta página sai filtrada e as outras inteiras."""
    p = planilha()
    if p is None:
        return
    ABAS, TEM_DATA_NF, ERRO_CRITERIA = p
    dados = ABAS[chave]
    if dados.empty:
        st.info(f"A planilha não tem nenhuma linha {chave}.")
        return
    if not TEM_DATA_NF:
        st.warning('A planilha não tem a coluna "Data NF": a regra do Packed sem nota não foi aplicada.')
    if ERRO_CRITERIA:
        st.warning(f'Uma consulta não respondeu e a regra dela não foi aplicada (activity tracking / B2C_LABEL, '
                   f'tempo picked → NF ou shortage no carton). {ERRO_CRITERIA}')
    with st.sidebar:
        st.header("Filtros")
        candidatas = regras.colunas_para_filtro(dados)
        padrao = [c for c in ["Status", "Type", "Justificativa"] if c in candidatas]
        colunas = st.multiselect("Colunas para filtrar", candidatas, default=padrao, key=f"colunas_{chave}")

        filtros = {}
        for col in colunas:
            with st.expander(col, expanded=False):
                valores = sorted(dados[col].dropna().astype(str).unique())
                escolhidos = st.multiselect(
                    f"Valores de {col}", valores,
                    key=f"f_{chave}_{col}", label_visibility="collapsed",
                    placeholder="Todos",
                )
                if escolhidos:
                    filtros[col] = escolhidos

        st.button("Limpar filtros", on_click=limpar_filtros, key=f"limpar_{chave}")

    filtrado = regras.filtrar(dados, filtros)

    st.caption(f"{len(filtros)} filtro(s) ativo(s)")

    c1, c2, c3 = st.columns(3)
    c1.metric("Linhas", len(filtrado), delta=f"{len(filtrado) - len(dados)}" if filtros else None)
    c2.metric("Sem justificativa", int(filtrado["Justificativa"].isna().sum()))
    c3.metric("Packed", int((filtrado["Status"] == "Packed").sum()))

    xlsx = regras.excel_abas({**ABAS, chave: filtrado})
    st.download_button("Baixar Excel (B2C, ECOM PERSONA e B2B)", xlsx,
                       file_name=f"V330_{pd.Timestamp.now():%Y-%m-%d_%H%M}.xlsx", type="primary",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       key=f"baixar_{chave}")
    st.dataframe(filtrado, width="stretch", height=800, hide_index=True)


def pagina_tabela():
    tabela("B2C")


def pagina_persona():
    tabela("ECOM PERSONA")


def pagina_b2b():
    tabela("B2B")


# ---------------- Página 2: agrupamentos
def agrupamentos(dados, nome):
    """Justificativa x SLA e Cliente x Tipo (ordens e peças) de uma aba."""
    t = regras.agrupamentos(dados)
    if not t:
        st.info(f"A planilha não tem nenhuma linha {nome}.")
        return
    st.subheader("Justificativa por SLA")
    st.dataframe(t["Justificativa por SLA"], width="stretch")
    st.subheader("Cliente x Tipo (Mono = 1 peça, Multi = mais de 1)")
    c1, c2 = st.columns(2)
    c1.caption("Ordens")
    c1.dataframe(t["Cliente x Tipo: ordens"], width="stretch")
    c2.caption("Peças")
    c2.dataframe(t["Cliente x Tipo: peças"], width="stretch")


def pagina_agrupamentos():
    p = planilha()
    if p is None:
        return
    ABAS = p[0]
    for aba, (nome, dados) in zip(st.tabs(list(ABAS)), ABAS.items()):
        with aba:
            agrupamentos(dados, nome)


# ---------------------------------------------------------------- Página: consultar orders
# Uma caixa de orders para cada consulta; cada uma busca só a sua, com o seu botão e o seu Excel. Tudo só leitura.
CONSULTAS = consultas.CATALOGO   # título, explicação e função de cada aba (o Flask usa o mesmo)


@st.cache_data(ttl=600, show_spinner=False)
def roda_lote(chave, lote):
    """Um lote de orders (até consultas.TAMANHO_LOTE) numa consulta. Fica em cache: repetir não vai ao banco."""
    try:
        with engine().connect() as conn:
            return CONSULTAS[chave][2](conn, list(lote))
    except Exception as e:  # noqa: BLE001
        return {"tabelas": {}, "erros": {"Conexão com o banco": str(e)}}


def roda_consulta(chave, orders):
    """Roda a consulta em lotes e junta os resultados, com uma barra de andamento quando há mais de um lote."""
    lotes = consultas.em_lotes(orders)
    barra = st.progress(0.0, text=f"Lote 1 de {len(lotes)}...") if len(lotes) > 1 else None
    resultados = []
    for n, lote in enumerate(lotes, 1):
        with st.spinner("Consultando o banco...") if barra is None else nullcontext():
            resultados.append(roda_lote(chave, lote))
        if barra is not None:
            barra.progress(n / len(lotes), text=f"Lote {n} de {len(lotes)} ({min(n * len(lote), len(orders))} orders)")
    if barra is not None:
        barra.empty()
    return consultas.juntar(resultados)


@st.cache_data(ttl=600, show_spinner="Montando o Excel...")
def excel_consulta(chave, orders, _tabelas):
    """O Excel da consulta, montado uma vez por consulta (chave + orders) e guardado: mexer na tela não refaz.
    _tabelas não entra na chave do cache (o sublinhado avisa o Streamlit)."""
    return consultas.excel_tabelas(_tabelas)


def bloco_consulta(chave):
    titulo, explicacao, _ = CONSULTAS[chave]
    st.caption(explicacao)
    c1, c2 = st.columns([3, 2])
    texto = c1.text_area(f"Orders para {titulo}", height=120, key=f"txt_{chave}",
                         placeholder="Uma por linha, ou separadas por vírgula ou espaço")
    arquivo = c2.file_uploader("ou envie um arquivo (Excel/CSV pela coluna Order, ou TXT)",
                               type=["xlsx", "xls", "csv", "txt"], key=f"arq_{chave}")
    if st.button(f"Consultar {titulo}", type="primary", key=f"btn_{chave}"):
        lista = consultas.ler_orders(texto)
        if arquivo is not None:
            try:
                lista += consultas.orders_do_arquivo(arquivo.name, arquivo.getvalue())
            except Exception as e:  # noqa: BLE001
                st.error(f"Não consegui ler as orders de {arquivo.name}: {e}")
        st.session_state[f"orders_{chave}"] = tuple(dict.fromkeys(lista))
    orders = st.session_state.get(f"orders_{chave}")
    if not orders:
        return
    if len(orders) > consultas.MAX_ORDERS:
        st.error(f"São {len(orders)} orders; o limite é {consultas.MAX_ORDERS} por consulta.")
        return
    r = roda_consulta(chave, orders)
    for nome, erro in r["erros"].items():
        st.warning(f"{nome} não respondeu: {erro}")
    tabelas = dict(r["tabelas"])
    if not tabelas:
        return
    lotes = len(consultas.em_lotes(orders))
    st.caption(f"{len(orders)} order(s) consultada(s)" + (f", em {lotes} lotes de até {consultas.TAMANHO_LOTE}." if lotes > 1 else "."))
    st.download_button(f"Baixar Excel ({titulo})", excel_consulta(chave, orders, tabelas), key=f"xls_{chave}",
                       file_name=f"{titulo.replace(' ', '_')}_{pd.Timestamp.now():%Y-%m-%d_%H%M}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    for nome, d in tabelas.items():
        st.markdown(f"**{nome}**")
        if d.empty:
            st.info("Nenhuma linha.")
        else:
            st.dataframe(d, width="stretch", height=min(600, 38 + 35 * len(d)), hide_index=True)


def pagina_consulta():
    st.subheader("Consultar orders")
    st.caption("Não depende da planilha: cada aba consulta o banco direto, com a sua caixa de orders. Só leitura.")
    for aba, chave in zip(st.tabs([CONSULTAS[c][0] for c in CONSULTAS]), CONSULTAS):
        with aba:
            bloco_consulta(chave)


st.navigation([
    st.Page(pagina_tabela, title="Tabela Ecom", default=True),
    st.Page(pagina_persona, title="Tabela Persona"),
    st.Page(pagina_b2b, title="Tabela B2B"),
    st.Page(pagina_agrupamentos, title="Agrupamentos"),
    st.Page(pagina_consulta, title="Consultar orders"),
], position="top").run()

