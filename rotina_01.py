import io
import os
import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text, bindparam
from sqlalchemy.engine import URL
from dotenv import load_dotenv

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

df['Order'] = df['Order'].astype(str).str.strip().str.replace(r'\.0$', '', regex=True)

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

allocated = df.loc[df['Status'] == 'Allocated', 'Order'].unique().tolist()
tasks = consulta_pick_pack(allocated)
tasks['Order'] = tasks['ORDER_ID'].astype(str).where(tasks['ORDER_ID'].astype(str).isin(allocated), tasks['ORIGINAL_ORDER_ID'].astype(str))
tasks = tasks.sort_values('CREATED_TIMESTAMP', ascending=False).drop_duplicates('Order')  # task mais recente da ordem
df = df.merge(tasks[['Order', 'TYPE_ID']].rename(columns={'TYPE_ID': 'Type'}), on='Order', how='left')
df.loc[df['Status'] != 'Allocated', 'Type'] = None
print(df[df['Status'] == 'Allocated'][['Order', 'Status', 'Type']])

clientes = consulta_cliente(df['Order'].unique().tolist())
clientes['Order'] = clientes['Order'].astype(str)
df = df.merge(clientes, on='Order', how='left')
df['Cliente'] = df['Cliente'].fillna('Sem cliente')

# packed e Data NF vêm da planilha (datas no formato 12/4/2026 11:19:23 PM, ou já como data do Excel)
TEM_DATA_NF = 'Data NF' in df.columns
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
print(df[df['Status'] == 'Shipped'])

df.loc[vazio() & (df['Status'] == 'Loaded'), ['Justificativa','Responsavel']] = ['Impacto de nota', 'Adidas']
print(df[df['Status'] == 'Loaded'])

df.loc[vazio() & (df['Status'] == 'Allocated') & (df['Type'] == 'PICK/PACK'), ['Justificativa','Responsavel']] = ['Atraso Operacional - Picking', 'DHL']
df.loc[vazio() & (df['Status'] == 'Allocated') & (df['Type'] == 'PACK'), ['Justificativa','Responsavel']] = ['Atraso Operacional - Putwall', 'DHL']

# Allocated que seguem sem justificativa: tarefa no Work Allocation em "Ready for CM" = Atraso operacional - RFCM
# Work Allocation = default_workrelease.wr_allocation; o texto do status vem de wr_allocation_status (DESCRIPTION)
# >>> Se o status mudar de nome no WMS, troque aqui ou ponha STATUS_RFCM=<novo nome> no .env (o .env tem prioridade).
#     A comparação ignora maiúsculas/minúsculas e espaços nas pontas.
WA_STATUS_RFCM = (os.environ.get("STATUS_RFCM") or "Ready for CM").strip()

@st.cache_data(ttl=600)
def consulta_work_allocation(orders):
    """(ordens com alocação em Ready for CM, erro da consulta ou None). Casa por ORDER_ID ou ORIGINAL_ORDER_ID."""
    if not orders:
        return set(), None
    sql = text("""
        SELECT DISTINCT a.ORDER_ID, a.ORIGINAL_ORDER_ID
        FROM default_workrelease.wr_allocation a
        JOIN default_workrelease.wr_allocation_status s ON s.ALLOCATION_STATUS_ID = a.STATUS_ID
        WHERE a.ORG_ID = 'BR_5078'
          AND (a.ORDER_ID IN :orders OR a.ORIGINAL_ORDER_ID IN :orders)
          AND UPPER(TRIM(s.DESCRIPTION)) = UPPER(:status)
    """).bindparams(bindparam("orders", expanding=True))
    try:
        with engine().connect() as conn:
            r = pd.read_sql(sql, conn, params={"orders": list(orders), "status": WA_STATUS_RFCM})
        return (set(r['ORDER_ID'].astype(str)) | set(r['ORIGINAL_ORDER_ID'].dropna().astype(str))) & set(orders), None
    except Exception as e:  # noqa: BLE001
        return set(), str(e)   # segue sem a regra RFCM

alloc_vazio = vazio() & (df['Status'] == 'Allocated')
rfcm, ERRO_RFCM = consulta_work_allocation(tuple(sorted(df.loc[alloc_vazio, 'Order'].unique())))
df.loc[alloc_vazio & df['Order'].isin(rfcm), ['Justificativa','Responsavel']] = ['Atraso operacional - RFCM', 'DHL']
print(df[df['Status'] == 'Allocated'])

df.loc[vazio() & (df['Status'] == 'Cancelled'), ['Justificativa','Responsavel']] = ['Pedido de Cancelamento', 'Adidas']
print(df[df['Status'] == 'Cancelled'])

df.loc[vazio() & (df['Status'] == 'Shortage'), ['Justificativa','Responsavel']] = ['Shortage', 'DHL']
print(df[df['Status'] == 'Shortage'])

# Released: regra pendente

# ---------------- Packed, nesta ordem (cada passo só preenche o que os anteriores deixaram vazio)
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
deliv, criteria_order, ERRO_CRITERIA = consulta_deliveries(pendentes)
analise = packed.analise_por_order(deliv)
resto = packed_vazio()
df['Análise'] = None
df.loc[resto, 'Análise'] = df.loc[resto, 'Order'].map(analise).fillna('Não achado no banco')
# Criteria da última atividade da order no activity tracking (últimos 7 dias); vazia se não tem
df['Criteria Order'] = None
df.loc[resto, 'Criteria Order'] = df.loc[resto, 'Order'].map(criteria_order)
print(df[df['Status'] == 'Packed'][['Order', 'Peças', 'Justificativa', 'Responsavel', 'Análise', 'Criteria Order']])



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


# ---------------- Página 1: tabela total ECOM PURE / ECOM PP / SAC
def pagina_tabela():
    if not TEM_DATA_NF:
        st.warning('A planilha não tem a coluna "Data NF": a regra do Packed sem nota não foi aplicada.')
    if ERRO_CRITERIA:
        st.warning(f'Activity tracking não respondeu: a regra B2C_LABEL (Impressoras PutWall) não foi aplicada. {ERRO_CRITERIA}')
    if ERRO_RFCM:
        st.warning(f'Work Allocation não respondeu: a regra Ready for CM (RFCM) não foi aplicada. {ERRO_RFCM}')
    with st.sidebar:
        st.header("Filtros")
        candidatas = [c for c in df.columns if df[c].nunique() <= 200]
        padrao = [c for c in ["Status", "Type", "Justificativa"] if c in candidatas]
        colunas = st.multiselect("Colunas para filtrar", candidatas, default=padrao)

        filtros = {}
        for col in colunas:
            with st.expander(col, expanded=False):
                valores = sorted(df[col].dropna().astype(str).unique())
                escolhidos = st.multiselect(
                    f"Valores de {col}", valores,
                    key=f"f_{col}", label_visibility="collapsed",
                    placeholder="Todos",
                )
                if escolhidos:
                    filtros[col] = escolhidos

        st.button("Limpar filtros", on_click=limpar_filtros)

    filtrado = df

    for col, valores in filtros.items():
        filtrado = filtrado[filtrado[col].astype(str).isin(valores)]

    st.caption(f"{len(filtros)} filtro(s) ativo(s)")

    c1, c2, c3 = st.columns(3)
    c1.metric("Linhas", len(filtrado), delta=f"{len(filtrado) - len(df)}" if filtros else None)
    c2.metric("Sem justificativa", int(filtrado["Justificativa"].isna().sum()))
    c3.metric("Packed", int((filtrado["Status"] == "Packed").sum()))

    st.download_button("Baixar Excel (B2C, ECOM PERSONA e B2B)", excel(filtrado),
                       file_name=f"V330_{pd.Timestamp.now():%Y-%m-%d_%H%M}.xlsx", type="primary",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.dataframe(filtrado, width="stretch", height=800, hide_index=True)


def excel(b2c):
    """Planilha com 3 abas, sem a coluna do índice: B2C (a tabela da tela, com os filtros) e ECOM PERSONA e B2B
    como estão na planilha de entrada."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for nome, aba in (("B2C", b2c), ("ECOM PERSONA", ECOM_PERSONA), ("B2B", B2B)):
            aba.to_excel(w, sheet_name=nome, index=False)
    return buf.getvalue()


# ---------------- Página 2: agrupamentos
def pagina_agrupamentos():
    st.subheader("Justificativa por SLA")
    just = pd.crosstab(df['Justificativa'].fillna('Sem justificativa'), df['SLA'],
                       margins=True, margins_name='Total')
    st.dataframe(just, width="stretch")

    st.subheader("Cliente x Tipo (Mono = 1 peça, Multi = mais de 1)")
    c1, c2 = st.columns(2)
    c1.caption("Ordens")
    c1.dataframe(pd.crosstab(df['Cliente'], df['Tipo'], margins=True, margins_name='Total'),
                 width="stretch")
    c2.caption("Peças")
    c2.dataframe(pd.pivot_table(df, index='Cliente', columns='Tipo', values='Peças', aggfunc='sum',
                                fill_value=0, margins=True, margins_name='Total'),
                 width="stretch")


st.navigation([
    st.Page(pagina_tabela, title="Tabela Ecom", default=True),
    st.Page(pagina_agrupamentos, title="Agrupamentos"),
], position="top").run()

