"""A planilha tratada, sem Streamlit nem Flask: os dois apps (rotina_01.py e app_flask.py) usam este módulo.

  ler_planilha     a aba Export (bytes do .xlsx)
  separa_por_sla   B2C (ECOM PURE / ECOM PP / SAC), ECOM PERSONA e B2B (o resto)
  aplicar_regras   Justificativa / Responsável e as colunas calculadas (as consultas ao banco estão no packed.py)
  processar        tudo junto: {aba: tabela}, se a planilha tem Data NF e o erro de alguma consulta
  agrupamentos     Justificativa x SLA e Cliente x Tipo (ordens e peças) de uma aba
  excel_abas       o Excel com as três abas
  ler_resumo       a planilha do dia para o Resumo do dia: os agrupamentos dela e, depois de
                   tratar_resumo (as regras, com o banco), os de justificativa (resumo, excel_resumo)
Tudo só leitura no banco.
"""
import io

import pandas as pd

import packed

COLUNAS_OBRIGATORIAS = ['Order', 'SLA', 'Status', 'Detalhe_Analise', 'Justificativa', 'Responsavel', 'Peças']
ABAS = ("B2C", "ECOM PERSONA", "B2B")
RESPONSAVEIS = ('Dhl', 'Adidas')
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


def grafia_responsavel(v):
    """"DHL" ou "dhl" viram "Dhl" (e o mesmo com Adidas); outro texto fica como está."""
    return next((r for r in RESPONSAVEIS if isinstance(v, str) and v.strip().lower() == r.lower()), v)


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


def _local_olpn(engine, orders):
    try:
        with engine.connect() as conn:
            return packed.local_por_order(packed.locais_olpn(conn, orders)), None
    except Exception as e:  # noqa: BLE001
        return {}, f"Local da OLPN: {e}"


def _falta_cm(engine, orders):
    if not orders:
        return {}, None
    try:
        with engine.connect() as conn:
            return packed.falta_cm(packed.olpns_tarefas(conn, orders)), None
    except Exception as e:  # noqa: BLE001
        return {}, f"RFCM / Held for CM: {e}"


# ---------------------------------------------------------------- regras
def aplicar_regras(df, engine, just_pack=PACK_PUTWALL, formula=packed.formula, com_local_packing=False):
    """As regras de justificativa (B2C, ECOM PERSONA e B2B usam as mesmas; no B2B mudam a do Allocated em PACK,
    just_pack, e a fórmula SE do Packed que vai para a coluna Análise, formula).
    com_local_packing (B2B) põe na Análise das linhas Packing o local atual dos cartons (OLPN).
    Devolve (tabela, erro do RFCM / Held for CM, do activity tracking ou do local da OLPN, ou None)."""
    df = df.copy()
    tem_data_nf = 'Data NF' in df.columns
    df['Order'] = df['Order'].astype(str).str.strip().str.replace(r'\.0$', '', regex=True)

    allocated = df.loc[df['Status'] == 'Allocated', 'Order'].unique().tolist()
    tasks = packed.tarefa_mais_recente(_pick_pack(engine, allocated))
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

    df.loc[vazio() & (df['Status'] == 'Allocated') & (df['Type'] == 'PICK/PACK'), ['Justificativa','Responsavel']] = ['Atraso Operacional - Picking', 'Dhl']
    df.loc[vazio() & (df['Status'] == 'Allocated') & (df['Type'] == 'PACK'), ['Justificativa','Responsavel']] = [just_pack, 'Dhl']

    # Allocated sem PICK/PACK e sem PACK abertas: sem OLPN = Ready for CM (RFCM); alguma OLPN sem tarefa = Held for CM
    resto = vazio() & (df['Status'] == 'Allocated')
    cm, erro_cm = _falta_cm(engine, df.loc[resto, 'Order'].unique().tolist())
    for just in (packed.RFCM, packed.HELD_CM):
        df.loc[resto & (df['Order'].map(cm) == just), ['Justificativa','Responsavel']] = [just, 'Dhl']

    df.loc[vazio() & (df['Status'] == 'Cancelled'), ['Justificativa','Responsavel']] = ['Pedido de Cancelamento', 'Adidas']

    df.loc[vazio() & (df['Status'] == 'Shortage'), ['Justificativa','Responsavel']] = ['Shortage', 'Dhl']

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

    # (B2B) Packing: o local atual dos cartons (CURRENT_LOCATION da OLPN, pela order) vai para a Análise
    if com_local_packing:
        eh_packing = df['Status'] == 'Packing'
        if eh_packing.any():
            local, erro_local = _local_olpn(engine, tuple(sorted(df.loc[eh_packing, 'Order'].unique())))
            falta = packed.SEM_OLPN if erro_local is None else 'Local da OLPN não consultado (erro)'
            df.loc[eh_packing, 'Análise'] = df.loc[eh_packing, 'Order'].map(local).fillna(falta).to_numpy(dtype=object)
            erro_criteria = erro_criteria or erro_local

    return df, ' | '.join(e for e in (erro_cm, erro_criteria) if e) or None


def processar(conteudo, engine, ao_terminar=None):
    """Lê a planilha (bytes) e aplica as regras nas três abas. ao_terminar(aba) é chamada depois de cada aba (para
    a barra de andamento). Devolve ({aba: tabela}, se tem Data NF, erro de alguma consulta ou None).
    ValueError se faltar a aba Export ou alguma coluna obrigatória."""
    export = ler_planilha(conteudo)
    faltando = [c for c in COLUNAS_OBRIGATORIAS if c not in export.columns]
    if faltando:
        raise ValueError(f"a aba Export não tem as colunas: {', '.join(faltando)}")
    return processar_tabela(export, engine, ao_terminar)


def processar_tabela(export, engine, ao_terminar=None):
    """O mesmo que processar, com a planilha já lida e com as colunas obrigatórias."""
    export = export[export['SLA'].notna() | export['Status'].notna()]   # sem o rodapé da exportação (Total, filtros)
    partes = dict(zip(ABAS, separa_por_sla(export)))
    opcoes = {"B2C": {}, "ECOM PERSONA": {},
              "B2B": dict(just_pack=PACK_AUDITORIA, formula=packed.formula_b2b, com_local_packing=True)}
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
                                                fill_value=0, margins=True, margins_name='Total').round(0).astype(int),
    }


# ---------------------------------------------------------------- Resumo do dia
ORDEM_STATUS = ['Released', 'Allocated', 'Shortage', 'Packing', 'Packed', 'Loaded', 'Shipped', 'Cancelled']
MEDIDAS = {"pedidos": "Pedidos", "pecas": "Peças"}
# título: (coluna das linhas, coluna das colunas)
GRUPOS_JUSTIFICATIVA = {   # só depois das regras (tratar_resumo)
    "Justificativa por SLA": ("Justificativa", "SLA"),
    "Justificativa por Status": ("Justificativa", "Status"),
    "Responsável por SLA": ("Responsavel", "SLA"),
    "Análise (Packed e Packing sem justificativa) por SLA": ("Análise", "SLA"),
    "Cliente por Status": ("Cliente", "Status"),
}
GRUPOS_RESUMO = {
    "Status por SLA": ("Status", "SLA"),
    "Canal por Status": ("canal", "Status"),
    "Data base por Status": ("Data base", "Status"),
    "Detalhe da análise por Status": ("Detalhe_Analise", "Status"),
    "Mono / Multi por Status": ("Tipo", "Status"),
}


def ler_resumo(conteudo):
    """A planilha do dia (bytes) em {"Geral", "B2C", "ECOM PERSONA", "B2B"}. Usa a aba Export; sem ela, junta as
    abas B2C, ECOM PERSONA e B2B (o Excel baixado do app); sem elas, a primeira com Order, SLA e Status. As outras colunas são opcionais. As linhas sem SLA e sem Status (o rodapé
    da exportação) ficam de fora. ValueError se nenhuma aba serve."""
    precisa = ['Order', 'SLA', 'Status']
    with pd.ExcelFile(io.BytesIO(conteudo), engine='openpyxl') as x:
        servem = [n for n in x.sheet_names if set(precisa) <= set(x.parse(n, nrows=0).columns)]
        if not servem:
            raise ValueError(f"nenhuma aba tem as colunas {', '.join(precisa)}")
        usar = ['Export'] if 'Export' in servem else [n for n in servem if n in ABAS] or servem[:1]
        lidas = [x.parse(n) for n in usar]
    return partes_do_resumo(lidas)


def partes_do_resumo(tabelas):
    """As tabelas (da planilha enviada ou da planilha tratada aberta no app) juntas e prontas para agrupar."""
    d = pd.concat([t for t in tabelas if not t.empty] or tabelas[:1], ignore_index=True)
    d = d[d['SLA'].notna() | d['Status'].notna()].copy()
    if 'Peças' in d.columns:
        d['Peças'] = pd.to_numeric(d['Peças'], errors='coerce')
        nova_coluna(d, 'Tipo')
        d.loc[d['Peças'] == 1, 'Tipo'] = 'Mono'
        d.loc[d['Peças'] > 1, 'Tipo'] = 'Multi'
    for c in {'Justificativa', 'Responsavel', 'Análise'} & set(d.columns):   # digitadas à mão: só espaços = vazio
        t = d[c].astype(object).where(d[c].notna(), '').astype(str).str.strip()
        d[c] = t.where(t != '', None)
    if 'Responsavel' in d.columns:   # planilha antiga ou digitada com DHL: conta junto com Dhl
        d['Responsavel'] = d['Responsavel'].map(grafia_responsavel).astype(object)
    if 'Data base' in d.columns:   # ano primeiro: a ordem do texto é a ordem das datas
        d['Data base'] = pd.to_datetime(d['Data base'], errors='coerce', format='mixed').dt.strftime('%Y-%m-%d')
    for c in {c for par in GRUPOS_RESUMO.values() for c in par} & set(d.columns):
        t = d[c].astype(object).where(d[c].notna(), '').astype(str).str.strip()
        d[c] = t.where(t != '', 'Vazio')
    return {"Geral": d, **dict(zip(ABAS, separa_por_sla(d)))}


def encurta_atraso(partes):
    """Na Agregação, "Atraso Operacional - Picking" vira só "Picking" (com ou sem espaços em volta do -). As outras
    justificativas ficam como estão."""
    return {nome: d.assign(Justificativa=d['Justificativa'].astype(object).replace(
                r'(?i)^\s*atraso\s+operacional\s*[-–]\s*(?=\S)', '', regex=True))
            if 'Justificativa' in d.columns else d for nome, d in partes.items()}


def ja_tratada(geral):
    """A planilha já passou pelas regras (o Excel baixado do app, com ou sem ajustes à mão)? A coluna Cliente só existe
    depois delas. Nesse caso é só agrupar: o que foi deixado vazio continua vazio."""
    return {'Justificativa', 'Responsavel', 'Cliente'} <= set(geral.columns)


def confere_tratada(geral):
    """ValueError se a planilha não tem justificativa nenhuma (é a do dia, que ainda não foi tratada)."""
    if not {'Justificativa', 'Responsavel'} <= set(geral.columns):
        raise ValueError("ela não tem as colunas Justificativa e Responsavel")
    if geral[['Justificativa', 'Responsavel']].isna().all(axis=None):
        raise ValueError("ela está sem nenhuma justificativa. Trate antes em Planilha tratada e envie o Excel baixado")


def tratar_resumo(geral, engine, ao_terminar=None):
    """As regras de justificativa (com o banco) na planilha do ler_resumo. A planilha do dia pode vir sem as colunas
    Justificativa, Responsavel, Detalhe_Analise e Peças: entram vazias. Devolve ({parte: tabela}, erro ou None)."""
    geral = geral.copy()
    for c in COLUNAS_OBRIGATORIAS:
        if c not in geral.columns:
            nova_coluna(geral, c)
    abas, _, erro = processar_tabela(geral, engine, ao_terminar)
    cheias = [d for d in abas.values() if not d.empty]
    return {"Geral": pd.concat(cheias, ignore_index=True) if cheias else geral, **abas}, erro


def resumo(dados, medida="pedidos", tratada=False):
    """{título: tabela} dos agrupamentos, em pedidos (linhas) ou em peças; só os que a planilha tem as colunas. Com
    tratada (depois das regras), os de justificativa vêm primeiro."""
    if dados.empty or (medida == "pecas" and 'Peças' not in dados.columns):
        return {}
    valor = dados['Peças'].fillna(0) if medida == "pecas" else pd.Series(1, index=dados.index)
    vazios = {'Justificativa': 'Sem justificativa', 'Responsavel': 'Sem responsável'}
    dados, tabelas = dados.assign(_valor=valor), {}
    for titulo, (linha, coluna) in {**(GRUPOS_JUSTIFICATIVA if tratada else {}), **GRUPOS_RESUMO}.items():
        if linha not in dados.columns or dados[linha].isna().all() and linha not in vazios:
            continue
        if linha != 'Análise':   # a Análise só existe nas linhas Packed/Packing: as outras ficam de fora
            dados[linha] = dados[linha].astype(object).where(dados[linha].notna(), vazios.get(linha, 'Vazio'))
        t = dados.pivot_table(index=linha, columns=coluna, values='_valor', aggfunc='sum', fill_value=0)
        t = t.round(0).astype(int)
        fluxo = lambda nomes: sorted(nomes, key=lambda s: (ORDEM_STATUS.index(s) if s in ORDEM_STATUS else 99, s))  # noqa: E731
        if coluna == 'Status':
            t = t[fluxo(t.columns)]
        t['Total'] = t.sum(axis=1)
        if linha == 'Status':
            t = t.loc[fluxo(t.index)]
        elif linha != 'Data base':   # as datas ficam da mais antiga para a mais nova
            t = t.sort_values('Total', ascending=False, kind='stable')
        t.loc['Total'] = t.sum()
        tabelas[titulo] = t
    return tabelas


def excel_resumo(partes, tratada=False):
    """Uma aba do Excel por parte e medida (B2C - Pedidos, B2C - Peças...), com as tabelas uma embaixo da outra."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for nome, dados in partes.items():
            for medida, rotulo in MEDIDAS.items():
                lin = 0
                for titulo, t in resumo(dados, medida, tratada).items():
                    aba = f"{nome} - {rotulo}"
                    pd.DataFrame([titulo]).to_excel(w, sheet_name=aba, startrow=lin, index=False, header=False)
                    t.rename_axis(columns=None).to_excel(w, sheet_name=aba, startrow=lin + 1)
                    lin += len(t) + 4
        if not w.sheets:
            pd.DataFrame().to_excel(w, sheet_name="Vazio")
    return buf.getvalue()


def excel_abas(abas):
    """Planilha com as 3 abas (B2C, ECOM PERSONA e B2B), com as regras aplicadas e sem a coluna do índice."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for nome, aba in abas.items():
            aba.to_excel(w, sheet_name=nome, index=False)
    return buf.getvalue()


VAZIO = "(vazio)"


def filtrar(dados, filtros):
    """As linhas cujos valores (como texto) estão nos escolhidos de cada coluna: {coluna: [valores]}. VAZIO escolhe as
    células sem valor."""
    for col, valores in filtros.items():
        if col in dados.columns and valores:
            vazia = dados[col].isna()
            dados = dados[(~vazia & dados[col].astype(str).isin(valores)) | (vazia & (VAZIO in valores))]
    return dados


def colunas_para_filtro(dados, maximo=200):
    """As colunas com até `maximo` valores distintos (as que dá para filtrar por lista)."""
    return [c for c in dados.columns if dados[c].nunique() <= maximo]
