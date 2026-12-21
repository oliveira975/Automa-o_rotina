-- Consulta B2C (linha do tempo): uma linha por order, com Channel, status, quantidades, destino, datas de picked,
-- packed, loaded, shipped, ship confirm e NF, e o tempo entre o picked e a NF. O app usa esta consulta na aba
-- Consultar orders.
SET @orders = '
356927537
356552968
';

WITH
lista AS (
    SELECT DISTINCT TRIM(j.order_id) AS order_id
    FROM JSON_TABLE(
        CONCAT('["',
               REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(@orders, '"', ''), ' ', ''), CHAR(9), ''), CHAR(13), ''), CHAR(10), ','), ',', '","'),
               '"]'),
        '$[*]' COLUMNS (order_id VARCHAR(50) PATH '$')
    ) AS j
    WHERE TRIM(j.order_id) <> ''
),

ids AS (
    SELECT order_id
    FROM default_dcorder.dco_order
    WHERE ORG_ID = 'BR_5078'
      AND order_id IN (SELECT order_id FROM lista)
),

linhas AS (
    SELECT ORDER_ID,
           CAST(SUM(ORDERED_QUANTITY) AS SIGNED)          AS Qty_Orders,
           CAST(SUM(ORIGINAL_ORDERED_QUANTITY) AS SIGNED) AS Original_Order_Qty
    FROM default_dcorder.dco_order_line
    WHERE ORG_ID = 'BR_5078'
      AND ORDER_ID IN (SELECT order_id FROM ids)
    GROUP BY ORDER_ID
),

olpns AS (
    SELECT ORDER_ID,
           MIN(CREATED_TIMESTAMP) AS primeiro_olpn
    FROM default_pickpack.ppk_olpn
    WHERE ORG_ID = 'BR_5078'
      AND ORDER_ID IN (SELECT order_id FROM ids)
    GROUP BY ORDER_ID
),

orders AS (
    SELECT
        ord.order_id,

        CASE
            WHEN LEFT(ord.EXT_DHL_CUST_ORD_REF, 6) IN ('VTX_ML', 'AM_ML_') THEN 'Meli'
            WHEN LEFT(ord.EXT_DHL_CUST_ORD_REF, 6) IN ('VTX_MG', 'AM_MG_') THEN 'Magalu'
            WHEN LEFT(ord.EXT_DHL_CUST_ORD_REF, 6) IN ('VTX_NS', 'AM_NS_') THEN 'Ns2'
            WHEN LEFT(ord.EXT_DHL_CUST_ORD_REF, 6) IN ('VTX_CN', 'AM_CN_') THEN 'Centauro'
            WHEN LEFT(ord.EXT_DHL_CUST_ORD_REF, 6) IN ('VTX_DF', 'AM_DF_') THEN 'Dafiti'
            WHEN ord.JSON_STORE ->> '$.Fields."extend::DhlRteStratAttr2"' = 'STRD_PERSO' THEN 'Ecom Personal'
            WHEN ord.JSON_STORE ->> '$.Fields."extend::DhlRteStratAttr2"' IN ('NXTDAY_INL', '2NDDAY_INL') THEN 'Ecom Regular'
            WHEN ord.order_type = 'ZECO' THEN 'Ecom Regular'
            WHEN ord.order_type = 'PECO' THEN 'Ecom Persona'
            WHEN ord.order_type = 'SAC'  THEN 'SAC'
            WHEN ord.order_type = 'PSAC' THEN 'SAC Persona'
            ELSE 'Non Ecom'
        END AS Channel,

        CASE ord.MINIMUM_STATUS
            WHEN '0000' THEN 'Created'
            WHEN '0500' THEN 'Draft'
            WHEN '1000' THEN 'Released'
            WHEN '1500' THEN 'Work In Progress'
            WHEN '2090' THEN 'Allocated'
            WHEN '7100' THEN 'Packing'
            WHEN '7200' THEN 'Packed'
            WHEN '7400' THEN 'Staged'
            WHEN '7600' THEN 'Manifested'
            WHEN '7800' THEN 'Loaded'
            WHEN '8000' THEN 'Shipped'
            WHEN '8590' THEN 'Work Completed'
            WHEN '9000' THEN 'Cancelled'
        END AS Status_Order,

        DATE_FORMAT(CONVERT_TZ(ord.CREATED_TIMESTAMP, '+00:00', '-03:00'), '%d/%m/%Y %H:%i:%s') AS Created_Order,
        DATE_FORMAT(CONVERT_TZ(ord.UPDATED_TIMESTAMP, '+00:00', '-03:00'), '%d/%m/%Y %H:%i:%s') AS LastUpdated_Order,
        l.Qty_Orders,
        l.Original_Order_Qty,
        ord.DESTINATION_ADDRESS_STATE AS State,
        ord.DESTINATION_ADDRESS_CITY  AS City,
        DATE_FORMAT(CONVERT_TZ(o.primeiro_olpn, '+00:00', '-03:00'), '%d/%m/%Y %H:%i:%s') AS olpn_Created,
        DATE_FORMAT(CONVERT_TZ(ord.pickup_end_date_time, '+00:00', '-03:00'), '%d/%m/%Y %H:%i:%s') AS Npgi

    FROM default_dcorder.dco_order ord
    LEFT JOIN linhas l ON l.ORDER_ID = ord.order_id
    LEFT JOIN olpns  o ON o.ORDER_ID = ord.order_id
    WHERE ord.ORG_ID = 'BR_5078'
      AND ord.order_id IN (SELECT order_id FROM ids)
),

packed AS (
    SELECT order_id,
           MAX(DATE_SUB(PACKED_DATE_TIME,  INTERVAL 3 HOUR)) AS packed,
           MAX(DATE_SUB(LOADED_DATE_TIME,  INTERVAL 3 HOUR)) AS Loaded,
           MAX(DATE_SUB(SHIPPED_DATE_TIME, INTERVAL 3 HOUR)) AS Shipped
    FROM default_dcorder.dco_order_line
    WHERE ORG_ID = 'BR_5078'
      AND STATUS IN ('Packed', 'Staged', 'Manifested', 'Loaded', 'Shipped')
      AND order_id IN (SELECT order_id FROM ids)
    GROUP BY order_id
),

notas AS (
    SELECT
        ord.ORDER_ID,
        MAX(CASE WHEN n.note_text LIKE 'NF_NUMBER =%'
                 THEN SUBSTR(n.note_text, 12, 99) END) AS nf,
        MAX(CASE WHEN n.note_text LIKE 'NF_ISSUE_DATE=%'
                 THEN STR_TO_DATE(SUBSTR(n.note_text, 15, 19), '%Y-%m-%dT%H:%i:%s') END) AS issuedt
    FROM default_dcorder.dco_order ord
    JOIN default_dcorder.dco_original_order oord
      ON oord.original_order_id = ord.ORDER_ID
     AND oord.ORG_ID            = ord.ORG_ID
     AND oord.FACILITY_ID       = ord.FACILITY_ID
    LEFT JOIN default_dcorder.dco_original_order_notes n
      ON n.original_order_pk = oord.pk
     AND n.ORG_ID            = oord.ORG_ID
     AND n.FACILITY_ID       = oord.FACILITY_ID
     AND n.note_type_id      = 'CO'
     AND (n.note_text LIKE 'NF_NUMBER =%' OR n.note_text LIKE 'NF_ISSUE_DATE=%')
    WHERE ord.ORG_ID = 'BR_5078'
      AND ord.BUSINESS_UNIT_ID = 'CID000068'
      AND ord.MINIMUM_STATUS NOT IN ('8590', '9000')
      AND ord.ORDER_ID IN (SELECT order_id FROM ids)
    GROUP BY ord.ORDER_ID
),

shipconf AS (
    SELECT e.order_id,
           MIN(CONVERT_TZ(b.SHIP_CONFIRM_DATE_TIME, '+00:00', '-03:00')) AS ship_conf_date
    FROM default_shipconfirm.shc_ship_confirm_entry e
    JOIN default_shipconfirm.shc_ship_confirm_batch b
      ON b.SHIP_CONFIRM_BATCH_ID = e.SHIP_CONFIRM_BATCH_ID
     AND b.org_id                = e.org_id
    WHERE e.org_id = 'BR_5078'
      AND e.order_id IN (SELECT order_id FROM ids)
    GROUP BY e.order_id
),

picked AS (
    SELECT ORDER_ID,
           DATE_SUB(MAX(ACTUAL_END_TIME), INTERVAL 3 HOUR) AS Data_Picked
    FROM default_pickpack.tsk_task_detail
    WHERE ORG_ID      = 'BR_5078'
      AND FACILITY_ID = 'BR_5078'
      AND TYPE_ID     = 'PICK/PACK'
      AND STATUS      = '8000'
      AND ORDER_ID IN (SELECT order_id FROM ids)
    GROUP BY ORDER_ID
)

SELECT
    r.*,
    CONCAT(
        FLOOR(r.segundos_picked_nf / 86400),
        IF(FLOOR(r.segundos_picked_nf / 86400) = 1, ' dia ', ' dias '),
        FLOOR(MOD(r.segundos_picked_nf, 86400) / 3600),
        IF(FLOOR(MOD(r.segundos_picked_nf, 86400) / 3600) = 1, ' hora ', ' horas '),
        FLOOR(MOD(r.segundos_picked_nf, 3600) / 60),
        IF(FLOOR(MOD(r.segundos_picked_nf, 3600) / 60) = 1, ' minuto', ' minutos')
    ) AS tempo_picked_nf
FROM (
    SELECT
        ord.*,
        DATE_FORMAT(pkd.Data_Picked,         '%d/%m/%Y %H:%i:%s') AS Data_Picked,
        DATE_FORMAT(pk.packed,               '%d/%m/%Y %H:%i:%s') AS Data_Packed,
        DATE_FORMAT(pk.Loaded,               '%d/%m/%Y %H:%i:%s') AS Data_Loaded,
        DATE_FORMAT(pk.Shipped,              '%d/%m/%Y %H:%i:%s') AS Data_Shipped,
        DATE_FORMAT(sc.ship_conf_date,       '%d/%m/%Y %H:%i:%s') AS Data_Ship_Conf,
        DATE_FORMAT(nf.issuedt,              '%d/%m/%Y %H:%i:%s') AS Data_Nf,
        nf.nf,
        ABS(TIMESTAMPDIFF(SECOND, nf.issuedt, pkd.Data_Picked))   AS segundos_picked_nf
    FROM orders ord
    LEFT JOIN notas    nf  ON nf.ORDER_ID  = ord.order_id
    LEFT JOIN packed   pk  ON pk.order_id  = ord.order_id
    LEFT JOIN shipconf sc  ON sc.order_id  = ord.order_id
    LEFT JOIN picked   pkd ON pkd.ORDER_ID = ord.order_id
) AS r;
