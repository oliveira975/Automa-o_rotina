import io
import os
import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text, bindparam
from sqlalchemy.engine import URL
from dotenv import load_dotenv

import consultas
import packed

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))  # lê DB_USER / DB_PASS / DB_HOST do .env

st.set_page_config(page_title="Rotina V330", layout="wide", initial_sidebar_state="collapsed")

PLANILHA_PADRAO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Base Justificativa peças.xlsx")
COLUNAS_OBRIGATORIAS = ['Order', 'SLA', 'Status', 'Detalhe_Analise', 'Justificativa', 'Responsavel', 'Peças']


@st.cache_data(show_spinner="Lendo a planilha...")
def ler_planilha(conteudo):
    """Aba Export da planilha (bytes do arquivo), sem as colunas vazias "Unnamed"."""
    e = pd.read_excel(io.BytesIO(conteudo), engine='openpyxl', sheet_name='Export')
    return e.loc[:, ~e.columns.astype(str).str.startswith('Unnamed')]


# planilha de entrada: a enviada pelo upload; sem upload, a da pasta do projeto (se existir)
enviada = st.file_uploader("Planilha de entrada (.xlsx, aba Export)", type=["xlsx"], key="planilha")
if enviada is not None:
    conteudo, origem = enviada.getvalue(), enviada.name
elif os.path.exists(PLANILHA_PADRAO):
    with open(PLANILHA_PADRAO, "rb") as f:
        conteudo, origem = f.read(), f"{os.path.basename(PLANILHA_PADRAO)} (da pasta do projeto)"
else:
    st.info("Envie a planilha para começar.")
    st.stop()

try:
    export = ler_planilha(conteudo)
except ValueError as e:   # o openpyxl/pandas dá ValueError quando falta a aba
    st.error(f'Não consegui ler a aba "Export" de {origem}: {e}')
    st.stop()
except Exception as e:  # noqa: BLE001
    st.error(f"Não consegui abrir {origem} como planilha do Excel: {e}")
    st.stop()
faltando = [c for c in COLUNAS_OBRIGATORIAS if c not in export.columns]
if faltando:
    st.error(f"A aba Export de {origem} não tem as colunas: {', '.join(faltando)}")
    st.stop()
st.caption(f"Planilha: **{origem}** · {len(export)} linhas")
# a aba Export traz tudo junto: separa pelo SLA em
#   B2C          = ECOM PURE / ECOM PP / SAC (é o que a rotina trabalha)
#   ECOM PERSONA = ECOM PERSONA (vazia, só com o cabeçalho, se a planilha não tiver nenhuma)
#   B2B          = todo o resto
_sla = export['SLA'].astype(str).str.strip().str.upper()
_eh_b2c = _sla.isin(['ECOM PURE', 'ECOM PP', 'SAC'])
_eh_persona = _sla == 'ECOM PERSONA'
df = export[_eh_b2c].copy()
ECOM_PERSONA = export[_eh_persona].copy()
B2B = export[~_eh_b2c & ~_eh_persona].copy()

print(f"B2C: {len(df)} | ECOM PERSONA: {len(ECOM_PERSONA)} | B2B: {len(B2B)}")

@st.cache_resource
def engine():
    # DB_SSL_CA: sem a variável usa o certificado da Azure; vazia conecta sem SSL (banco local de teste)
    ssl_ca = os.environ.get("DB_SSL_CA", "azure-mysql-ca.pem")
    args = {"use_pure": True, "auth_plugin": "mysql_native_password"}
    if ssl_ca:
        args["ssl_ca"] = ssl_ca
    return create_engine(
        URL.create("mysql+mysqlconnector", username=os.environ["DB_USER"], password=os.environ["DB_PASS"],
                   host=os.environ["DB_HOST"], port=int(os.environ.get("DB_PORT") or 3306)),
        connect_args=args,
        pool_pre_ping=True,
    )

# consulta pick/pack e pack (task detail em aberto) das ordens Allocated
@st.cache_data(ttl=600)
def consulta_pick_pack(orders):
    if not orders:
        return pd.DataFrame(columns=['ORDER_ID', 'ORIGINAL_ORDER_ID', 'TYPE_ID', 'CREATED_TIMESTAMP'])
    sql = text("""
        SELECT ORDER_ID, ORIGINAL_ORDER_ID, TYPE_ID, CREATED_TIMESTAMP
        FROM default_pickpack.tsk_task_detail
        WHERE (ORDER_ID IN :orders OR ORIGINAL_ORDER_ID IN :orders)
          AND TYPE_ID IN ('PICK/PACK', 'PACK')
          AND STATUS = '1000'
    """).bindparams(bindparam("orders", expanding=True))
    with engine().connect() as conn:
        return pd.read_sql(sql, conn, params={"orders": orders})

# cliente da ordem (mesma regra do CASE `Cliente` da query de deliveries, só a parte de Ecom)
@st.cache_data(ttl=600)
def consulta_cliente(orders):
    if not orders:
        return pd.DataFrame(columns=['Order', 'Cliente'])
    sql = text("""
        SELECT ORDER_ID AS `Order`,
            CASE
                WHEN LEFT(EXT_DHL_CUST_ORD_REF, 6) IN ('VTX_ML', 'AM_ML_') THEN 'Meli'
                WHEN LEFT(EXT_DHL_CUST_ORD_REF, 6) IN ('VTX_MG', 'AM_MG_') THEN 'Magalu'
                WHEN LEFT(EXT_DHL_CUST_ORD_REF, 6) IN ('VTX_NS', 'AM_NS_') THEN 'Netshoes'
                WHEN LEFT(EXT_DHL_CUST_ORD_REF, 6) IN ('VTX_CN', 'AM_CN_') THEN 'Centauro'
                WHEN LEFT(EXT_DHL_CUST_ORD_REF, 6) IN ('VTX_DF', 'AM_DF_') THEN 'Dafiti'
                WHEN ORDER_TYPE = 'ZECO' THEN 'Ecom Regular'
                WHEN ORDER_TYPE = 'PECO' THEN 'Ecom Persona'
                WHEN ORDER_TYPE = 'SAC'  THEN 'SAC'
                WHEN ORDER_TYPE = 'PSAC' THEN 'SAC Persona'
                ELSE ORDER_TYPE
            END AS Cliente
        FROM default_dcorder.dco_order
        WHERE ORG_ID = 'BR_5078'
          AND ORDER_ID IN :orders
    """).bindparams(bindparam("orders", expanding=True))
    with engine().connect() as conn:
        return pd.read_sql(sql, conn, params={"orders": orders})

@st.cache_data(ttl=600)
def consulta_cartons(orders):
    with engine().connect() as conn:
        return packed.cartons(conn, orders)


@st.cache_data(ttl=600)
def consulta_deliveries(orders):
    """(deliveries com a Criteria de cada carton, {Order: Criteria da order}, erro do activity tracking ou None)."""
    with engine().connect() as conn:
        d = packed.deliveries(conn, orders)
        try:
            return packed.com_criteria(conn, d), packed.criteria_por_order(conn, orders), None
        except Exception as e:  # noqa: BLE001
            return d, {}, str(e)   # segue sem a regra B2C_LABEL e sem a Criteria da order


@st.cache_data(ttl=600)
def consulta_shortage_olpn(orders):
    """({Order: resultado do shortage no carton}, erro ou None)."""
    try:
        with engine().connect() as conn:
            return packed.shortage_olpn(conn, orders), None
    except Exception as e:  # noqa: BLE001
        return {}, f"Shortage no carton: {e}"


@st.cache_data(ttl=600)
def consulta_picked_nf(orders):
    """(Data Picked / Data NF Banco / Tempo Picked → NF por order, erro ou None)."""
    try:
        with engine().connect() as conn:
            return packed.picked_nf(conn, orders), None
    except Exception as e:  # noqa: BLE001
        return packed.picked_nf(None, ()), f"Tempo picked → NF: {e}"


PACK_PUTWALL = 'Atraso operacional - Packing putwall'      # B2C e ECOM PERSONA
PACK_AUDITORIA = 'Atraso operacional - Packing auditoria'  # B2B


def aplicar_regras(df, just_pack=PACK_PUTWALL, formula=packed.formula, com_picked_nf=False):
    """As regras de justificativa (B2C, ECOM PERSONA e B2B usam as mesmas; no B2B mudam a do Allocated em PACK,
    just_pack, e a fórmula SE do Packed que vai para a coluna Análise, formula; com_picked_nf traz o tempo picked -> NF).
    Devolve (tabela, erro do activity tracking ou do picked -> NF, ou None)."""
    df = df.copy()
    df['Order'] = df['Order'].astype(str).str.strip().str.replace(r'\.0$', '', regex=True)

    allocated = df.loc[df['Status'] == 'Allocated', 'Order'].unique().tolist()
    tasks = consulta_pick_pack(allocated)
    tasks['Order'] = tasks['ORDER_ID'].astype(str).where(tasks['ORDER_ID'].astype(str).isin(allocated), tasks['ORIGINAL_ORDER_ID'].astype(str))
    tasks = tasks.sort_values('CREATED_TIMESTAMP', ascending=False).drop_duplicates('Order')  # task mais recente da ordem
    df = df.merge(tasks[['Order', 'TYPE_ID']].rename(columns={'TYPE_ID': 'Type'}), on='Order', how='left')
    df.loc[df['Status'] != 'Allocated', 'Type'] = None

    clientes = consulta_cliente(df['Order'].unique().tolist())
    clientes['Order'] = clientes['Order'].astype(str)
    df = df.merge(clientes, on='Order', how='left')
    df['Cliente'] = df['Cliente'].fillna('Sem cliente')

    # packed e Data NF vêm da planilha (datas no formato 12/4/2026 11:19:23 PM, ou já como data do Excel)
    for col in ('packed', 'Data NF'):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col].replace(r'^\s*$', None, regex=True), errors='coerce', format='mixed')

    # 1 peça = Mono, mais de 1 = Multi
    df['Peças'] = pd.to_numeric(df['Peças'], errors='coerce')
    df['Tipo'] = None
    df.loc[df['Peças'] == 1, 'Tipo'] = 'Mono'
    df.loc[df['Peças'] > 1, 'Tipo'] = 'Multi'

    df["Justificativa"] = df["Justificativa"].astype("object")
    df["Responsavel"] = df["Responsavel"].astype("object")

    # só preenche o que está vazio (não sobrescreve)
    def vazio():
        return df['Justificativa'].isna() & df['Responsavel'].isna()

    # pelo Detalhe_Analise (vem antes das regras de Status: é mais específico)
    detalhe = df['Detalhe_Analise'].astype(str).str.strip()
    df.loc[vazio() & (detalhe == 'Cancelamento'), ['Justificativa','Responsavel']] = ['Pedido de Cancelamento', 'Adidas']
    df.loc[vazio() & (detalhe == 'Divergência Pedido'), ['Justificativa','Responsavel']] = ['Pedido de Divergência', 'Adidas']

    df.loc[vazio() & (df['Status'] == 'Shipped'), ['Justificativa','Responsavel']] = ['Issue de Interface', 'Adidas']

    df.loc[vazio() & (df['Status'] == 'Loaded'), ['Justificativa','Responsavel']] = ['Impacto de nota', 'Adidas']

    df.loc[vazio() & (df['Status'] == 'Allocated') & (df['Type'] == 'PICK/PACK'), ['Justificativa','Responsavel']] = ['Atraso Operacional - Picking', 'DHL']
    df.loc[vazio() & (df['Status'] == 'Allocated') & (df['Type'] == 'PACK'), ['Justificativa','Responsavel']] = [just_pack, 'DHL']

    df.loc[vazio() & (df['Status'] == 'Cancelled'), ['Justificativa','Responsavel']] = ['Pedido de Cancelamento', 'Adidas']

    df.loc[vazio() & (df['Status'] == 'Shortage'), ['Justificativa','Responsavel']] = ['Shortage', 'DHL']

    # Released: regra pendente

    # Packed, nesta ordem (cada passo só preenche o que os anteriores deixaram vazio)
    def packed_vazio():
        return vazio() & (df['Status'] == 'Packed')

    # 1. Data NF vazia = Sem nota (só se a planilha tiver a coluna; sem ela, todos virariam "Sem nota")
    if TEM_DATA_NF:
        df.loc[packed_vazio() & df['Data NF'].isna(), ['Justificativa','Responsavel']] = ['Sem nota', 'Adidas']

    # 2. carton com 2 etiquetas, Meli/Netshoes, NF e Danfe OK e parado há mais de 1 h = Sem Marketplace
    pendentes = tuple(sorted(df.loc[packed_vazio(), 'Order'].unique()))
    cartons_packed = consulta_cartons(pendentes)
    df.loc[packed_vazio() & df['Order'].isin(packed.sem_marketplace(cartons_packed)),
           ['Justificativa','Responsavel']] = ['Sem Marketplace', 'Adidas']

    # 3. ficou mais de 1 h Packed sem NF (Data NF - packed > 1 h) e 1 peça = Impacto de nota
    if TEM_DATA_NF and 'packed' in df.columns:
        horas = (df['Data NF'] - df['packed']).dt.total_seconds() / 3600   # tempo em Packed esperando a NF
        df.loc[packed_vazio() & (horas > 1) & (df['Peças'] == 1), ['Justificativa','Responsavel']] = ['Impacto de nota', 'Adidas']

    # 4. o resto: a consulta de deliveries + a fórmula SE da planilha vão para a coluna "Análise".
    #    Justificativa e Responsável ficam vazios por enquanto (falta definir o responsável de cada resultado).
    pendentes = tuple(sorted(df.loc[packed_vazio(), 'Order'].unique()))
    deliv, criteria_order, erro_criteria = consulta_deliveries(pendentes)
    analise = packed.analise_por_order(deliv, formula)
    resto = packed_vazio()
    df['Análise'] = None
    df.loc[resto, 'Análise'] = df.loc[resto, 'Order'].map(analise).fillna('Não achado no banco')
    # Criteria da última atividade da order no activity tracking (últimos 7 dias); vazia se não tem
    df['Criteria Order'] = None
    df.loc[resto, 'Criteria Order'] = df.loc[resto, 'Order'].map(criteria_order)

    # Shortage e Released: o que aconteceu no carton (OLPN) que teve shortage. Coluna só informativa:
    #   todas as peças cortadas = Shortage total (a gente roda); algum item picked/picking = Inventário
    eh_short = df['Status'].isin(['Shortage', 'Released'])
    short, erro_short = consulta_shortage_olpn(tuple(sorted(df.loc[eh_short, 'Order'].unique())))
    df['Shortage OLPN'] = None
    df.loc[eh_short, 'Shortage OLPN'] = df.loc[eh_short, 'Order'].map(short).fillna('Sem shortage no carton')
    erro_criteria = erro_criteria or erro_short

    # 5. (B2B) tempo entre o picked e a emissão da NF, nos Packed
    if com_picked_nf:
        eh_packed = df['Status'] == 'Packed'
        pnf, erro_pnf = consulta_picked_nf(tuple(sorted(df.loc[eh_packed, 'Order'].unique())))
        pnf = pnf.set_index('Order')
        for col in pnf.columns:
            df[col] = None
            df.loc[eh_packed, col] = df.loc[eh_packed, 'Order'].map(pnf[col])
        erro_criteria = erro_criteria or erro_pnf
    return df, erro_criteria


TEM_DATA_NF = 'Data NF' in export.columns
df, ERRO_CRITERIA = aplicar_regras(df)
ECOM_PERSONA, ERRO_CRITERIA_PERSONA = aplicar_regras(ECOM_PERSONA)
B2B, ERRO_CRITERIA_B2B = aplicar_regras(B2B, PACK_AUDITORIA, packed.formula_b2b, com_picked_nf=True)
ERRO_CRITERIA = ERRO_CRITERIA or ERRO_CRITERIA_PERSONA or ERRO_CRITERIA_B2B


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
        candidatas = [c for c in dados.columns if dados[c].nunique() <= 200]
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

    filtrado = dados

    for col, valores in filtros.items():
        filtrado = filtrado[filtrado[col].astype(str).isin(valores)]

    st.caption(f"{len(filtros)} filtro(s) ativo(s)")

    c1, c2, c3 = st.columns(3)
    c1.metric("Linhas", len(filtrado), delta=f"{len(filtrado) - len(dados)}" if filtros else None)
    c2.metric("Sem justificativa", int(filtrado["Justificativa"].isna().sum()))
    c3.metric("Packed", int((filtrado["Status"] == "Packed").sum()))

    xlsx = excel({**ABAS, chave: filtrado})
    st.download_button("Baixar Excel (B2C, ECOM PERSONA e B2B)", xlsx,
                       file_name=f"V330_{pd.Timestamp.now():%Y-%m-%d_%H%M}.xlsx", type="primary",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       key=f"baixar_{chave}")
    st.dataframe(filtrado, width="stretch", height=800, hide_index=True)


ABAS = {"B2C": df, "ECOM PERSONA": ECOM_PERSONA, "B2B": B2B}


def pagina_tabela():
    tabela("B2C")


def pagina_persona():
    tabela("ECOM PERSONA")


def pagina_b2b():
    tabela("B2B")


def excel(abas):
    """Planilha com as 3 abas (B2C, ECOM PERSONA e B2B), com as regras aplicadas e sem a coluna do índice."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for nome, aba in abas.items():
            aba.to_excel(w, sheet_name=nome, index=False)
    return buf.getvalue()


# ---------------- Página 2: agrupamentos
def agrupamentos(dados, nome):
    """Justificativa x SLA e Cliente x Tipo (ordens e peças) de uma aba."""
    if dados.empty:
        st.info(f"A planilha não tem nenhuma linha {nome}.")
        return
    st.subheader("Justificativa por SLA")
    st.dataframe(pd.crosstab(dados['Justificativa'].fillna('Sem justificativa'), dados['SLA'],
                             margins=True, margins_name='Total'), width="stretch")

    st.subheader("Cliente x Tipo (Mono = 1 peça, Multi = mais de 1)")
    tipo = dados.assign(Tipo=dados['Tipo'].fillna('Sem peças'))
    c1, c2 = st.columns(2)
    c1.caption("Ordens")
    c1.dataframe(pd.crosstab(tipo['Cliente'], tipo['Tipo'], margins=True, margins_name='Total'), width="stretch")
    c2.caption("Peças")
    c2.dataframe(pd.pivot_table(tipo, index='Cliente', columns='Tipo', values='Peças', aggfunc='sum',
                                fill_value=0, margins=True, margins_name='Total'), width="stretch")


def pagina_agrupamentos():
    for aba, (nome, dados) in zip(st.tabs(list(ABAS)), ABAS.items()):
        with aba:
            agrupamentos(dados, nome)


@st.cache_data(ttl=600, show_spinner="Consultando o banco...")
def consulta_orders(orders):
    with engine().connect() as conn:
        return consultas.consultar(conn, list(orders))


# ---------------------------------------------------------------- Página: consultar orders
NOMES_CONSULTA = {"b2b": "Consulta B2B", "b2c": "Consulta B2C", "rastreio": "Rastreio",
                  "criteria": "Criteria do activity tracking (B2C_LABEL)"}


def pagina_consulta():
    st.subheader("Consultar orders")
    st.caption("Cole as orders (uma por linha, ou separadas por vírgula ou espaço). Roda a Consulta B2B (por carton), "
               "a Consulta B2C (linha do tempo) e o Rastreio, e aplica o IF do B2C nas orders Ecom e o do B2B nas outras.")
    texto = st.text_area("Orders", height=150, key="consulta_texto", label_visibility="collapsed",
                         placeholder="356927537\n356552968")
    if st.button("Consultar", type="primary"):
        st.session_state["consulta_orders"] = tuple(consultas.ler_orders(texto))
    orders = st.session_state.get("consulta_orders")
    if not orders:
        return
    if len(orders) > consultas.MAX_ORDERS:
        st.error(f"São {len(orders)} orders; o limite é {consultas.MAX_ORDERS} por consulta.")
        return
    try:
        r = consulta_orders(orders)
    except Exception as e:  # noqa: BLE001
        st.error(f"Não consegui conectar no banco: {e}")
        return
    for chave, erro in r["erros"].items():
        st.warning(f"{NOMES_CONSULTA.get(chave, chave)} não respondeu: {erro}")

    res = r["resumo"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Orders", len(res))
    c2.metric("Achadas no banco", int((res["Análise"] != "Não achado no banco").sum()))
    c3.metric("B2C", int((res.get("Grupo") == "B2C").sum()) if "Grupo" in res else 0)
    c4.metric("B2B", int((res.get("Grupo") == "B2B").sum()) if "Grupo" in res else 0)

    abas = {"Resumo": res, "Consulta B2B (cartons)": r["b2b"], "Consulta B2C (linha do tempo)": r["b2c"],
            "Rastreio": r["rastreio"], "Activity tracking": r["atividades"]}
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for nome, d in abas.items():
            d.to_excel(w, sheet_name=nome[:31], index=False)
    st.download_button("Baixar Excel da consulta", buf.getvalue(), type="primary",
                       file_name=f"Consulta_orders_{pd.Timestamp.now():%Y-%m-%d_%H%M}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    for aba, (nome, d) in zip(st.tabs(list(abas)), abas.items()):
        with aba:
            if d.empty:
                st.info("Nenhuma linha.")
            else:
                st.dataframe(d, width="stretch", height=600, hide_index=True)


st.navigation([
    st.Page(pagina_tabela, title="Tabela Ecom", default=True),
    st.Page(pagina_persona, title="Tabela Persona"),
    st.Page(pagina_b2b, title="Tabela B2B"),
    st.Page(pagina_agrupamentos, title="Agrupamentos"),
    st.Page(pagina_consulta, title="Consultar orders"),
], position="top").run()

