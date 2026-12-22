"""Popula um MySQL LOCAL de teste com as tabelas que o rotina_01.py e o packed.py consultam, a partir das ordens da planilha.

Dados inventados (sorteio com semente fixa), só para exercitar a automação:
  default_pickpack.tsk_task_detail     -> tasks PICK/PACK e PACK das ordens Allocated
  default_dcorder.dco_order            -> tipo/referência (coluna Cliente) e status/NF da ordem (deliveries)
  default_dcorder.dco_order_note       -> nota fiscal da ordem (regra Sem Marketplace)
  default_pickpack.ppk_olpn            -> cartons das ordens Packed (posição, status, tracking)
  default_pickpack.ppk_olpn_document   -> etiquetas e Danfe de cada carton
  default_task.tsk_activity_tracking   -> última Criteria de cada carton (B2C_LABEL) e de cada order

Uso (banco do container rotina-v330-mysql-teste, porta 3307):
  .venv\\Scripts\\python.exe banco_teste.py
"""
import random

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

PLANILHA = "Base Justificativa peças.xlsx"
ORG = "BR_5078"
eng = create_engine(URL.create("mysql+mysqlconnector", username="root", password="teste", host="127.0.0.1", port=3307),
                    connect_args={"use_pure": True})

rnd = random.Random(330)
agora = pd.Timestamp.now().floor("s")
min_atras = lambda a, b: (agora - pd.Timedelta(minutes=rnd.randint(a, b))).to_pydatetime()  # noqa: E731

ordens = pd.read_excel(PLANILHA, engine="openpyxl", sheet_name="Export")
ordens["Order"] = ordens["Order"].astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
ordens = ordens[ordens["Order"].str.fullmatch(r"\d+")]   # tira o rodapé do export ("Total", "Filtros aplicados...")
ordens["SLA"] = ordens["SLA"].astype(str).str.strip().str.upper()
ordens = ordens.drop_duplicates("Order")

# ---------------------------------------------------------------- tsk_task_detail
# ~75% das Allocated têm task em aberto (STATUS 1000); algumas com task antiga e/ou fechada
tasks = []
for o in ordens.loc[ordens["Status"] == "Allocated", "Order"]:
    if rnd.random() > 0.75:
        continue
    order_id, original = (f"{o}-1", o) if rnd.random() < 0.10 else (o, None)   # 10% casam pelo ORIGINAL_ORDER_ID
    tipo = rnd.choice(["PICK/PACK", "PICK/PACK", "PACK"])
    tasks.append((order_id, original, tipo, "1000", min_atras(1, 3000)))
    if rnd.random() < 0.15:   # task mais antiga de outro tipo: a rotina deve ficar com a mais recente
        tasks.append((order_id, original, "PACK" if tipo == "PICK/PACK" else "PICK/PACK", "1000", min_atras(7000, 8000)))
    if rnd.random() < 0.10:   # task já fechada: não pode aparecer
        tasks.append((order_id, original, "PACK", "9000", agora.to_pydatetime()))

# ---------------------------------------------------------------- dco_order (+ nota)
PREFIXOS = ["VTX_ML", "AM_ML_", "VTX_MG", "AM_MG_", "VTX_NS", "AM_NS_", "VTX_CN", "AM_CN_", "VTX_DF", "AM_DF_"]
STATUS_COD = {"Allocated": "2090", "Packed": "7200", "Packing": "7100", "Released": "1000",
              "Shortage": "1000", "Cancelled": "9000"}
dco, notas, pk = [], [], 0
for o, sla, status, pecas in ordens[["Order", "SLA", "Status", "Peças"]].itertuples(index=False):
    if rnd.random() > 0.95:
        continue
    pk += 1
    org = "BR_9999" if rnd.random() < 0.02 else ORG   # de outra org: não pode aparecer
    if sla == "SAC":
        tipo, ref = rnd.choice(["SAC", "PSAC"]), f"SAC{o}"
    elif sla == "ECOM PERSONA":
        tipo, ref = "PECO", f"VTX_{o}"
    elif sla in ("ECOM PURE", "ECOM PP"):
        # ECOM PP vem dos marketplaces; mais Meli/Netshoes para exercitar a regra Sem Marketplace
        tipo = "ZECO"
        ref = f"{rnd.choice(PREFIXOS[:6] + PREFIXOS)}{o}" if sla == "ECOM PP" else f"VTX_{o}"
    else:
        tipo, ref = rnd.choice(["ZFRA", "ZWHS", "ZKEY"]), f"B2B{o}"
    cod = STATUS_COD.get(status, "1000")
    minimo, maximo = cod, cod
    if status == "Packed":   # nem toda Packed está inteira em Packed
        minimo, maximo = rnd.choices([("7200", "7200"), ("7200", "7800"), ("2090", "7200"), ("7100", "7200")],
                                     weights=[6, 2, 1, 1])[0]
    tem_nf = rnd.random() < 0.8
    nf = f"{rnd.randint(100000, 999999)}" if tem_nf else None
    unidades = 1 if pd.isna(pecas) or pecas <= 1 else 0
    estado = rnd.choice(["SP"] * 6 + ["RJ", "MG", "PR", "AM", "RO", "AC"])   # AM/AP/RR/RO/AC = Com PIN
    dco.append((pk, org, o, tipo, ref, minimo, maximo, nf, unidades, estado))
    if tem_nf:
        notas.append((pk, f"NF {nf}"))

# ---------------------------------------------------------------- picked e NF da order original (tempo picked -> NF, B2B)
# Packed: tarefa PICK/PACK concluída (8000, ACTUAL_END_TIME em UTC) e, em ~85%, nota NF_ISSUE_DATE de 10 min a 2 dias depois
packed_set = set(ordens.loc[ordens["Status"] == "Packed", "Order"])
originais, notas_originais, concluidas = [], [], []
for d in dco:
    if d[1] != ORG or d[2] not in packed_set:
        continue
    fim = pd.Timestamp(min_atras(600, 60 * 24 * 4))   # horário de Brasília
    concluidas.append((d[2], None, "PICK/PACK", "8000", (fim - pd.Timedelta(hours=1)).to_pydatetime(),
                       ORG, ORG, (fim + pd.Timedelta(hours=3)).to_pydatetime()))
    originais.append((d[0], d[2], ORG, ORG))
    notas_originais.append((d[0], ORG, ORG, "CO", f"NF_NUMBER ={d[7] or ''}"))
    if rnd.random() < 0.85:
        nf_em = fim + pd.Timedelta(minutes=rnd.randint(10, 60 * 48))
        notas_originais.append((d[0], ORG, ORG, "CO", f"NF_ISSUE_DATE={nf_em:%Y-%m-%dT%H:%M:%S}"))

# ---------------------------------------------------------------- shortage no carton (Shortage e Released)
# ppk_olpn_detail: linhas (itens) dos cartons; dco_order_line aponta o carton do shortage (SHORTED_OLPN_ID)
# casos: total (tudo cortado, nada separado), inventário (um item picked/picking), parcial, e sem shortage
detalhes, linhas_order, ns = [], [], 0
for o in ordens.loc[ordens["Status"].isin(["Shortage", "Released"]), "Order"]:
    caso = rnd.choice(["total", "total", "inventario", "inventario", "parcial", "nenhum"])
    if caso == "nenhum":
        continue
    ns += 1
    olpn = f"S{ns:09d}"
    for i in range(rnd.randint(1, 3)):
        ini = rnd.randint(1, 3)
        if caso == "total":
            detalhes.append((ORG, o, None, olpn, "9000", ini, 0, ini))
        elif caso == "inventario":
            if i == 0:   # este item foi separado; os outros (se houver) cortados
                detalhes.append((ORG, o, None, olpn, rnd.choice(["6800", "7000"]), ini, ini, 0))
            else:
                detalhes.append((ORG, o, None, olpn, "1000", ini, 0, ini))
        else:   # parcial: cortou só parte, sem nada separado
            detalhes.append((ORG, o, None, olpn, "1000", ini + 1, 0, 1))
    linhas_order.append((ORG, o, None, olpn if rnd.random() < 0.5 else None))

# ---------------------------------------------------------------- alocações das Allocated e Released (aba Consultar orders)
aloc_wr, aloc_dci = [], []
for o in ordens.loc[ordens["Status"].isin(["Allocated", "Released"]), "Order"]:
    if rnd.random() < 0.6:
        aloc_wr.append((ORG, o, None, rnd.choice(["100", "200", "200", "300", "900"]), min_atras(5, 3000)))
    if rnd.random() < 0.4:
        aloc_dci.append((ORG, o, None, rnd.choice(["1000", "2000", "9000"]), min_atras(5, 3000)))

# ---------------------------------------------------------------- ppk_olpn (+ documentos, activity tracking)
# cartons das ordens Packed/Packing, com posições que caem em cada ramo da fórmula SE
POSICOES = ["HSP-01", "PDDIVE01", "PDPPAG01", "PP-AGE01", "PDMRKT01", "PD-MEL01", "PDAGNF01", "GP-0101", "SAC-01",
            "PC-0101", "PB-0101", "PW-0101", "PDAGRA01", "PDCANC01"] + [""] * 10
STATUS_OLPN = ["7200"] * 6 + ["7000", "6800", "7100", "7600", "7800"]
TRACK = ["EL", "EP", "ET", "EA", "XX", "XX"]
info = {d[2]: d for d in dco if d[1] == ORG}
olpns, docs, atividades, n = [], [], [], 0
for o in ordens.loc[ordens["Status"].isin(["Packed", "Packing"]), "Order"]:
    d = info.get(o)
    if d is None or rnd.random() > 0.9:
        continue
    for _ in range(rnd.choice([1, 1, 1, 2])):
        n += 1
        olpn = f"C{n:09d}"
        status = rnd.choice(STATUS_OLPN)
        olpns.append((ORG, ORG, "CID000068", olpn, o, d[3], status, f"{rnd.choice(TRACK)}{n:010d}",
                      min_atras(5, 600), rnd.choice(POSICOES), f"X{n:08d}" if rnd.random() < 0.3 else None))
        # etiquetas: Meli/Netshoes costumam ter 2 (transportadora + marketplace)
        qtd = rnd.choice([1, 2, 2]) if d[4][:6] in PREFIXOS[:6] else rnd.choice([1, 1, 2])
        tipos = ["ADIDAS_DANFE_LABEL_EXT"] * (rnd.random() < 0.85) + ["SHIPPING_LABEL", "MKTP_LABEL"]
        for t in tipos[:qtd]:
            docs.append((ORG, olpn, t))
        if rnd.random() < 0.7:
            for _ in range(rnd.randint(1, 3)):
                atividades.append((ORG, o, olpn, rnd.choice(["B2C_LABEL", "PACK_STATION", "PUTWALL", "SORTER"]),
                                   min_atras(10, 60 * 24 * 10)))   # algumas com mais de 7 dias: ficam de fora
    if rnd.random() < 0.3:   # atividade só da order, sem carton (ex.: liberação da onda)
        atividades.append((ORG, o, None, rnd.choice(["WAVE_RELEASE", "ORDER_PLANNING"]), min_atras(5, 60 * 24 * 3)))

DDL = [
    "CREATE DATABASE IF NOT EXISTS default_pickpack",
    "CREATE DATABASE IF NOT EXISTS default_dcorder",
    "CREATE DATABASE IF NOT EXISTS default_task",
    "DROP TABLE IF EXISTS default_pickpack.tsk_task_detail, default_pickpack.ppk_olpn, default_pickpack.ppk_olpn_document,"
    " default_dcorder.dco_order, default_dcorder.dco_order_note, default_task.tsk_activity_tracking,"
    " default_dcorder.dco_original_order, default_dcorder.dco_original_order_notes,"
    " default_pickpack.ppk_olpn_detail, default_dcorder.dco_order_line",
    """CREATE TABLE default_pickpack.ppk_olpn_detail (
        OLPN_DETAIL_ID BIGINT AUTO_INCREMENT PRIMARY KEY, ORG_ID VARCHAR(20), ORDER_ID VARCHAR(50),
        ORIGINAL_ORDER_ID VARCHAR(50), OLPN_ID VARCHAR(30), STATUS VARCHAR(10), INITIAL_QUANTITY DECIMAL(12, 2),
        PICKED_QUANTITY DECIMAL(12, 2), SHORTED_QUANTITY DECIMAL(12, 2), KEY (ORDER_ID), KEY (OLPN_ID))""",
    """CREATE TABLE default_dcorder.dco_order_line (
        PK BIGINT AUTO_INCREMENT PRIMARY KEY, ORG_ID VARCHAR(20), ORDER_ID VARCHAR(50), ORDER_PLANNING_RUN_ID VARCHAR(50),
        SHORTED_OLPN_ID VARCHAR(30), KEY (ORDER_ID))""",
    """CREATE TABLE default_pickpack.tsk_task_detail (
        TASK_DETAIL_ID BIGINT AUTO_INCREMENT PRIMARY KEY, ORDER_ID VARCHAR(50), ORIGINAL_ORDER_ID VARCHAR(50),
        TYPE_ID VARCHAR(20), STATUS VARCHAR(10), CREATED_TIMESTAMP DATETIME, ORG_ID VARCHAR(20) DEFAULT 'BR_5078',
        FACILITY_ID VARCHAR(20) DEFAULT 'BR_5078', ACTUAL_END_TIME DATETIME, KEY (ORDER_ID), KEY (ORIGINAL_ORDER_ID))""",
    """CREATE TABLE default_dcorder.dco_original_order (
        PK BIGINT PRIMARY KEY, ORIGINAL_ORDER_ID VARCHAR(50), ORG_ID VARCHAR(20), FACILITY_ID VARCHAR(20),
        KEY (ORIGINAL_ORDER_ID))""",
    """CREATE TABLE default_dcorder.dco_original_order_notes (
        PK BIGINT AUTO_INCREMENT PRIMARY KEY, ORIGINAL_ORDER_PK BIGINT, ORG_ID VARCHAR(20), FACILITY_ID VARCHAR(20),
        NOTE_TYPE_ID VARCHAR(10), NOTE_TEXT VARCHAR(200), KEY (ORIGINAL_ORDER_PK))""",
    """CREATE TABLE default_dcorder.dco_order (
        PK BIGINT PRIMARY KEY, ORG_ID VARCHAR(20), ORDER_ID VARCHAR(50), ORDER_TYPE VARCHAR(10),
        EXT_DHL_CUST_ORD_REF VARCHAR(60), MINIMUM_STATUS VARCHAR(10), MAXIMUM_STATUS VARCHAR(10),
        BILLING_ACCOUNT_NUMBER VARCHAR(30), SINGLE_UNIT_ORDER TINYINT, DESTINATION_ADDRESS_STATE VARCHAR(5),
        FACILITY_ID VARCHAR(20) DEFAULT 'BR_5078', UNIQUE KEY (ORG_ID, ORDER_ID))""",
    """CREATE TABLE default_dcorder.dco_order_note (
        NOTE_ID BIGINT AUTO_INCREMENT PRIMARY KEY, ORDER_PK BIGINT, NOTE_TEXT VARCHAR(200), KEY (ORDER_PK))""",
    """CREATE TABLE default_pickpack.ppk_olpn (
        ORG_ID VARCHAR(20), FACILITY_ID VARCHAR(20), BUSINESS_UNIT_ID VARCHAR(20), OLPN_ID VARCHAR(30) PRIMARY KEY,
        ORDER_ID VARCHAR(50), ORDER_TYPE VARCHAR(10), STATUS VARCHAR(10), TRACKING_NUMBER VARCHAR(40),
        UPDATED_TIMESTAMP DATETIME, CURRENT_LOCATION_ID VARCHAR(30), CROSS_REFERENCE_LPN_ID VARCHAR(30), KEY (ORDER_ID))""",
    """CREATE TABLE default_pickpack.ppk_olpn_document (
        DOC_ID BIGINT AUTO_INCREMENT PRIMARY KEY, ORG_ID VARCHAR(20), OLPN_ID VARCHAR(30), DOCUMENT_TYPE VARCHAR(40),
        KEY (OLPN_ID))""",
    """CREATE TABLE default_task.tsk_activity_tracking (
        ACTIVITY_ID BIGINT AUTO_INCREMENT PRIMARY KEY, ORG_ID VARCHAR(20), ORDER_ID VARCHAR(50), CONTAINER_ID VARCHAR(30),
        CRITERIA_ID VARCHAR(30), ACTIVITY_DATE_TIME DATETIME, KEY (CONTAINER_ID), KEY (ORDER_ID))""",
    # colunas que só as consultas da pasta sql/ (aba Consultar orders e rastreio) usam
    """ALTER TABLE default_dcorder.dco_order
        ADD COLUMN CREATED_TIMESTAMP DATETIME, ADD COLUMN UPDATED_TIMESTAMP DATETIME,
        ADD COLUMN STATUS_CHANGE_DATE_TIME DATETIME, ADD COLUMN PICKUP_END_DATE_TIME DATETIME,
        ADD COLUMN BUSINESS_UNIT_ID VARCHAR(20) DEFAULT 'CID000068', ADD COLUMN PRE_PACK_TYPE_ID VARCHAR(10),
        ADD COLUMN BILL_TO_FACILITY_ID VARCHAR(20), ADD COLUMN EXT_DHL_CUSTOMER_BILL_TO VARCHAR(20),
        ADD COLUMN DESTINATION_ADDRESS_FIRSTNAME VARCHAR(60), ADD COLUMN DESTINATION_ADDRESS_CITY VARCHAR(60),
        ADD COLUMN JSON_STORE JSON""",
    """ALTER TABLE default_pickpack.ppk_olpn
        ADD COLUMN CREATED_TIMESTAMP DATETIME, ADD COLUMN SHIP_VIA_ID VARCHAR(10), ADD COLUMN LAST_LOCATION_ID VARCHAR(30),
        ADD COLUMN CURRENT_LOCATION_TYPE VARCHAR(30),
        ADD COLUMN TOTAL_LPN_QTY DECIMAL(12, 2), ADD COLUMN ORDER_PLANNING_RUN_ID VARCHAR(50), ADD COLUMN PALLET_ID VARCHAR(30),
        ADD COLUMN CONTAINER_SIZE_ID VARCHAR(20), ADD COLUMN STAGED_DATE_TIME DATETIME,
        ADD COLUMN MANIFESTED_DATE_TIME DATETIME, ADD COLUMN LOADED_DATE_TIME DATETIME, ADD COLUMN SHIPPED_DATE_TIME DATETIME""",
    """ALTER TABLE default_dcorder.dco_order_line
        ADD COLUMN STATUS VARCHAR(20), ADD COLUMN ORDERED_QUANTITY DECIMAL(12, 2),
        ADD COLUMN ORIGINAL_ORDERED_QUANTITY DECIMAL(12, 2), ADD COLUMN PACKED_DATE_TIME DATETIME,
        ADD COLUMN LOADED_DATE_TIME DATETIME, ADD COLUMN SHIPPED_DATE_TIME DATETIME""",
    "ALTER TABLE default_pickpack.tsk_task_detail ADD COLUMN ACTUAL_START_TIME DATETIME",
    """ALTER TABLE default_task.tsk_activity_tracking
        ADD COLUMN TRANSACTION_TYPE_ID VARCHAR(30), ADD COLUMN OLD_STATUS VARCHAR(10), ADD COLUMN NEW_STATUS VARCHAR(10),
        ADD COLUMN SOURCE_LOCATION_ID VARCHAR(30), ADD COLUMN TARGET_LOCATION_ID VARCHAR(30), ADD COLUMN USER_ID VARCHAR(30),
        ADD COLUMN TASK_ID VARCHAR(30), ADD COLUMN ORDER_PLANNING_RUN_ID VARCHAR(30)""",
    "CREATE DATABASE IF NOT EXISTS default_workrelease",
    "CREATE DATABASE IF NOT EXISTS default_shipconfirm",
    "DROP TABLE IF EXISTS default_workrelease.wr_order_planning_run, default_shipconfirm.shc_ship_confirm_entry,"
    " default_shipconfirm.shc_ship_confirm_batch",
    """CREATE TABLE default_workrelease.wr_order_planning_run (
        ORG_ID VARCHAR(20), ORDER_PLANNING_RUN_ID VARCHAR(50), CREATED_TIMESTAMP DATETIME)""",
    """CREATE TABLE default_shipconfirm.shc_ship_confirm_entry (
        ORG_ID VARCHAR(20), ORDER_ID VARCHAR(50), SHIP_CONFIRM_BATCH_ID VARCHAR(50))""",
    """CREATE TABLE default_shipconfirm.shc_ship_confirm_batch (
        ORG_ID VARCHAR(20), SHIP_CONFIRM_BATCH_ID VARCHAR(50), SHIP_CONFIRM_DATE_TIME DATETIME)""",
    # alocações (só a aba Consultar orders mostra; é onde aparece o Ready for CM)
    "CREATE DATABASE IF NOT EXISTS default_dcinventory",
    "DROP TABLE IF EXISTS default_workrelease.wr_allocation, default_workrelease.wr_allocation_status,"
    " default_dcinventory.dci_allocation, default_dcinventory.dci_allocation_status",
    """CREATE TABLE default_workrelease.wr_allocation (
        PK BIGINT AUTO_INCREMENT PRIMARY KEY, ORG_ID VARCHAR(20), ORDER_ID VARCHAR(50), ORIGINAL_ORDER_ID VARCHAR(50),
        STATUS_ID VARCHAR(20), UPDATED_TIMESTAMP DATETIME, KEY (ORDER_ID))""",
    """CREATE TABLE default_workrelease.wr_allocation_status (
        PK BIGINT AUTO_INCREMENT PRIMARY KEY, ALLOCATION_STATUS_ID VARCHAR(20), DESCRIPTION VARCHAR(60))""",
    """INSERT INTO default_workrelease.wr_allocation_status (ALLOCATION_STATUS_ID, DESCRIPTION) VALUES
        ('100', 'Created'), ('200', 'Ready for CM'), ('300', 'In Progress'), ('900', 'Completed')""",
    """CREATE TABLE default_dcinventory.dci_allocation (
        PK BIGINT AUTO_INCREMENT PRIMARY KEY, ORG_ID VARCHAR(20), ORDER_ID VARCHAR(50), ORIGINAL_ORDER_ID VARCHAR(50),
        STATUS VARCHAR(20), UPDATED_TIMESTAMP DATETIME, KEY (ORDER_ID))""",
    """CREATE TABLE default_dcinventory.dci_allocation_status (
        PK BIGINT AUTO_INCREMENT PRIMARY KEY, STATUS VARCHAR(20), DESCRIPTION VARCHAR(60))""",
    """INSERT INTO default_dcinventory.dci_allocation_status (STATUS, DESCRIPTION) VALUES
        ('1000', 'Allocated'), ('2000', 'Ready for CM'), ('9000', 'Consumed')""",
]
# depois dos INSERTs: datas e campos para as consultas da pasta sql/ terem o que mostrar (UTC, como no banco real)
AJUSTES = [
    "UPDATE default_dcorder.dco_order SET CREATED_TIMESTAMP = UTC_TIMESTAMP() - INTERVAL (PK % 72 + 24) HOUR,"
    " UPDATED_TIMESTAMP = UTC_TIMESTAMP() - INTERVAL (PK % 20) HOUR, DESTINATION_ADDRESS_CITY = 'CIDADE TESTE',"
    " DESTINATION_ADDRESS_FIRSTNAME = ELT(PK % 4 + 1, 'CLIENTE TESTE', 'NS2 TESTE', 'SBF TESTE', 'LOJA TESTE')",
    "UPDATE default_pickpack.ppk_olpn SET CREATED_TIMESTAMP = UPDATED_TIMESTAMP - INTERVAL 2 HOUR, TOTAL_LPN_QTY = 1,"
    " SHIP_VIA_ID = ELT(CHAR_LENGTH(OLPN_ID) % 4 + 1, 'ME2', 'LGEX', 'NTS', 'PATR')",
    # tipo e último local do carton (aba Packing B2B / Análise das linhas Packing do B2B)
    "UPDATE default_pickpack.ppk_olpn SET CURRENT_LOCATION_TYPE = CASE WHEN CURRENT_LOCATION_ID IS NULL"
    " OR CURRENT_LOCATION_ID = '' THEN NULL WHEN CURRENT_LOCATION_ID LIKE 'PW%' THEN 'PUTWALL'"
    " WHEN CURRENT_LOCATION_ID LIKE 'P_-%' OR CURRENT_LOCATION_ID LIKE 'PC%' OR CURRENT_LOCATION_ID LIKE 'PB%'"
    " THEN 'PACK STATION' ELSE 'STAGING' END,"
    " LAST_LOCATION_ID = ELT(CHAR_LENGTH(OLPN_ID) % 3 + 1, 'AUD-01', 'AUD-02', 'PW-0101')",
    "UPDATE default_dcorder.dco_order_line l JOIN default_dcorder.dco_order o ON o.ORDER_ID = l.ORDER_ID"
    " SET l.ORDERED_QUANTITY = 1, l.ORIGINAL_ORDERED_QUANTITY = 2, l.STATUS = 'Released'",
]
INSERTS = [
    ("default_pickpack.tsk_task_detail (ORDER_ID, ORIGINAL_ORDER_ID, TYPE_ID, STATUS, CREATED_TIMESTAMP)", tasks),
    ("default_pickpack.tsk_task_detail (ORDER_ID, ORIGINAL_ORDER_ID, TYPE_ID, STATUS, CREATED_TIMESTAMP, ORG_ID,"
     " FACILITY_ID, ACTUAL_END_TIME)", concluidas),
    ("default_dcorder.dco_original_order (PK, ORIGINAL_ORDER_ID, ORG_ID, FACILITY_ID)", originais),
    ("default_dcorder.dco_original_order_notes (ORIGINAL_ORDER_PK, ORG_ID, FACILITY_ID, NOTE_TYPE_ID, NOTE_TEXT)",
     notas_originais),
    ("default_pickpack.ppk_olpn_detail (ORG_ID, ORDER_ID, ORIGINAL_ORDER_ID, OLPN_ID, STATUS, INITIAL_QUANTITY,"
     " PICKED_QUANTITY, SHORTED_QUANTITY)", detalhes),
    ("default_dcorder.dco_order_line (ORG_ID, ORDER_ID, ORDER_PLANNING_RUN_ID, SHORTED_OLPN_ID)", linhas_order),
    ("default_workrelease.wr_allocation (ORG_ID, ORDER_ID, ORIGINAL_ORDER_ID, STATUS_ID, UPDATED_TIMESTAMP)", aloc_wr),
    ("default_dcinventory.dci_allocation (ORG_ID, ORDER_ID, ORIGINAL_ORDER_ID, STATUS, UPDATED_TIMESTAMP)", aloc_dci),
    ("default_dcorder.dco_order (PK, ORG_ID, ORDER_ID, ORDER_TYPE, EXT_DHL_CUST_ORD_REF, MINIMUM_STATUS,"
     " MAXIMUM_STATUS, BILLING_ACCOUNT_NUMBER, SINGLE_UNIT_ORDER, DESTINATION_ADDRESS_STATE)", dco),
    ("default_dcorder.dco_order_note (ORDER_PK, NOTE_TEXT)", notas),
    ("default_pickpack.ppk_olpn (ORG_ID, FACILITY_ID, BUSINESS_UNIT_ID, OLPN_ID, ORDER_ID, ORDER_TYPE, STATUS,"
     " TRACKING_NUMBER, UPDATED_TIMESTAMP, CURRENT_LOCATION_ID, CROSS_REFERENCE_LPN_ID)", olpns),
    ("default_pickpack.ppk_olpn_document (ORG_ID, OLPN_ID, DOCUMENT_TYPE)", docs),
    ("default_task.tsk_activity_tracking (ORG_ID, ORDER_ID, CONTAINER_ID, CRITERIA_ID, ACTIVITY_DATE_TIME)", atividades),
]

with eng.begin() as c:
    for sql in DDL:
        c.execute(text(sql))
    for tabela, linhas in INSERTS:
        if linhas:
            cols = tabela[tabela.index("(") + 1:-1].split(",")
            nomes = [f"p{i}" for i in range(len(cols))]
            c.execute(text(f"INSERT INTO {tabela} VALUES ({', '.join(':' + x for x in nomes)})"),
                      [dict(zip(nomes, linha)) for linha in linhas])
        print(f"{tabela.split(' ')[0]}: {len(linhas)} linhas")
    for sql in AJUSTES:
        c.execute(text(sql))
    for db in ("default_pickpack", "default_dcorder", "default_task", "default_workrelease", "default_shipconfirm",
               "default_dcinventory"):
        c.execute(text(f"GRANT SELECT ON {db}.* TO 'teste'@'%'"))
