-- Rastreio da order desde a liberação (Released): uma linha por order com a data de cada etapa e o tempo
-- entre elas (resultado 1) e, embaixo, tudo o que o activity tracking registrou dela (resultado 2).
--
-- O banco não guarda o histórico de status da order: cada etapa vem da tabela que tem a data dela.
--   Criada          dco_order.CREATED_TIMESTAMP
--   Liberada        criação da onda (wr_order_planning_run) das linhas da order (ORDER_PLANNING_RUN_ID)
--   Tarefas         primeira tarefa criada (tsk_task_detail), pela ORDER_ID ou ORIGINAL_ORDER_ID
--   Picking         início e fim das tarefas PICK/PACK; fim só das concluídas (8000)
--   Pack (putwall)  fim da última tarefa PACK concluída
--   Carton          primeiro carton criado (ppk_olpn)
--   NF              NF_ISSUE_DATE das notas CO da order original (já vem no horário local)
--   Staged/Manif./Loaded/Shipped  maiores datas dos cartons (ppk_olpn)
--   Ship confirm    primeira confirmação de envio (shc_ship_confirm_*)
-- As datas do banco estão em UTC e saem em horário de Brasília (-03:00).
-- "Parado há" = horas desde a última etapa com data até agora.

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

ord AS (
    SELECT o.ORDER_ID, o.ORG_ID, o.FACILITY_ID, o.ORDER_TYPE, o.MINIMUM_STATUS, o.MAXIMUM_STATUS,
           o.CREATED_TIMESTAMP, o.STATUS_CHANGE_DATE_TIME, o.PICKUP_END_DATE_TIME
    FROM default_dcorder.dco_order o
    WHERE o.ORG_ID = 'BR_5078'
      AND o.ORDER_ID IN (SELECT order_id FROM lista)
),

onda AS (
    SELECT l.ORDER_ID,
           MIN(r.CREATED_TIMESTAMP)                                     AS liberada,
           GROUP_CONCAT(DISTINCT l.ORDER_PLANNING_RUN_ID SEPARATOR ', ') AS ondas
    FROM default_dcorder.dco_order_line l
    LEFT JOIN default_workrelease.wr_order_planning_run r
           ON r.ORDER_PLANNING_RUN_ID = l.ORDER_PLANNING_RUN_ID
          AND r.ORG_ID                = l.ORG_ID
    WHERE l.ORG_ID = 'BR_5078'
      AND l.ORDER_ID IN (SELECT ORDER_ID FROM ord)
      AND l.ORDER_PLANNING_RUN_ID IS NOT NULL
    GROUP BY l.ORDER_ID
),

tarefas AS (
    SELECT COALESCE(o.ORDER_ID, t.ORDER_ID)                                                       AS ORDER_ID,
           MIN(t.CREATED_TIMESTAMP)                                                               AS tarefas_criadas,
           MIN(CASE WHEN t.TYPE_ID = 'PICK/PACK' THEN t.ACTUAL_START_TIME END)                    AS picking_inicio,
           MAX(CASE WHEN t.TYPE_ID = 'PICK/PACK' AND t.STATUS = '8000' THEN t.ACTUAL_END_TIME END) AS picking_fim,
           MAX(CASE WHEN t.TYPE_ID = 'PACK'      AND t.STATUS = '8000' THEN t.ACTUAL_END_TIME END) AS pack_fim,
           SUM(t.STATUS NOT IN ('8000', '9000'))                                                  AS tarefas_abertas
    FROM default_pickpack.tsk_task_detail t
    JOIN ord o ON o.ORDER_ID IN (t.ORDER_ID, t.ORIGINAL_ORDER_ID)
    WHERE t.ORG_ID = 'BR_5078'
      AND t.TYPE_ID IN ('PICK/PACK', 'PACK')
    GROUP BY COALESCE(o.ORDER_ID, t.ORDER_ID)
),

cartons AS (
    SELECT ORDER_ID,
           COUNT(*)                AS qtd_cartons,
           MIN(CREATED_TIMESTAMP)  AS primeiro_carton,
           MAX(STAGED_DATE_TIME)   AS staged,
           MAX(MANIFESTED_DATE_TIME) AS manifested,
           MAX(LOADED_DATE_TIME)   AS loaded,
           MAX(SHIPPED_DATE_TIME)  AS shipped
    FROM default_pickpack.ppk_olpn
    WHERE ORG_ID = 'BR_5078'
      AND STATUS <> '9000'
      AND ORDER_ID IN (SELECT ORDER_ID FROM ord)
    GROUP BY ORDER_ID
),

nf AS (
    SELECT oord.ORIGINAL_ORDER_ID AS ORDER_ID,
           MAX(CASE WHEN n.NOTE_TEXT LIKE 'NF_NUMBER =%' THEN SUBSTR(n.NOTE_TEXT, 12, 99) END) AS nf,
           MAX(CASE WHEN n.NOTE_TEXT LIKE 'NF_ISSUE_DATE=%'
                    THEN STR_TO_DATE(SUBSTR(n.NOTE_TEXT, 15, 19), '%Y-%m-%dT%H:%i:%s') END)  AS nf_emissao
    FROM default_dcorder.dco_original_order oord
    JOIN ord o
      ON o.ORDER_ID = oord.ORIGINAL_ORDER_ID AND o.ORG_ID = oord.ORG_ID AND o.FACILITY_ID = oord.FACILITY_ID
    JOIN default_dcorder.dco_original_order_notes n
      ON n.ORIGINAL_ORDER_PK = oord.PK AND n.ORG_ID = oord.ORG_ID AND n.FACILITY_ID = oord.FACILITY_ID
     AND n.NOTE_TYPE_ID = 'CO'
     AND (n.NOTE_TEXT LIKE 'NF_NUMBER =%' OR n.NOTE_TEXT LIKE 'NF_ISSUE_DATE=%')
    GROUP BY oord.ORIGINAL_ORDER_ID
),

shipconf AS (
    SELECT e.ORDER_ID, MIN(b.SHIP_CONFIRM_DATE_TIME) AS ship_confirm
    FROM default_shipconfirm.shc_ship_confirm_entry e
    JOIN default_shipconfirm.shc_ship_confirm_batch b
      ON b.SHIP_CONFIRM_BATCH_ID = e.SHIP_CONFIRM_BATCH_ID AND b.ORG_ID = e.ORG_ID
    WHERE e.ORG_ID = 'BR_5078'
      AND e.ORDER_ID IN (SELECT ORDER_ID FROM ord)
    GROUP BY e.ORDER_ID
),

-- todas as datas em horário de Brasília (a NF já vem assim)
datas AS (
    SELECT o.ORDER_ID, o.ORDER_TYPE, o.MINIMUM_STATUS, o.MAXIMUM_STATUS, od.ondas, t.tarefas_abertas, c.qtd_cartons,
           nf.nf,
           CONVERT_TZ(o.CREATED_TIMESTAMP,       '+00:00', '-03:00') AS criada,
           CONVERT_TZ(od.liberada,               '+00:00', '-03:00') AS liberada,
           CONVERT_TZ(t.tarefas_criadas,         '+00:00', '-03:00') AS tarefas_criadas,
           CONVERT_TZ(t.picking_inicio,          '+00:00', '-03:00') AS picking_inicio,
           CONVERT_TZ(t.picking_fim,             '+00:00', '-03:00') AS picking_fim,
           CONVERT_TZ(t.pack_fim,                '+00:00', '-03:00') AS pack_fim,
           CONVERT_TZ(c.primeiro_carton,         '+00:00', '-03:00') AS primeiro_carton,
           nf.nf_emissao                                             AS nf_emissao,
           CONVERT_TZ(c.staged,                  '+00:00', '-03:00') AS staged,
           CONVERT_TZ(c.manifested,              '+00:00', '-03:00') AS manifested,
           CONVERT_TZ(c.loaded,                  '+00:00', '-03:00') AS loaded,
           CONVERT_TZ(c.shipped,                 '+00:00', '-03:00') AS shipped,
           CONVERT_TZ(sc.ship_confirm,           '+00:00', '-03:00') AS ship_confirm,
           CONVERT_TZ(o.STATUS_CHANGE_DATE_TIME, '+00:00', '-03:00') AS ultima_mudanca_status,
           CONVERT_TZ(o.PICKUP_END_DATE_TIME,    '+00:00', '-03:00') AS npgi
    FROM ord o
    LEFT JOIN onda     od ON od.ORDER_ID = o.ORDER_ID
    LEFT JOIN tarefas  t  ON t.ORDER_ID  = o.ORDER_ID
    LEFT JOIN cartons  c  ON c.ORDER_ID  = o.ORDER_ID
    LEFT JOIN nf          ON nf.ORDER_ID = o.ORDER_ID
    LEFT JOIN shipconf sc ON sc.ORDER_ID = o.ORDER_ID
)

SELECT
    d.ORDER_ID AS `Order`,
    d.ORDER_TYPE AS `Order Type`,
    CASE d.MINIMUM_STATUS
        WHEN '0000' THEN 'Created' WHEN '0500' THEN 'Draft' WHEN '1000' THEN 'Released' WHEN '1500' THEN 'Work In Progress'
        WHEN '2090' THEN 'Allocated' WHEN '7100' THEN 'Packing' WHEN '7200' THEN 'Packed' WHEN '7400' THEN 'Staged'
        WHEN '7600' THEN 'Manifested' WHEN '7800' THEN 'Loaded' WHEN '8000' THEN 'Shipped'
        WHEN '8590' THEN 'Work Completed' WHEN '9000' THEN 'Cancelled' ELSE d.MINIMUM_STATUS
    END AS `Status Mínimo`,
    CASE d.MAXIMUM_STATUS
        WHEN '0000' THEN 'Created' WHEN '0500' THEN 'Draft' WHEN '1000' THEN 'Released' WHEN '1500' THEN 'Work In Progress'
        WHEN '2090' THEN 'Allocated' WHEN '7100' THEN 'Packing' WHEN '7200' THEN 'Packed' WHEN '7400' THEN 'Staged'
        WHEN '7600' THEN 'Manifested' WHEN '7800' THEN 'Loaded' WHEN '8000' THEN 'Shipped'
        WHEN '8590' THEN 'Work Completed' WHEN '9000' THEN 'Cancelled' ELSE d.MAXIMUM_STATUS
    END AS `Status Máximo`,
    d.ondas                 AS `Onda(s)`,
    d.tarefas_abertas       AS `Tarefas abertas`,
    d.qtd_cartons           AS `Cartons`,
    d.nf                    AS `NF`,

    DATE_FORMAT(d.criada,          '%d/%m/%Y %H:%i') AS `Criada`,
    DATE_FORMAT(d.liberada,        '%d/%m/%Y %H:%i') AS `Liberada (onda)`,
    DATE_FORMAT(d.tarefas_criadas, '%d/%m/%Y %H:%i') AS `Tarefas criadas`,
    DATE_FORMAT(d.picking_inicio,  '%d/%m/%Y %H:%i') AS `Início picking`,
    DATE_FORMAT(d.picking_fim,     '%d/%m/%Y %H:%i') AS `Fim picking`,
    DATE_FORMAT(d.pack_fim,        '%d/%m/%Y %H:%i') AS `Fim PACK (putwall)`,
    DATE_FORMAT(d.primeiro_carton, '%d/%m/%Y %H:%i') AS `Primeiro carton`,
    DATE_FORMAT(d.nf_emissao,      '%d/%m/%Y %H:%i') AS `Emissão NF`,
    DATE_FORMAT(d.staged,          '%d/%m/%Y %H:%i') AS `Staged`,
    DATE_FORMAT(d.manifested,      '%d/%m/%Y %H:%i') AS `Manifested`,
    DATE_FORMAT(d.loaded,          '%d/%m/%Y %H:%i') AS `Loaded`,
    DATE_FORMAT(d.shipped,         '%d/%m/%Y %H:%i') AS `Shipped`,
    DATE_FORMAT(d.ship_confirm,    '%d/%m/%Y %H:%i') AS `Ship confirm`,
    DATE_FORMAT(d.npgi,            '%d/%m/%Y %H:%i') AS `Npgi`,

    -- tempo entre etapas, em horas (negativo = a segunda veio antes da primeira)
    ROUND(TIMESTAMPDIFF(MINUTE, d.criada,      d.liberada)       / 60, 1) AS `h Criada → Liberada`,
    ROUND(TIMESTAMPDIFF(MINUTE, d.liberada,    d.picking_inicio) / 60, 1) AS `h Liberada → Início picking`,
    ROUND(TIMESTAMPDIFF(MINUTE, d.picking_inicio, d.picking_fim) / 60, 1) AS `h Picking`,
    ROUND(TIMESTAMPDIFF(MINUTE, d.picking_fim, d.nf_emissao)     / 60, 1) AS `h Fim picking → NF`,
    ROUND(TIMESTAMPDIFF(MINUTE, d.nf_emissao,  d.loaded)         / 60, 1) AS `h NF → Loaded`,
    ROUND(TIMESTAMPDIFF(MINUTE, d.loaded,      d.shipped)        / 60, 1) AS `h Loaded → Shipped`,
    ROUND(TIMESTAMPDIFF(MINUTE, d.liberada,    COALESCE(d.shipped, d.loaded)) / 60, 1) AS `h Liberada → Saída`,

    -- última etapa com data e há quanto tempo está parada nela
    CASE GREATEST(COALESCE(d.criada, 0), COALESCE(d.liberada, 0), COALESCE(d.tarefas_criadas, 0),
                  COALESCE(d.picking_inicio, 0), COALESCE(d.picking_fim, 0), COALESCE(d.pack_fim, 0),
                  COALESCE(d.primeiro_carton, 0), COALESCE(d.nf_emissao, 0), COALESCE(d.staged, 0),
                  COALESCE(d.manifested, 0), COALESCE(d.loaded, 0), COALESCE(d.shipped, 0), COALESCE(d.ship_confirm, 0))
        WHEN d.ship_confirm    THEN 'Ship confirm'
        WHEN d.shipped         THEN 'Shipped'
        WHEN d.loaded          THEN 'Loaded'
        WHEN d.manifested      THEN 'Manifested'
        WHEN d.staged          THEN 'Staged'
        WHEN d.nf_emissao      THEN 'Emissão NF'
        WHEN d.pack_fim        THEN 'Fim PACK'
        WHEN d.picking_fim     THEN 'Fim picking'
        WHEN d.primeiro_carton THEN 'Primeiro carton'
        WHEN d.picking_inicio  THEN 'Início picking'
        WHEN d.tarefas_criadas THEN 'Tarefas criadas'
        WHEN d.liberada        THEN 'Liberada'
        ELSE 'Criada'
    END AS `Última etapa`,
    ROUND(TIMESTAMPDIFF(MINUTE,
          GREATEST(COALESCE(d.criada, 0), COALESCE(d.liberada, 0), COALESCE(d.tarefas_criadas, 0),
                   COALESCE(d.picking_inicio, 0), COALESCE(d.picking_fim, 0), COALESCE(d.pack_fim, 0),
                   COALESCE(d.primeiro_carton, 0), COALESCE(d.nf_emissao, 0), COALESCE(d.staged, 0),
                   COALESCE(d.manifested, 0), COALESCE(d.loaded, 0), COALESCE(d.shipped, 0), COALESCE(d.ship_confirm, 0)),
          CONVERT_TZ(UTC_TIMESTAMP(), '+00:00', '-03:00')) / 60, 1) AS `Parado há (h)`
FROM datas d
ORDER BY d.ORDER_ID;


-- ---------------------------------------------------------------------------------------------------------------
-- Resultado 2: o passo a passo do activity tracking (cada leitura, movimento e mudança de status registrada).
-- Rode junto (o @orders de cima vale aqui). Só traz o que o banco ainda guarda (o app usa os últimos 7 dias).
SELECT
    a.ORDER_ID                                                         AS `Order`,
    DATE_FORMAT(CONVERT_TZ(a.ACTIVITY_DATE_TIME, '+00:00', '-03:00'), '%d/%m/%Y %H:%i:%s') AS `Quando`,
    a.TRANSACTION_TYPE_ID                                              AS `Transação`,
    a.CRITERIA_ID                                                      AS `Criteria`,
    a.OLD_STATUS                                                       AS `Status antes`,
    a.NEW_STATUS                                                       AS `Status depois`,
    a.CONTAINER_ID                                                     AS `Container`,
    a.SOURCE_LOCATION_ID                                               AS `De`,
    a.TARGET_LOCATION_ID                                               AS `Para`,
    a.USER_ID                                                          AS `Usuário`,
    a.TASK_ID                                                          AS `Tarefa`,
    a.ORDER_PLANNING_RUN_ID                                            AS `Onda`
FROM default_task.tsk_activity_tracking a
WHERE a.ORG_ID = 'BR_5078'
  AND a.ORDER_ID IN (
        SELECT DISTINCT TRIM(j.order_id)
        FROM JSON_TABLE(
            CONCAT('["',
                   REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(@orders, '"', ''), ' ', ''), CHAR(9), ''), CHAR(13), ''), CHAR(10), ','), ',', '","'),
                   '"]'),
            '$[*]' COLUMNS (order_id VARCHAR(50) PATH '$')
        ) AS j
        WHERE TRIM(j.order_id) <> '')
ORDER BY a.ORDER_ID, a.ACTIVITY_DATE_TIME;
