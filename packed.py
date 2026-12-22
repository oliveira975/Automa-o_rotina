"""Regras do Status Packed, na ordem:
1. Data NF vazia                                                          -> Sem nota / Adidas        (no rotina_01.py)
2. carton com 2 etiquetas, Meli/Netshoes, NF e Danfe OK, parado há mais de 1 h -> Sem Marketplace / Adidas
3. mais de 1 h Packed sem NF (Data NF - packed) e 1 peça                 -> Impacto de nota / Adidas
4. o resto: consulta de deliveries + a fórmula SE da planilha -> coluna Análise (Justificativa e Responsável vazios por ora)
"""
import pandas as pd
from sqlalchemy import bindparam, text

ORG = 'BR_5078'

# ---------------------------------------------------------------- tarefas abertas e cliente (regras do Allocated e coluna Cliente)
# tarefas PICK/PACK e PACK em aberto (1000) das ordens, pela ORDER_ID ou ORIGINAL_ORDER_ID
SQL_TAREFAS = text("""
        SELECT ORDER_ID, ORIGINAL_ORDER_ID, TYPE_ID, CREATED_TIMESTAMP
        FROM default_pickpack.tsk_task_detail
        WHERE (ORDER_ID IN :orders OR ORIGINAL_ORDER_ID IN :orders)
          AND TYPE_ID IN ('PICK/PACK', 'PACK')
          AND STATUS = '1000'
    """).bindparams(bindparam('orders', expanding=True))

# cliente da ordem (mesma regra do CASE `Cliente` da query de deliveries, só a parte de Ecom)
SQL_CLIENTE = text("""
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
        WHERE ORG_ID = :org
          AND ORDER_ID IN :orders
    """).bindparams(bindparam('orders', expanding=True))


def tarefas_abertas(conn, orders):
    if not orders:
        return pd.DataFrame(columns=['ORDER_ID', 'ORIGINAL_ORDER_ID', 'TYPE_ID', 'CREATED_TIMESTAMP'])
    return pd.read_sql(SQL_TAREFAS, conn, params={'orders': list(orders)})


def clientes(conn, orders):
    if not orders:
        return pd.DataFrame(columns=['Order', 'Cliente'])
    return pd.read_sql(SQL_CLIENTE, conn, params={'org': ORG, 'orders': list(orders)})


# ---------------------------------------------------------------- 2. cartons (a query de cartons Packed, enxuta)
# Por carton: quantas etiquetas (documentos), se tem Danfe, se o pedido tem NF (nota) e há quantos minutos não é atualizado.
SQL_CARTONS = text("""
    SELECT olp.ORDER_ID, olp.OLPN_ID, olp.TRACKING_NUMBER, ord.EXT_DHL_CUST_ORD_REF,
           (SELECT COUNT(*) FROM default_pickpack.ppk_olpn_document od
             WHERE od.ORG_ID = :org AND od.OLPN_ID = olp.OLPN_ID) AS qty_etiqueta,
           EXISTS (SELECT 1 FROM default_pickpack.ppk_olpn_document od
                    WHERE od.ORG_ID = :org AND od.OLPN_ID = olp.OLPN_ID
                      AND od.DOCUMENT_TYPE = 'ADIDAS_DANFE_LABEL_EXT') AS tem_danfe,
           EXISTS (SELECT 1 FROM default_dcorder.dco_order_note nt
                    WHERE nt.ORDER_PK = ord.PK AND nt.NOTE_TEXT IS NOT NULL) AS tem_nf,
           TIMESTAMPDIFF(MINUTE, olp.UPDATED_TIMESTAMP, NOW()) AS min_parado
    FROM default_pickpack.ppk_olpn olp
    LEFT JOIN default_dcorder.dco_order ord ON ord.ORG_ID = olp.ORG_ID AND ord.ORDER_ID = olp.ORDER_ID
    WHERE olp.ORG_ID = :org
      AND olp.FACILITY_ID = :org
      AND olp.BUSINESS_UNIT_ID = 'CID000068'
      AND olp.STATUS >= '7000' AND olp.STATUS <= '7800'
      AND olp.ORDER_TYPE IN ('ZECO', 'PECO', 'SAC', 'PSAC')
      AND olp.ORDER_ID IN :orders
""").bindparams(bindparam('orders', expanding=True))

MARKETPLACE = {'VTX_ML': 'MELI', 'AM_ML_': 'MELI', 'VTX_MG': 'MAGALU', 'AM_MG_': 'MAGALU', 'VTX_NS': 'NETSHOES',
               'AM_NS_': 'NETSHOES', 'VTX_CN': 'CENTAURO', 'AM_CN_': 'CENTAURO', 'VTX_DF': 'DAFITI', 'AM_DF_': 'DAFITI'}
TRACKING = {'EL': 'LOGGI', 'EP': 'PATRUS', 'ET': 'TOTAL', 'EA': 'AZUL'}


def transportadora(tracking, ref):
    """Como o Transp da query: pelo prefixo do tracking; senão, pelo marketplace; senão REGULAR."""
    t = TRACKING.get(str(tracking or '')[:2])
    return t or MARKETPLACE.get(str(ref or '')[:6], 'REGULAR')


def cartons(conn, orders):
    if not orders:
        return pd.DataFrame(columns=['ORDER_ID', 'qty_etiqueta', 'Transp', 'Status', 'min_parado'])
    c = pd.read_sql(SQL_CARTONS, conn, params={'org': ORG, 'orders': list(orders)})
    c['ORDER_ID'] = c['ORDER_ID'].astype(str)
    c['Transp'] = [transportadora(t, r) for t, r in zip(c['TRACKING_NUMBER'], c['EXT_DHL_CUST_ORD_REF'])]
    nf, danfe = c['tem_nf'].astype(bool), c['tem_danfe'].astype(bool)
    c['Status'] = 'Sem NF'
    c.loc[nf & ~danfe, 'Status'] = 'Faturado sem Danfe'
    c.loc[nf & danfe, 'Status'] = 'OK'
    return c


def sem_marketplace(c):
    """Orders com algum carton: 2 etiquetas, Meli ou Netshoes, Status OK e parado há mais de 1 h."""
    ok = (c['qty_etiqueta'] == 2) & c['Transp'].isin(['MELI', 'NETSHOES']) & (c['Status'] == 'OK') & (c['min_parado'] > 60)
    return set(c.loc[ok, 'ORDER_ID'])


# ---------------------------------------------------------------- 4. deliveries (a query de deliveries, só o que a fórmula usa)
STATUS_ORDEM = {'0000': 'Created', '0500': 'Draft', '1000': 'Released', '1500': 'Work In Progress', '2090': 'Allocated',
                '7100': 'Packing', '7200': 'Packed', '7400': 'Staged', '7600': 'Manifested', '7800': 'Loaded',
                '8000': 'Shipped', '8590': 'Work Completed', '9000': 'Cancelled'}
# PIN, como na query de deliveries (Consulta1): destino num destes estados = Com PIN
ESTADOS_PIN = {'AM', 'AP', 'RR', 'RO', 'AC'}
STATUS_CARTON = {'0000': 'Initiated', '1000': 'Created', '6800': 'Picking', '7000': 'Picked', '7100': 'Packing',
                 '7200': 'Packed', '7600': 'Manifested', '7800': 'Loaded', '7900': 'PendingShipConfirm',
                 '8000': 'Shipped', '9000': 'Cancelled'}

SQL_DELIVERIES = text("""
    SELECT ord.ORDER_ID, ord.MINIMUM_STATUS, ord.MAXIMUM_STATUS, ord.BILLING_ACCOUNT_NUMBER, ord.SINGLE_UNIT_ORDER,
           ord.DESTINATION_ADDRESS_STATE, olpn.OLPN_ID, olpn.STATUS AS STATUS_OLPN, olpn.CURRENT_LOCATION_ID, olpn.CROSS_REFERENCE_LPN_ID
    FROM default_dcorder.dco_order ord
    LEFT JOIN default_pickpack.ppk_olpn olpn
           ON olpn.ORG_ID = ord.ORG_ID AND olpn.ORDER_ID = ord.ORDER_ID AND olpn.STATUS <> '9000'
    WHERE ord.ORG_ID = :org
      AND ord.ORDER_ID IN :orders
""").bindparams(bindparam('orders', expanding=True))


# A Criteria da última atividade de cada carton (activity tracking dos últimos dias). Limite de 1 min.
SQL_CRITERIA = text("""
    SELECT /*+ MAX_EXECUTION_TIME(60000) */ CONTAINER_ID, CRITERIA_ID, ACTIVITY_DATE_TIME
    FROM default_task.tsk_activity_tracking
    WHERE ORG_ID = :org
      AND CONTAINER_ID IN :cartons
      AND ACTIVITY_DATE_TIME >= :desde
""").bindparams(bindparam('cartons', expanding=True))


def com_criteria(conn, d, dias=7):
    """Põe em cada carton a coluna Criteria (a da atividade mais recente dele; vazia se não tem)."""
    d = d.copy()
    d['Criteria'] = ''
    cartons = sorted({c for c in d.get('Carton', pd.Series(dtype=str)) if c})
    if not cartons:
        return d
    desde = (pd.Timestamp.now('UTC').tz_localize(None) - pd.Timedelta(days=dias)).to_pydatetime().replace(microsecond=0)
    partes = [pd.read_sql(SQL_CRITERIA, conn, params={'org': ORG, 'cartons': cartons[i:i + 900], 'desde': desde})
              for i in range(0, len(cartons), 900)]
    a = pd.concat(partes, ignore_index=True)
    if a.empty:
        return d
    ultima = a.sort_values('ACTIVITY_DATE_TIME').groupby('CONTAINER_ID')['CRITERIA_ID'].last()
    d['Criteria'] = d['Carton'].map(ultima).fillna('').astype(str).str.strip()
    return d


SQL_CRITERIA_ORDER = text("""
    SELECT /*+ MAX_EXECUTION_TIME(60000) */ ORDER_ID, CRITERIA_ID, ACTIVITY_DATE_TIME
    FROM default_task.tsk_activity_tracking
    WHERE ORG_ID = :org
      AND ORDER_ID IN :orders
      AND ACTIVITY_DATE_TIME >= :desde
      AND CRITERIA_ID IS NOT NULL AND TRIM(CRITERIA_ID) <> ''
""").bindparams(bindparam('orders', expanding=True))


def criteria_por_order(conn, orders, dias=7):
    """{Order: Criteria da atividade mais recente da order nos últimos dias}. Order sem atividade fica de fora."""
    orders = sorted({str(o) for o in orders if o})
    if not orders:
        return {}
    desde = (pd.Timestamp.now('UTC').tz_localize(None) - pd.Timedelta(days=dias)).to_pydatetime().replace(microsecond=0)
    partes = [pd.read_sql(SQL_CRITERIA_ORDER, conn, params={'org': ORG, 'orders': orders[i:i + 900], 'desde': desde})
              for i in range(0, len(orders), 900)]
    a = pd.concat(partes, ignore_index=True)
    if a.empty:
        return {}
    a['ORDER_ID'] = a['ORDER_ID'].astype(str)
    return a.sort_values('ACTIVITY_DATE_TIME').groupby('ORDER_ID')['CRITERIA_ID'].last().astype(str).str.strip().to_dict()


def deliveries(conn, orders):
    """Uma linha por carton, com as colunas da query de deliveries que a fórmula usa."""
    if not orders:
        return pd.DataFrame()
    d = pd.read_sql(SQL_DELIVERIES, conn, params={'org': ORG, 'orders': list(orders)})
    txt = lambda s: s.fillna('').astype(str).str.strip()  # noqa: E731
    nf = txt(d['BILLING_ACCOUNT_NUMBER'])
    return pd.DataFrame({
        'Order': d['ORDER_ID'].astype(str),
        'Status Minimo Delivery': txt(d['MINIMUM_STATUS']).map(STATUS_ORDEM).fillna(''),
        'Status Maximo Delivery': txt(d['MAXIMUM_STATUS']).map(STATUS_ORDEM).fillna(''),
        'Nota Fiscal': nf.where(nf != '', 'Sem NF'),
        'Tipo de Pedido': d['SINGLE_UNIT_ORDER'].map(lambda v: 'Multi' if v == 0 else 'Single'),
        'Status Carton': txt(d['STATUS_OLPN']).map(STATUS_CARTON).fillna(''),
        'Carton': txt(d['OLPN_ID']),
        'Posicao Atual': txt(d['CURRENT_LOCATION_ID']),
        'Cross Reference': txt(d['CROSS_REFERENCE_LPN_ID']),
        'PIN': txt(d['DESTINATION_ADDRESS_STATE']).str.upper().isin(ESTADOS_PIN).map({True: 'Com PIN', False: 'Sem PIN'}),
    })


def formula(l):
    """A fórmula SE da planilha, na mesma ordem. J = Posicao Atual. O Excel compara texto sem diferenciar maiúsculas."""
    pos = str(l.get('Posicao Atual') or '').strip().upper()
    ini = lambda *ps: any(pos.startswith(p) for p in ps)  # noqa: E731
    eq = lambda campo, v: str(l.get(campo) or '').strip().lower() == v.lower()  # noqa: E731
    mn = lambda v: eq('Status Minimo Delivery', v)  # noqa: E731
    mx = lambda v: eq('Status Maximo Delivery', v)  # noqa: E731
    carton = lambda v: eq('Status Carton', v)  # noqa: E731
    sem_nf = eq('Nota Fiscal', 'Sem NF')
    regras = [
        (ini('HSP'), 'Shortage-Inventario'),
        (ini('PDDIVE'), 'Tratativa Adidas'),
        (ini('PDPPAG'), 'Agendamento'),
        (ini('PP-AGE'), 'Agendamento'),
        (ini('PDMRKT'), 'Aguardando MKTP'),
        (ini('PD-MEL'), 'PD Meli Expedição'),
        (ini('PDAGNF'), "PD's de NF -Putwall"),
        (ini('GP'), "Em Gaylord's de Expedição"),
        (eq('Tipo de Pedido', 'Multi') and carton('Picked') and pos == '' and str(l.get('Cross Reference') or '').strip() != '',
         'Retirado-Falta dar pack'),
        (mn('Released') and mx('Released') and carton('Created'), 'Shortage-Inventario'),
        (ini('SAC'), 'PD de SAC Expedição'),
        (ini('PC'), 'Impressoras PutWall'),
        (ini('PB'), 'Impressoras PutWall'),
        # a última atividade do carton foi na impressora de etiqueta B2C (pode não ter posição PC/PB)
        (str(l.get('Criteria') or '').strip().upper() == 'B2C_LABEL', 'Impressoras PutWall'),
        (ini('PW') and carton('Picking'), 'Cub´s PutWall Pendente de consolidação'),
        (ini('PW') and carton('Picked') and sem_nf, 'Cub´s PutWall Picked Sem NF'),
        (ini('PW') and carton('Picked'), 'Cub´s PutWall Picked Com NF'),
        (ini('PDAGRA'), 'Pedido cancelado'),
        (ini('PDCANC'), 'Pedido cancelado'),
        (mn('Packed') and mx('Packed') and not sem_nf and eq('Tipo de Pedido', 'Single'), 'Induzir Na PaPer Pro'),
        (mn('Packed') and not sem_nf, 'Packed - Sem local (Com NF)'),
        (mn('Packed') and sem_nf, 'Sem nota-Adidas'),
        (mn('Allocated') or mn('Packing'), 'Validar-Tote/Tarefa'),
        (mn('Loaded'), 'Pedido Finalizado'),
        (mn('Created'), 'Gerar-Planejamento'),
        (mn('Released') and not mx('Released'), 'Shortage-Inventario'),
        (mn('Cancelled'), 'Pedido cancelado'),
        (mn('Shipped'), 'Pedido Entregue'),
        (mn('Released') and mx('Released'), 'Gerar-Planejamento'),
        (mn('Pedido de cancelamento'), 'Pedido cancelado'),
    ]
    for cond, rotulo in regras:
        if cond:
            return rotulo
    return '-'


# ---------------------------------------------------------------- 5. tempo picked -> NF (B2B)
# Data Picked = fim da última tarefa PICK/PACK concluída (8000), em horário de Brasília (-3 h);
# Data NF = NF_ISSUE_DATE das notas CO da order original. Igual à query da linha do tempo da order.
SQL_PICKED_NF = text("""
    SELECT ord.ORDER_ID,
           (SELECT DATE_SUB(MAX(t.ACTUAL_END_TIME), INTERVAL 3 HOUR)
              FROM default_pickpack.tsk_task_detail t
             WHERE t.ORG_ID = :org AND t.FACILITY_ID = :org AND t.TYPE_ID = 'PICK/PACK' AND t.STATUS = '8000'
               AND t.ORDER_ID = ord.ORDER_ID) AS DATA_PICKED,
           (SELECT MAX(STR_TO_DATE(SUBSTR(n.NOTE_TEXT, 15, 19), '%Y-%m-%dT%H:%i:%s'))
              FROM default_dcorder.dco_original_order oord
              JOIN default_dcorder.dco_original_order_notes n
                ON n.ORIGINAL_ORDER_PK = oord.PK AND n.ORG_ID = oord.ORG_ID AND n.FACILITY_ID = oord.FACILITY_ID
               AND n.NOTE_TYPE_ID = 'CO' AND n.NOTE_TEXT LIKE 'NF_ISSUE_DATE=%'
             WHERE oord.ORIGINAL_ORDER_ID = ord.ORDER_ID AND oord.ORG_ID = ord.ORG_ID
               AND oord.FACILITY_ID = ord.FACILITY_ID) AS DATA_NF
    FROM default_dcorder.dco_order ord
    WHERE ord.ORG_ID = :org
      AND ord.ORDER_ID IN :orders
""").bindparams(bindparam('orders', expanding=True))


def texto_tempo(segundos):
    """12345 s -> '0 dias 3 horas 25 minutos' (como o tempo_picked_nf da query)."""
    if pd.isna(segundos):
        return None
    s = int(segundos)
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    return (f"{d} {'dia' if d == 1 else 'dias'} {h} {'hora' if h == 1 else 'horas'} "
            f"{m} {'minuto' if m == 1 else 'minutos'}")


def picked_nf(conn, orders):
    """Por order: Data Picked, Data NF (do banco) e o tempo entre os dois (sem sinal, como na query)."""
    cols = ['Order', 'Data Picked', 'Data NF Banco', 'Tempo Picked → NF']
    if not orders:
        return pd.DataFrame(columns=cols)
    d = pd.read_sql(SQL_PICKED_NF, conn, params={'org': ORG, 'orders': list(orders)})
    picked, nf = pd.to_datetime(d['DATA_PICKED']), pd.to_datetime(d['DATA_NF'])
    return pd.DataFrame({
        'Order': d['ORDER_ID'].astype(str),
        'Data Picked': picked,
        'Data NF Banco': nf,
        'Tempo Picked → NF': (nf - picked).abs().dt.total_seconds().map(texto_tempo),
    })[cols]


def formula_b2b(l):
    """A fórmula SE do B2B, na mesma ordem. Só olha a order (status mínimo/máximo, PIN e NF), não o carton."""
    eq = lambda campo, v: str(l.get(campo) or '').strip().lower() == v.lower()  # noqa: E731
    mn = lambda v: eq('Status Minimo Delivery', v)  # noqa: E731
    mx = lambda v: eq('Status Maximo Delivery', v)  # noqa: E731
    regras = [
        (mn('Allocated') or mn('Packing'), 'Em operação'),
        (mn('Loaded'), 'Pedido Finalizado'),
        (mn('Packed'), 'Pedido Finalizado'),
        (eq('PIN', 'Com PIN'), 'Validar PIN'),
        (mn('Released') and not mx('Released'), 'Shortage'),
        (mn('Cancelled'), 'Pedido Cancelado'),
        (mn('Released') and mx('Released'), 'Gerar'),
        (eq('Nota Fiscal', 'Sem NF'), 'Sem Nota'),
    ]
    for cond, rotulo in regras:
        if cond:
            return rotulo
    return 'Pedido Finalizado'


def analise_por_order(d, formula=formula):
    """A fórmula em cada carton; a order fica com os resultados distintos dos cartons, juntos por ' / '."""
    if d.empty:
        return {}
    d = d.assign(Analise=[formula(r) for r in d.to_dict('records')])
    return d.groupby('Order')['Analise'].apply(lambda s: ' / '.join(dict.fromkeys(s))).to_dict()


# ---------------------------------------------------------------- 6. shortage no carton (Shortage e Released)
# Em duas consultas leves, em lotes, para não varrer a ppk_olpn_detail (tabela grande):
#   1. os cartons da order com shortage: linha do carton com SHORTED_QUANTITY > 0, ou o SHORTED_OLPN_ID da linha da
#      order. Só pela ORDER_ID e com UNION (um OR entre colunas faria o MySQL ler a tabela inteira).
#   2. os totais de cada um desses cartons, somados no banco: uma linha por carton, não uma por item.
# Limite de 1 min por consulta.
SQL_SHORTAGE_CARTONS = text("""
    SELECT /*+ MAX_EXECUTION_TIME(60000) */ d.ORDER_ID, d.OLPN_ID
    FROM default_pickpack.ppk_olpn_detail d
    WHERE d.ORG_ID = :org AND d.ORDER_ID IN :orders AND d.SHORTED_QUANTITY > 0
    UNION
    SELECT l.ORDER_ID, l.SHORTED_OLPN_ID
    FROM default_dcorder.dco_order_line l
    WHERE l.ORG_ID = :org AND l.ORDER_ID IN :orders AND l.SHORTED_OLPN_ID IS NOT NULL
""").bindparams(bindparam('orders', expanding=True))

# status da linha do carton que contam como "teve picking": Picking (6800) e Picked (7000)
SQL_SHORTAGE_TOTAIS = text("""
    SELECT /*+ MAX_EXECUTION_TIME(60000) */ d.OLPN_ID,
           SUM(COALESCE(d.INITIAL_QUANTITY, 0)) AS inicial,
           SUM(COALESCE(d.PICKED_QUANTITY, 0))  AS separado,
           SUM(COALESCE(d.SHORTED_QUANTITY, 0)) AS cortado,
           SUM(d.STATUS IN ('6800', '7000'))    AS itens_picking
    FROM default_pickpack.ppk_olpn_detail d
    WHERE d.ORG_ID = :org AND d.OLPN_ID IN :olpns
    GROUP BY d.OLPN_ID
""").bindparams(bindparam('olpns', expanding=True))

SHORTAGE_TOTAL = 'Shortage total (a gente roda)'
SHORTAGE_INVENTARIO = 'Inventário (item picked/picking)'
SHORTAGE_PARCIAL = 'Shortage parcial (sem picking)'
LOTE_SHORTAGE = 500


def classifica_cartons(t):
    """Por carton (totais): algum item separado ou em Picking/Picked -> Inventário; nada separado e tudo cortado
    -> total; senão parcial."""
    num = lambda c: pd.to_numeric(t[c], errors='coerce').fillna(0)  # noqa: E731
    inventario = (num('separado') > 0) | (num('itens_picking') > 0)
    total = (num('inicial') > 0) & (num('cortado') >= num('inicial'))
    r = pd.Series(SHORTAGE_PARCIAL, index=t.index, dtype=object)
    r[total] = SHORTAGE_TOTAL
    r[inventario] = SHORTAGE_INVENTARIO
    return r


def shortage_cartons(conn, orders):
    """Os cartons com shortage das orders, com os totais (inicial, separado, cortado, itens em picking) e o
    resultado de cada carton (coluna Resultado). Vazio se nenhuma order tem carton com shortage."""
    cols = ['Order', 'Carton', 'inicial', 'separado', 'cortado', 'itens_picking', 'Resultado']
    orders = sorted({str(o) for o in orders if o})
    if not orders:
        return pd.DataFrame(columns=cols)
    partes = [pd.read_sql(SQL_SHORTAGE_CARTONS, conn, params={'org': ORG, 'orders': orders[i:i + LOTE_SHORTAGE]})
              for i in range(0, len(orders), LOTE_SHORTAGE)]
    cartons = pd.concat(partes, ignore_index=True).dropna(subset=['OLPN_ID'])
    if cartons.empty:
        return pd.DataFrame(columns=cols)
    cartons = cartons.assign(ORDER_ID=cartons['ORDER_ID'].astype(str), OLPN_ID=cartons['OLPN_ID'].astype(str))
    olpns = sorted(cartons['OLPN_ID'].unique())
    totais = pd.concat([pd.read_sql(SQL_SHORTAGE_TOTAIS, conn, params={'org': ORG, 'olpns': olpns[i:i + 900]})
                        for i in range(0, len(olpns), 900)], ignore_index=True)
    if totais.empty:
        return pd.DataFrame(columns=cols)
    totais = totais.assign(OLPN_ID=totais['OLPN_ID'].astype(str))
    totais['Resultado'] = classifica_cartons(totais)
    m = cartons.drop_duplicates().merge(totais, on='OLPN_ID', how='inner')
    return m.rename(columns={'ORDER_ID': 'Order', 'OLPN_ID': 'Carton'})[cols]


def shortage_por_order(m):
    """{Order: resultado} a partir de shortage_cartons. Com vários cartons: Inventário se algum for Inventário;
    total se todos forem total; senão parcial."""
    if m.empty:
        return {}
    g = m.groupby('Order')['Resultado']
    tem_inv = g.apply(lambda s: (s == SHORTAGE_INVENTARIO).any())
    so_total = g.apply(lambda s: (s == SHORTAGE_TOTAL).all())
    res = pd.Series(SHORTAGE_PARCIAL, index=tem_inv.index, dtype=object)
    res[so_total] = SHORTAGE_TOTAL
    res[tem_inv] = SHORTAGE_INVENTARIO
    return res.to_dict()


def shortage_olpn(conn, orders):
    """{Order: resultado do shortage no carton}. Order sem carton com shortage fica de fora."""
    return shortage_por_order(shortage_cartons(conn, orders))


# ---------------------------------------------------------------- 7. alocações da order (só para consulta; ex.: Ready for CM)
# status das alocações nas duas tabelas de alocação, com o texto do status. Não entra em regra nenhuma.
SQL_ALOCACOES = text("""
    SELECT 'Work Allocation (wr_allocation)' AS Tabela, a.ORDER_ID, a.ORIGINAL_ORDER_ID, a.STATUS_ID AS Status,
           s.DESCRIPTION AS Descricao, COUNT(*) AS Linhas, MAX(a.UPDATED_TIMESTAMP) AS Atualizada
    FROM default_workrelease.wr_allocation a
    LEFT JOIN (SELECT ALLOCATION_STATUS_ID, MIN(DESCRIPTION) AS DESCRIPTION
                 FROM default_workrelease.wr_allocation_status GROUP BY ALLOCATION_STATUS_ID) s
           ON s.ALLOCATION_STATUS_ID = a.STATUS_ID
    WHERE a.ORG_ID = :org AND (a.ORDER_ID IN :orders OR a.ORIGINAL_ORDER_ID IN :orders)
    GROUP BY 1, 2, 3, 4, 5
    UNION ALL
    SELECT 'Inventário (dci_allocation)', a.ORDER_ID, a.ORIGINAL_ORDER_ID, a.STATUS, s.DESCRIPTION, COUNT(*),
           MAX(a.UPDATED_TIMESTAMP)
    FROM default_dcinventory.dci_allocation a
    LEFT JOIN (SELECT STATUS, MIN(DESCRIPTION) AS DESCRIPTION
                 FROM default_dcinventory.dci_allocation_status GROUP BY STATUS) s
           ON s.STATUS = a.STATUS
    WHERE a.ORG_ID = :org AND (a.ORDER_ID IN :orders OR a.ORIGINAL_ORDER_ID IN :orders)
    GROUP BY 1, 2, 3, 4, 5
""").bindparams(bindparam('orders', expanding=True))


def alocacoes(conn, orders):
    """Uma linha por order, tabela e status de alocação, com a descrição do status e quantas linhas."""
    orders = sorted({str(o) for o in orders if o})
    if not orders:
        return pd.DataFrame(columns=['Order', 'Tabela', 'Status', 'Descricao', 'Linhas', 'Atualizada'])
    a = pd.read_sql(SQL_ALOCACOES, conn, params={'org': ORG, 'orders': orders})
    a['Order'] = a['ORDER_ID'].astype(str).where(a['ORDER_ID'].astype(str).isin(orders), a['ORIGINAL_ORDER_ID'].astype(str))
    return a[['Order', 'Tabela', 'Status', 'Descricao', 'Linhas', 'Atualizada', 'ORDER_ID']]


# ---------------------------------------------------------------- 8. activity tracking da order (só para consulta)
# Cada leitura, movimento e mudança de status das orders nos últimos dias, em horário de Brasília. Limite de 1 min.
SQL_ATIVIDADES = text("""
    SELECT /*+ MAX_EXECUTION_TIME(60000) */ a.ORDER_ID AS `Order`,
           DATE_SUB(a.ACTIVITY_DATE_TIME, INTERVAL 3 HOUR) AS `Quando`,
           a.TRANSACTION_TYPE_ID AS `Transação`, a.CRITERIA_ID AS `Criteria`,
           a.OLD_STATUS AS `Status antes`, a.NEW_STATUS AS `Status depois`, a.CONTAINER_ID AS `Container`,
           a.SOURCE_LOCATION_ID AS `De`, a.TARGET_LOCATION_ID AS `Para`, a.USER_ID AS `Usuário`, a.TASK_ID AS `Tarefa`
    FROM default_task.tsk_activity_tracking a
    WHERE a.ORG_ID = :org AND a.ORDER_ID IN :orders AND a.ACTIVITY_DATE_TIME >= :desde
    ORDER BY a.ORDER_ID, a.ACTIVITY_DATE_TIME
""").bindparams(bindparam('orders', expanding=True))


def atividades(conn, orders, dias=7):
    """O activity tracking das orders nos últimos dias, uma linha por atividade."""
    orders = sorted({str(o) for o in orders if o})
    if not orders:
        return pd.DataFrame()
    desde = (pd.Timestamp.now('UTC').tz_localize(None) - pd.Timedelta(days=dias)).to_pydatetime().replace(microsecond=0)
    a = pd.read_sql(SQL_ATIVIDADES, conn, params={'org': ORG, 'orders': orders, 'desde': desde})
    return a.assign(Order=a['Order'].astype(str))


# ---------------------------------------------------------------- 9. local atual da OLPN (Packing do B2B)
# Os cartons (OLPN) da order, pela ORDER_ID, sem os cancelados, com o local onde estão agora (CURRENT_LOCATION_ID e
# CURRENT_LOCATION_TYPE da ppk_olpn). No B2B o local vai para a coluna Análise das linhas Packing.
SQL_LOCAL_OLPN = text("""
    SELECT olpn.ORDER_ID, olpn.OLPN_ID, olpn.STATUS, olpn.CURRENT_LOCATION_ID, olpn.CURRENT_LOCATION_TYPE,
           olpn.LAST_LOCATION_ID, olpn.UPDATED_TIMESTAMP
    FROM default_pickpack.ppk_olpn olpn
    WHERE olpn.ORG_ID = :org AND olpn.ORDER_ID IN :orders AND olpn.STATUS <> '9000'
""").bindparams(bindparam('orders', expanding=True))
SEM_LOCAL = 'Sem local'
SEM_OLPN = 'Sem OLPN no banco'


def locais_olpn(conn, orders):
    """Uma linha por carton das orders: status, local atual, tipo do local, último local e quando mudou (Brasília)."""
    cols = ['Order', 'Carton', 'Status Carton', 'Local atual', 'Tipo do local', 'Último local', 'Atualizado']
    orders = sorted({str(o) for o in orders if o})
    if not orders:
        return pd.DataFrame(columns=cols)
    d = pd.concat([pd.read_sql(SQL_LOCAL_OLPN, conn, params={'org': ORG, 'orders': orders[i:i + 900]})
                   for i in range(0, len(orders), 900)], ignore_index=True)
    txt = lambda s: s.fillna('').astype(str).str.strip()  # noqa: E731
    return pd.DataFrame({
        'Order': d['ORDER_ID'].astype(str),
        'Carton': txt(d['OLPN_ID']),
        'Status Carton': txt(d['STATUS']).map(lambda v: STATUS_CARTON.get(v, v)),
        'Local atual': txt(d['CURRENT_LOCATION_ID']),
        'Tipo do local': txt(d['CURRENT_LOCATION_TYPE']),
        'Último local': txt(d['LAST_LOCATION_ID']),
        'Atualizado': pd.to_datetime(d['UPDATED_TIMESTAMP']) - pd.Timedelta(hours=3),
    })[cols]


def local_por_order(d):
    """{Order: local atual dos cartons}: 'LOCAL (tipo)' de cada carton, os distintos juntos por ' / ';
    carton sem local = 'Sem local'. Order sem carton fica de fora (vira 'Sem OLPN no banco')."""
    if d.empty:
        return {}
    tipo = d['Tipo do local'].where(d['Tipo do local'] == '', ' (' + d['Tipo do local'] + ')')
    texto = (d['Local atual'] + tipo).where(d['Local atual'] != '', SEM_LOCAL)
    return texto.groupby(d['Order']).apply(lambda s: ' / '.join(dict.fromkeys(s))).to_dict()
