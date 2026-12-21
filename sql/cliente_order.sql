-- Cliente das orders: uma linha por order, com o Cliente, o SLA e o Canal pelas mesmas regras da Consulta B2B
-- (Consulta1), e os campos de onde eles saem (tipo da order, referência, nome do destino, bill to, transportadora),
-- para conferir. Não junta os cartons: a transportadora é a de qualquer carton da order (a mesma regra da Consulta1).
SET @orders = '
356927537
356552968
';

WITH
ids AS (
    SELECT DISTINCT TRIM(j.order_id) AS order_id
    FROM JSON_TABLE(
        CONCAT('["',
               REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(@orders, '"', ''), ' ', ''), CHAR(9), ''), CHAR(13), ''), CHAR(10), ','), ',', '","'),
               '"]'),
        '$[*]' COLUMNS (order_id VARCHAR(50) PATH '$')
    ) AS j
    WHERE TRIM(j.order_id) <> ''
),

b AS (
    SELECT
        ord.order_id,
        ord.order_type,
        ord.MINIMUM_STATUS,
        ord.PRE_PACK_TYPE_ID,
        ord.DESTINATION_ADDRESS_STATE,
        ord.DESTINATION_ADDRESS_CITY,
        ord.BILL_TO_FACILITY_ID,
        ord.EXT_DHL_CUST_ORD_REF,
        ord.destination_address_firstname                              AS dest_nome,
        COALESCE(ord.BILL_TO_FACILITY_ID, ord.EXT_DHL_CUSTOMER_BILL_TO) AS bill_to,
        LEFT(ord.EXT_DHL_CUST_ORD_REF, 6)                               AS ref6,
        ord.JSON_STORE ->> '$.Fields."extend::DhlRteStratAttr2"'        AS attr2,
        ord.JSON_STORE ->> '$.Fields."extend::DhlRteStratAttr3"'        AS attr3,
        COALESCE(ord.BILL_TO_FACILITY_ID, ord.EXT_DHL_CUSTOMER_BILL_TO) IN (
            '7000015178', '7000010697', '7000019462', '7000010082', '7000014631', '7000019461', '7000013579',
            '7000020143', '7000019935', '7000012725', '7000011759', '7000008231', '7000000198', '7000011080',
            '7000011719', '7000010081', '7000019460', '7000007686', '7000013590', '7000005877', '7000014619',
            '7000019176', '7000010097', '7000014207', '7000006163', '7000012595', '7000012730', '7000008470',
            '7000013591', '7000010093', '7000016948', '7000015296', '7000016410', '7000013856', '7000014257',
            '7000013853', '7000013823', '7000006650', '7000005956', '7000014173', '7000010699', '7000010084',
            '7000010088', '7000006652', '7000013578', '7000012240', '7000006939', '7000007365', '7000018109',
            '7000011645', '7000011555', '7000014611', '7000010096', '7000011047', '7000011048', '7000014287',
            '7000014116', '7000018113', '7000007512', '7000016956', '7000016957', '7000010100', '7000005890',
            '7000019286', '7000019285', '7000016412', '7000012331', '7000014115', '7000018108', '7000016949',
            '7000012329', '7000010695', '7000014174', '7000013045', '7000011049', '7000007467', '7000012330',
            '7000013577', '7000011083', '7000007612', '7000016413', '7000012713', '7000010090', '7000010089',
            '7000010696', '7000011646', '7000012327', '7000011746', '7000008769', '7000011081', '7000010092',
            '7000011082', '7000012194', '7000007146', '7000008230', '7000011361', '7000014878'
        )                                                               AS is_franchise,
        (SELECT MAX(olpn.SHIP_VIA_ID) FROM default_pickpack.ppk_olpn olpn
          WHERE olpn.org_id = ord.org_id AND olpn.order_id = ord.order_id AND olpn.status <> '9000') AS ship_via
    FROM default_dcorder.dco_order ord
    WHERE ord.org_id = 'BR_5078'
      AND ord.order_id IN (SELECT order_id FROM ids)
)

SELECT
    b.order_id AS `Order`,

    CASE
        WHEN b.ref6 IN ('VTX_ML', 'AM_ML_') THEN 'Meli'
        WHEN b.ref6 IN ('VTX_MG', 'AM_MG_') THEN 'Magalu'
        WHEN b.ref6 IN ('VTX_NS', 'AM_NS_') THEN 'Netshoes'
        WHEN b.ref6 IN ('VTX_CN', 'AM_CN_') THEN 'Centauro'
        WHEN b.ref6 IN ('VTX_DF', 'AM_DF_') THEN 'Dafiti'
        WHEN b.order_type = 'ZECO' THEN 'Ecom Regular'
        WHEN b.order_type = 'PECO' THEN 'Ecom Persona'
        WHEN b.order_type = 'SAC'  THEN 'SAC'
        WHEN b.order_type = 'PSAC' THEN 'SAC Persona'
        WHEN b.BILL_TO_FACILITY_ID = '7000019745' THEN 'FO ARICANDUVA'
        WHEN b.dest_nome LIKE '%GFG%'       THEN 'Dafiti'
        WHEN b.dest_nome LIKE '%ALPAR%'     THEN 'ALPAR'
        WHEN b.dest_nome LIKE '%IGUASPORT%' THEN 'Iguasport'
        WHEN b.dest_nome LIKE '%NS2%'       THEN 'NS2'
        WHEN b.dest_nome LIKE '%SBF%'       THEN 'SBF'
        WHEN b.dest_nome LIKE '%EBAZAR%'    THEN 'Ebazar'
        WHEN b.dest_nome LIKE '%DAFITI%'    THEN 'Dafiti'
        WHEN b.bill_to = '7000019745' THEN 'FO ARICANDUVA'
        WHEN b.bill_to = '7000000031' THEN 'FO TEODORO'
        WHEN b.bill_to = '7000000116' THEN 'FO MARATONA'
        WHEN b.bill_to IN ('7000013254', '7000000125', '7000014376', '7000013253', '7000000119',
                           '7000015494', '7000015729', '7000000135', '7000017550', '7000011160',
                           '7000014411', '7000012431', '7000000113', '7000017503', '7000013252',
                           '7000000033', '7000019416', '7000000023', '7000017553', '7000019226',
                           '7000019025', '7000015478', '7000019204', '7000019137', '7000000123')
             THEN 'ADIDAS DO BRASIL - RETAIL'
        WHEN b.bill_to = '7000016060' THEN 'FO BELO HORIZONTE - RETAIL'
        WHEN b.bill_to = '7000016167' THEN 'DRASTOSA'
        WHEN b.bill_to IN ('7000020319', '7000020300', '7000017455', '7000020339', '7000020299',
                           '7000018863', '7000018664', '7000018162', '7000018161', '7000018139',
                           '7000019198', '7000018151', '7000018165', '7000018160', '7000020011',
                           '7000020010', '7000013631', '7000018156', '7000015890', '7000018914')
             THEN 'DANKI'
        WHEN b.ship_via = 'PROP' THEN 'Marketing Dedicado'
        WHEN b.order_type IN ('ZFOC', 'ZPRO') THEN 'Marketing'
        ELSE 'B2B Regular'
    END AS `Cliente`,

    CASE
        WHEN b.is_franchise THEN 'Franchise'
        WHEN b.ref6 IN ('VTX_ML', 'AM_ML_', 'VTX_MG', 'AM_MG_', 'VTX_NS', 'AM_NS_',
                        'VTX_CN', 'AM_CN_', 'VTX_DF', 'AM_DF_') THEN 'Ecom Partner Program'
        WHEN b.attr2 = 'STRD_PERSO' THEN 'Ecom Persona'
        WHEN b.attr2 IN ('NXTDAY_INL', '2NDDAY_INL') THEN 'Ecom Regular'
        WHEN b.order_type IN ('ZECO', 'SAC') THEN 'Ecom Regular'
        WHEN b.order_type IN ('PECO', 'PSAC') THEN 'Ecom Persona'
        WHEN b.order_type = 'ZRPL' THEN 'Retail'
        WHEN b.order_type = 'B021' THEN 'Franchise'
        WHEN b.dest_nome LIKE '%GFG%' OR b.bill_to = '7000014748' THEN 'Wholesales Key Account'
        WHEN b.PRE_PACK_TYPE_ID IS NOT NULL
             AND b.dest_nome NOT LIKE 'VAREJO SUL%'
             AND b.dest_nome NOT LIKE 'DS LOG%' THEN 'Wholesales Key Account'
        WHEN b.dest_nome LIKE '%NS2%' OR b.dest_nome LIKE '%SBF%' OR b.dest_nome LIKE '%EBAZAR%'
             OR b.dest_nome LIKE '%DAFITI%' OR b.dest_nome LIKE '%IGUASPORT%' THEN 'Wholesales Key Account'
        WHEN b.order_type IN ('ZFOC', 'ZPRO') THEN 'Promo'
        ELSE 'Wholesales Others'
    END AS `SLA`,

    CASE
        WHEN b.is_franchise THEN 'FRANCHISE'
        WHEN b.attr3 IN ('ME2', 'MGZ', 'NTS') THEN 'Ecom Partner Program'
        WHEN b.attr2 = 'STRD_PERSO' THEN 'Ecom Personalização'
        WHEN b.attr2 = 'NXTDAY_INL' THEN 'Ecom Regular'
        WHEN b.attr2 = '2NDDAY_INL' THEN 'Ecom 2DD'
        WHEN b.order_type IN ('ZECO', 'SAC')
             AND b.DESTINATION_ADDRESS_STATE IN ('RJ', 'DF', 'GO', 'BA', 'RS', 'ES', 'AM', 'PR', 'SC', 'SP', 'MG')
             THEN 'Ecom 3DD'
        WHEN b.order_type IN ('ZECO', 'SAC') THEN 'Ecom Regular'
        WHEN b.order_type IN ('PECO', 'PSAC') THEN 'Ecom Personalização'
        WHEN b.order_type = 'ZRPL' THEN 'RETAIL'
        WHEN b.order_type = 'B021' THEN 'FRANCHISE'
        WHEN b.dest_nome LIKE '%GFG%' OR b.bill_to = '7000014748' THEN 'KEY ACCOUNT PHO'
        WHEN b.PRE_PACK_TYPE_ID IS NOT NULL THEN 'KEY ACCOUNT GRADE'
        WHEN b.dest_nome LIKE 'ALPAR%' THEN 'KEY ACCOUNT GRADE'
        WHEN b.dest_nome LIKE '%NS2%' OR b.dest_nome LIKE '%SBF%'
             OR b.dest_nome LIKE '%EBAZAR%' OR b.dest_nome LIKE '%DAFITI%' THEN 'KEY ACCOUNT PHO'
        WHEN b.order_type = 'ZBNL' THEN 'TRANSF EMBU'
        WHEN b.order_type IN ('ZFOC', 'ZPRO') THEN 'MKT'
        WHEN b.order_type = 'VAS' THEN 'VAS'
        WHEN b.order_type IN ('ZREL', 'OR', 'ZFUT') THEN 'FIELD ACCOUNT'
        ELSE 'Wholesales'
    END AS `Canal`,

    CASE b.MINIMUM_STATUS
        WHEN '0000' THEN 'Created' WHEN '0500' THEN 'Draft' WHEN '1000' THEN 'Released' WHEN '1500' THEN 'Work In Progress'
        WHEN '2090' THEN 'Allocated' WHEN '7100' THEN 'Packing' WHEN '7200' THEN 'Packed' WHEN '7400' THEN 'Staged'
        WHEN '7600' THEN 'Manifested' WHEN '7800' THEN 'Loaded' WHEN '8000' THEN 'Shipped'
        WHEN '8590' THEN 'Work Completed' WHEN '9000' THEN 'Cancelled' ELSE b.MINIMUM_STATUS
    END AS `Status Mínimo`,

    -- de onde o Cliente / SLA / Canal saem
    b.order_type                AS `Order Type`,
    b.EXT_DHL_CUST_ORD_REF      AS `Costumer Order Reference`,
    b.dest_nome                 AS `Nome do destino`,
    b.bill_to                   AS `Bill To`,
    b.DESTINATION_ADDRESS_STATE AS `UF`,
    b.DESTINATION_ADDRESS_CITY  AS `Cidade`,
    b.attr2                     AS `DhlRteStratAttr2`,
    b.attr3                     AS `DhlRteStratAttr3`,
    b.ship_via                  AS `Ship Via`,
    IF(b.is_franchise, 'Sim', 'Não') AS `Franquia (bill to)`
FROM b
ORDER BY `Cliente`, `Order`;
