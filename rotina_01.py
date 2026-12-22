import io
import os
import re
from contextlib import nullcontext
import pandas as pd
import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from dotenv import load_dotenv

import consultas
import packed

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))  # lê DB_USER / DB_PASS / DB_HOST do .env

st.set_page_config(page_title="Rotina V330", layout="wide", initial_sidebar_state="collapsed")

PASTA_PROJETO = os.path.dirname(os.path.abspath(__file__))
PLANILHA_PADRAO = os.path.join(PASTA_PROJETO, "Base Justificativa peças.xlsx")
COLUNAS_OBRIGATORIAS = ['Order', 'SLA', 'Status', 'Detalhe_Analise', 'Justificativa', 'Responsavel', 'Peças']


@st.cache_data(show_spinner="Lendo a planilha...")
def ler_planilha(conteudo):
    """Aba Export da planilha (bytes do arquivo), sem as colunas vazias "Unnamed"."""
    e = pd.read_excel(io.BytesIO(conteudo), engine='openpyxl', sheet_name='Export')
    return e.loc[:, ~e.columns.astype(str).str.startswith('Unnamed')]


def separa_por_sla(export):
    """A aba Export traz tudo junto: separa pelo SLA em
      B2C          = ECOM PURE / ECOM PP / SAC (é o que a rotina trabalha)
      ECOM PERSONA = ECOM PERSONA (vazia, só com o cabeçalho, se a planilha não tiver nenhuma)
      B2B          = todo o resto"""
    sla = export['SLA'].astype(str).str.strip().str.upper()
    eh_b2c = sla.isin(['ECOM PURE', 'ECOM PP', 'SAC'])
    eh_persona = sla == 'ECOM PERSONA'
    return export[eh_b2c].copy(), export[eh_persona].copy(), export[~eh_b2c & ~eh_persona].copy()


def caminho_ssl(valor):
    """O certificado SSL do DB_SSL_CA, do jeito que vier no .env: sem a variável, o azure-mysql-ca.pem da pasta do
    projeto; vazia, sem SSL (None). Tira aspas e espaços sobrando, aceita \\ ou /, %VARIAVEL% e ~, e caminho relativo
    vale a partir da pasta do projeto (não da pasta de onde o Streamlit foi aberto)."""
    if valor is None:
        valor = "azure-mysql-ca.pem"
    # entre aspas duplas o dotenv lê o \a, \n, \t... de "C:\AppData\novo\tmp" como caracteres de controle:
    # um caminho nunca tem esses caracteres, então volta para a barra e a letra
    v = valor.translate({7: "\\a", 8: "\\b", 9: "\\t", 10: "\\n", 11: "\\v", 12: "\\f", 13: "\\r"}).strip()
    while len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].strip()
    v = v.strip("\"'").strip()
    if not v:
        return None
    v = os.path.expanduser(os.path.expandvars(v))
    if not os.path.isabs(v):
        v = os.path.join(PASTA_PROJETO, v)
    v = os.path.normpath(v)
    if not os.path.isfile(v):
        raise FileNotFoundError(
            f"Certificado SSL não encontrado: {v}. Confira o DB_SSL_CA do .env: sem aspas, por exemplo "
            "DB_SSL_CA=azure-mysql-ca.pem (arquivo na pasta do projeto) ou DB_SSL_CA=C:/pasta/azure-mysql-ca.pem")
    return v


@st.cache_resource
def engine():
    # DB_SSL_CA: sem a variável usa o certificado da Azure; vazia conecta sem SSL (banco local de teste)
    ssl_ca = caminho_ssl(os.environ.get("DB_SSL_CA"))
    args = {"use_pure": True, "auth_plugin": "mysql_native_password"}
    if ssl_ca:
        args["ssl_ca"] = ssl_ca
    return create_engine(
        URL.create("mysql+mysqlconnector", username=os.environ["DB_USER"], password=os.environ["DB_PASS"],
                   host=os.environ["DB_HOST"], port=int(os.environ.get("DB_PORT") or 3306)),
        connect_args=args,
        pool_pre_ping=True,
    )

# tarefas PICK/PACK e PACK em aberto das ordens Allocated e cliente da ordem (consultas no packed.py)
@st.cache_data(ttl=600)
def consulta_pick_pack(orders):
    with engine().connect() as conn:
        return packed.tarefas_abertas(conn, orders)


@st.cache_data(ttl=600)
def consulta_cliente(orders):
    with engine().connect() as conn:
        return packed.clientes(conn, orders)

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
def consulta_local_olpn(orders):
    """({Order: local atual dos cartons}, erro ou None)."""
    try:
        with engine().connect() as conn:
            return packed.local_por_order(packed.locais_olpn(conn, orders)), None
    except Exception as e:  # noqa: BLE001
        return {}, f"Local da OLPN: {e}"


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


def nova_coluna(df, nome, mascara=None, valores=None):
    """Cria a coluna como object (no pandas 3 o texto vira o tipo str, que recusa outros valores) e, se vier
    mascara/valores, preenche só essas linhas. Valor que faltar fica vazio (None)."""
    df[nome] = pd.Series(None, index=df.index, dtype=object)
    if mascara is not None and mascara.any():
        v = pd.Series(valores, index=df.index[mascara]) if not isinstance(valores, pd.Series) else valores
        df.loc[mascara, nome] = v.astype(object).where(v.notna(), None).to_numpy(dtype=object)


def aplicar_regras(df, just_pack=PACK_PUTWALL, formula=packed.formula, com_picked_nf=False, com_local_packing=False):
    """As regras de justificativa (B2C, ECOM PERSONA e B2B usam as mesmas; no B2B mudam a do Allocated em PACK,
    just_pack, e a fórmula SE do Packed que vai para a coluna Análise, formula; com_picked_nf traz o tempo picked -> NF).
    com_local_packing (B2B) põe na Análise das linhas Packing o local atual dos cartons (OLPN).
    Devolve (tabela, erro do activity tracking ou do picked -> NF, ou None)."""
    df = df.copy()
    tem_data_nf = 'Data NF' in df.columns
    df['Order'] = df['Order'].astype(str).str.strip().str.replace(r'\.0$', '', regex=True)

    allocated = df.loc[df['Status'] == 'Allocated', 'Order'].unique().tolist()
    tasks = consulta_pick_pack(allocated)
    tasks['Order'] = tasks['ORDER_ID'].astype(str).where(tasks['ORDER_ID'].astype(str).isin(allocated), tasks['ORIGINAL_ORDER_ID'].astype(str))
    tasks = tasks.sort_values('CREATED_TIMESTAMP', ascending=False).drop_duplicates('Order')  # task mais recente da ordem
    df = df.merge(tasks[['Order', 'TYPE_ID']].rename(columns={'TYPE_ID': 'Type'}), on='Order', how='left')
    df['Type'] = df['Type'].astype(object)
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
    nova_coluna(df, 'Tipo')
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
    if tem_data_nf:
        df.loc[packed_vazio() & df['Data NF'].isna(), ['Justificativa','Responsavel']] = ['Sem nota', 'Adidas']

    # 2. carton com 2 etiquetas, Meli/Netshoes, NF e Danfe OK e parado há mais de 1 h = Sem Marketplace
    pendentes = tuple(sorted(df.loc[packed_vazio(), 'Order'].unique()))
    cartons_packed = consulta_cartons(pendentes)
    df.loc[packed_vazio() & df['Order'].isin(packed.sem_marketplace(cartons_packed)),
           ['Justificativa','Responsavel']] = ['Sem Marketplace', 'Adidas']

    # 3. ficou mais de 1 h Packed sem NF (Data NF - packed > 1 h) e 1 peça = Impacto de nota
    if tem_data_nf and 'packed' in df.columns:
        horas = (df['Data NF'] - df['packed']).dt.total_seconds() / 3600   # tempo em Packed esperando a NF
        df.loc[packed_vazio() & (horas > 1) & (df['Peças'] == 1), ['Justificativa','Responsavel']] = ['Impacto de nota', 'Adidas']

    # 4. o resto: a consulta de deliveries + a fórmula SE da planilha vão para a coluna "Análise".
    #    Justificativa e Responsável ficam vazios por enquanto (falta definir o responsável de cada resultado).
    pendentes = tuple(sorted(df.loc[packed_vazio(), 'Order'].unique()))
    deliv, criteria_order, erro_criteria = consulta_deliveries(pendentes)
    analise = packed.analise_por_order(deliv, formula)
    resto = packed_vazio()
    nova_coluna(df, 'Análise', resto, df.loc[resto, 'Order'].map(analise).fillna('Não achado no banco'))
    # Criteria da última atividade da order no activity tracking (últimos 7 dias); vazia se não tem
    nova_coluna(df, 'Criteria Order', resto, df.loc[resto, 'Order'].map(criteria_order))

    # Shortage e Released: o que aconteceu no carton (OLPN) que teve shortage. Coluna só informativa:
    #   todas as peças cortadas = Shortage total (a gente roda); algum item picked/picking = Inventário
    eh_short = df['Status'].isin(['Shortage', 'Released'])
    short, erro_short = consulta_shortage_olpn(tuple(sorted(df.loc[eh_short, 'Order'].unique())))
    nova_coluna(df, 'Shortage OLPN', eh_short, df.loc[eh_short, 'Order'].map(short).fillna('Sem shortage no carton'))
    erro_criteria = erro_criteria or erro_short

    # (B2B) Packing: o local atual dos cartons (CURRENT_LOCATION da OLPN, pela order) vai para a Análise
    if com_local_packing:
        eh_packing = df['Status'] == 'Packing'
        if eh_packing.any():
            local, erro_local = consulta_local_olpn(tuple(sorted(df.loc[eh_packing, 'Order'].unique())))
            falta = packed.SEM_OLPN if erro_local is None else 'Local da OLPN não consultado (erro)'
            df.loc[eh_packing, 'Análise'] = df.loc[eh_packing, 'Order'].map(local).fillna(falta).to_numpy(dtype=object)
            erro_criteria = erro_criteria or erro_local

    # 5. (B2B) tempo entre o picked e a emissão da NF, nos Packed
    if com_picked_nf:
        eh_packed = df['Status'] == 'Packed'
        pnf, erro_pnf = consulta_picked_nf(tuple(sorted(df.loc[eh_packed, 'Order'].unique())))
        pnf = pnf.set_index('Order')
        for col in pnf.columns:
            nova_coluna(df, col, eh_packed, df.loc[eh_packed, 'Order'].map(pnf[col]))
        erro_criteria = erro_criteria or erro_pnf
    return df, erro_criteria


@st.cache_data(ttl=600, show_spinner="Aplicando as regras...")
def processar(conteudo):
    """Lê a planilha (bytes) e aplica as regras nas três abas. Fica em cache por 10 min (o mesmo tempo das
    consultas): trocar de página ou mexer nos filtros não refaz. Devolve {aba: tabela}, se tem Data NF, erro."""
    export = ler_planilha(conteudo)
    faltando = [c for c in COLUNAS_OBRIGATORIAS if c not in export.columns]
    if faltando:
        raise ValueError(f"a aba Export não tem as colunas: {', '.join(faltando)}")
    b2c, persona, b2b = separa_por_sla(export)
    b2c, e1 = aplicar_regras(b2c)
    persona, e2 = aplicar_regras(persona)
    b2b, e3 = aplicar_regras(b2b, PACK_AUDITORIA, packed.formula_b2b, com_picked_nf=True, com_local_packing=True)
    return {"B2C": b2c, "ECOM PERSONA": persona, "B2B": b2b}, 'Data NF' in export.columns, e1 or e2 or e3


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
    p = planilha()
    if p is None:
        return
    ABAS = p[0]
    for aba, (nome, dados) in zip(st.tabs(list(ABAS)), ABAS.items()):
        with aba:
            agrupamentos(dados, nome)


# ---------------------------------------------------------------- Página: consultar orders
# Uma caixa de orders para cada consulta; cada uma busca só a sua, com o seu botão e o seu Excel. Tudo só leitura.
CONSULTAS = {
    "b2b": ("Consulta B2B", "A Consulta1 (sql/consulta_b2b_deliveries.sql), uma linha por carton, com o IF do B2B.",
            consultas.consulta_b2b),
    "b2c": ("Consulta B2C", "A linha do tempo (sql/consulta_b2c_linha_tempo.sql), uma linha por order, com o IF do "
                            "B2C calculado nos cartons das deliveries.", consultas.consulta_b2c),
    "packed": ("Packed", "Os cartons das deliveries com os dois IFs (B2C e B2B). Por order, a Análise é a do IF que "
                         "vale para ela: B2C para os clientes Ecom (Meli, Magalu, Netshoes, Ecom, SAC...), B2B para o "
                         "resto.", consultas.consulta_packed),
    "packing_b2b": ("Packing B2B", "O local atual (current location) dos cartons (OLPN) da order: é o que vai na "
                                   "coluna Análise das linhas Packing da Tabela B2B.", consultas.consulta_packing_b2b),
    "marketplace": ("Marketplace", "Os cartons Ecom de 7000 a 7800 (etiquetas, Danfe, NF, minutos parado) e a regra Sem "
                                   "Marketplace: 2 etiquetas, Meli/Netshoes, NF e Danfe OK e parado há mais de 1 h.",
                    consultas.consulta_marketplace),
    "pickpack": ("Pick/Pack", "As tarefas PICK/PACK e PACK em aberto; a mais recente decide a justificativa do "
                              "Allocated.", consultas.consulta_pickpack),
    "atividades": ("Activity tracking", "O passo a passo do activity tracking dos últimos 7 dias e, por order, a "
                                        "última atividade e a última Criteria.", consultas.consulta_atividades),
    "alocacoes": ("Alocações (RFCM)", "Os status nas tabelas de alocação (Work Allocation e inventário), onde aparece "
                                      "o Ready for CM.", consultas.consulta_alocacoes),
    "shortage": ("Shortage OLPN", "Os cartons com shortage (totais por carton) e o resultado por order: total (a gente "
                                  "roda), inventário (item picked/picking) ou parcial.", consultas.consulta_shortage),
    "picked_nf": ("Picked → NF", "Fim da última tarefa PICK/PACK, emissão da NF e o tempo entre os dois.",
                  consultas.consulta_picked_nf),
    "cliente": ("Cliente", "Cliente, SLA e Canal de cada order (sql/cliente_order.sql), pelas mesmas regras da Consulta "
                           "B2B, com os campos de onde eles saem; e quantas orders por cliente.", consultas.consulta_cliente),
    "rastreio": ("Rastreio", "As etapas desde a liberação, as horas paradas e o passo a passo do activity tracking "
                             "(sql/rastreio_order.sql).", consultas.consulta_rastreio),
}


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
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for nome, d in _tabelas.items():
            # o Excel não aceita \ / ? * [ ] : no nome da aba, nem mais de 31 caracteres
            d.to_excel(w, sheet_name=re.sub(r'[\\/?*\[\]:]', '-', nome)[:31], index=False)
    return buf.getvalue()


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

