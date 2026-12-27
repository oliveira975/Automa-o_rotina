"""A planilha tratada, sem Streamlit nem Flask: os dois apps (rotina_01.py e app_flask.py) usam este módulo.

  ler_planilha     a aba Export (bytes do .xlsx)
  separa_por_sla   B2C (ECOM PURE / ECOM PP / SAC), ECOM PERSONA e B2B (o resto)
  aplicar_regras   Justificativa / Responsável e as colunas calculadas (as consultas ao banco estão no packed.py)
  processar        tudo junto: {aba: tabela}, se a planilha tem Data NF e o erro de alguma consulta
  agrupamentos     Justificativa x SLA e Cliente x Tipo (ordens e peças) de uma aba
  excel_abas       o Excel com as três abas
Tudo só leitura no banco.
"""
import io

import pandas as pd

import packed

COLUNAS_OBRIGATORIAS = ['Order', 'SLA', 'Status', 'Detalhe_Analise', 'Justificativa', 'Responsavel', 'Peças']
ABAS = ("B2C", "ECOM PERSONA", "B2B")
PACK_PUTWALL = 'Atraso operacional - Packing putwall'      # B2C e ECOM PERSONA
PACK_AUDITORIA = 'Atraso operacional - Packing auditoria'  # B2B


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


def nova_coluna(df, nome, mascara=None, valores=None):
    """Cria a coluna como object (no pandas 3 o texto vira o tipo str, que recusa outros valores) e, se vier
    mascara/valores, preenche só essas linhas. Valor que faltar fica vazio (None)."""
    df[nome] = pd.Series(None, index=df.index, dtype=object)
    if mascara is not None and mascara.any():
        v = pd.Series(valores, index=df.index[mascara]) if not isinstance(valores, pd.Series) else valores
        df.loc[mascara, nome] = v.astype(object).where(v.notna(), None).to_numpy(dtype=object)


# ---------------------------------------------------------------- consultas das regras (packed.py)
# Cada uma abre a sua conexão. As que falham sem parar as regras devolvem (resultado, erro).
def _pick_pack(engine, orders):
    with engine.connect() as conn:
        return packed.tarefas_abertas(conn, orders)


def _clientes(engine, orders):
    with engine.connect() as conn:
        return packed.clientes(conn, orders)


def _cartons(engine, orders):
    with engine.connect() as conn:
        return packed.cartons(conn, orders)


def _deliveries(engine, orders):
    """(deliveries com a Criteria de cada carton, {Order: Criteria da order}, erro do activity tracking ou None)."""
    with engine.connect() as conn:
        d = packed.deliveries(conn, orders)
        try:
            return packed.com_criteria(conn, d), packed.criteria_por_order(conn, orders), None
        except Exception as e:  # noqa: BLE001
            return d, {}, str(e)   # segue sem a regra B2C_LABEL e sem a Criteria da order


def _shortage_olpn(engine, orders):
    try:
        with engine.connect() as conn:
            return packed.shortage_olpn(conn, orders), None
    except Exception as e:  # noqa: BLE001
        return {}, f"Shortage no carton: {e}"


def _local_olpn(engine, orders):
    try:
        with engine.connect() as conn:
            return packed.local_por_order(packed.locais_olpn(conn, orders)), None
    except Exception as e:  # noqa: BLE001
        return {}, f"Local da OLPN: {e}"


def _picked_nf(engine, orders):
    try:
        with engine.connect() as conn:
            return packed.picked_nf(conn, orders), None
    except Exception as e:  # noqa: BLE001
        return packed.picked_nf(None, ()), f"Tempo picked → NF: {e}"


# ---------------------------------------------------------------- regras
def aplicar_regras(df, engine, just_pack=PACK_PUTWALL, formula=packed.formula, com_picked_nf=False,
                   com_local_packing=False):
    """As regras de justificativa (B2C, ECOM PERSONA e B2B usam as mesmas; no B2B mudam a do Allocated em PACK,
    just_pack, e a fórmula SE do Packed que vai para a coluna Análise, formula; com_picked_nf traz o tempo picked -> NF).
    com_local_packing (B2B) põe na Análise das linhas Packing o local atual dos cartons (OLPN).
    Devolve (tabela, erro do activity tracking, do picked -> NF, do shortage ou do local, ou None)."""
    df = df.copy()
    tem_data_nf = 'Data NF' in df.columns
    df['Order'] = df['Order'].astype(str).str.strip().str.replace(r'\.0$', '', regex=True)

    allocated = df.loc[df['Status'] == 'Allocated', 'Order'].unique().tolist()
    tasks = _pick_pack(engine, allocated)
    tasks['Order'] = tasks['ORDER_ID'].astype(str).where(tasks['ORDER_ID'].astype(str).isin(allocated), tasks['ORIGINAL_ORDER_ID'].astype(str))
    tasks = tasks.sort_values('CREATED_TIMESTAMP', ascending=False).drop_duplicates('Order')  # task mais recente da ordem
    df = df.merge(tasks[['Order', 'TYPE_ID']].rename(columns={'TYPE_ID': 'Type'}), on='Order', how='left')
    df['Type'] = df['Type'].astype(object)
    df.loc[df['Status'] != 'Allocated', 'Type'] = None

    clientes = _clientes(engine, df['Order'].unique().tolist())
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
    cartons_packed = _cartons(engine, pendentes)
    df.loc[packed_vazio() & df['Order'].isin(packed.sem_marketplace(cartons_packed)),
           ['Justificativa','Responsavel']] = ['Sem Marketplace', 'Adidas']

    # 3. ficou mais de 1 h Packed sem NF (Data NF - packed > 1 h) e 1 peça = Impacto de nota
    if tem_data_nf and 'packed' in df.columns:
        horas = (df['Data NF'] - df['packed']).dt.total_seconds() / 3600   # tempo em Packed esperando a NF
        df.loc[packed_vazio() & (horas > 1) & (df['Peças'] == 1), ['Justificativa','Responsavel']] = ['Impacto de nota', 'Adidas']

    # 4. o resto: a consulta de deliveries + a fórmula SE da planilha vão para a coluna "Análise".
    #    Justificativa e Responsável ficam vazios por enquanto (falta definir o responsável de cada resultado).
    pendentes = tuple(sorted(df.loc[packed_vazio(), 'Order'].unique()))
    deliv, criteria_order, erro_criteria = _deliveries(engine, pendentes)
    analise = packed.analise_por_order(deliv, formula)
    resto = packed_vazio()
    nova_coluna(df, 'Análise', resto, df.loc[resto, 'Order'].map(analise).fillna('Não achado no banco'))
    # Criteria da última atividade da order no activity tracking (últimos 7 dias); vazia se não tem
    nova_coluna(df, 'Criteria Order', resto, df.loc[resto, 'Order'].map(criteria_order))

    # Shortage e Released: o que aconteceu no carton (OLPN) que teve shortage. Coluna só informativa:
    #   todas as peças cortadas = Shortage total (a gente roda); algum item picked/picking = Inventário
    eh_short = df['Status'].isin(['Shortage', 'Released'])
    short, erro_short = _shortage_olpn(engine, tuple(sorted(df.loc[eh_short, 'Order'].unique())))
    nova_coluna(df, 'Shortage OLPN', eh_short, df.loc[eh_short, 'Order'].map(short).fillna('Sem shortage no carton'))
    erro_criteria = erro_criteria or erro_short

    # (B2B) Packing: o local atual dos cartons (CURRENT_LOCATION da OLPN, pela order) vai para a Análise
    if com_local_packing:
        eh_packing = df['Status'] == 'Packing'
        if eh_packing.any():
            local, erro_local = _local_olpn(engine, tuple(sorted(df.loc[eh_packing, 'Order'].unique())))
            falta = packed.SEM_OLPN if erro_local is None else 'Local da OLPN não consultado (erro)'
            df.loc[eh_packing, 'Análise'] = df.loc[eh_packing, 'Order'].map(local).fillna(falta).to_numpy(dtype=object)
            erro_criteria = erro_criteria or erro_local

    # 5. (B2B) tempo entre o picked e a emissão da NF, nos Packed
    if com_picked_nf:
        eh_packed = df['Status'] == 'Packed'
        pnf, erro_pnf = _picked_nf(engine, tuple(sorted(df.loc[eh_packed, 'Order'].unique())))
        pnf = pnf.set_index('Order')
        for col in pnf.columns:
            nova_coluna(df, col, eh_packed, df.loc[eh_packed, 'Order'].map(pnf[col]))
        erro_criteria = erro_criteria or erro_pnf
    return df, erro_criteria


def processar(conteudo, engine, ao_terminar=None):
    """Lê a planilha (bytes) e aplica as regras nas três abas. ao_terminar(aba) é chamada depois de cada aba (para
    a barra de andamento). Devolve ({aba: tabela}, se tem Data NF, erro de alguma consulta ou None).
    ValueError se faltar a aba Export ou alguma coluna obrigatória."""
    export = ler_planilha(conteudo)
    faltando = [c for c in COLUNAS_OBRIGATORIAS if c not in export.columns]
    if faltando:
        raise ValueError(f"a aba Export não tem as colunas: {', '.join(faltando)}")
    partes = dict(zip(ABAS, separa_por_sla(export)))
    opcoes = {"B2C": {}, "ECOM PERSONA": {},
              "B2B": dict(just_pack=PACK_AUDITORIA, formula=packed.formula_b2b, com_picked_nf=True, com_local_packing=True)}
    abas, erros = {}, []
    for aba in ABAS:
        abas[aba], erro = aplicar_regras(partes[aba], engine, **opcoes[aba])
        erros.append(erro)
        if ao_terminar:
            ao_terminar(aba)
    return abas, 'Data NF' in export.columns, next((e for e in erros if e), None)


# ---------------------------------------------------------------- telas e Excel
def agrupamentos(dados):
    """{título: tabela} com Justificativa x SLA e Cliente x Tipo (ordens e peças) de uma aba; vazio se a aba não
    tem linhas."""
    if dados.empty:
        return {}
    tipo = dados.assign(Tipo=dados['Tipo'].fillna('Sem peças'))
    return {
        "Justificativa por SLA": pd.crosstab(dados['Justificativa'].fillna('Sem justificativa'), dados['SLA'],
                                             margins=True, margins_name='Total'),
        "Cliente x Tipo: ordens": pd.crosstab(tipo['Cliente'], tipo['Tipo'], margins=True, margins_name='Total'),
        "Cliente x Tipo: peças": pd.pivot_table(tipo, index='Cliente', columns='Tipo', values='Peças', aggfunc='sum',
                                                fill_value=0, margins=True, margins_name='Total'),
    }


def excel_abas(abas):
    """Planilha com as 3 abas (B2C, ECOM PERSONA e B2B), com as regras aplicadas e sem a coluna do índice."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for nome, aba in abas.items():
            aba.to_excel(w, sheet_name=nome, index=False)
    return buf.getvalue()


def filtrar(dados, filtros):
    """As linhas cujos valores (como texto) estão nos escolhidos de cada coluna: {coluna: [valores]}."""
    for col, valores in filtros.items():
        if col in dados.columns and valores:
            dados = dados[dados[col].astype(str).isin(valores)]
    return dados


def colunas_para_filtro(dados, maximo=200):
    """As colunas com até `maximo` valores distintos (as que dá para filtrar por lista)."""
    return [c for c in dados.columns if dados[c].nunique() <= maximo]
