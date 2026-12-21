"""Aba Consultar orders: roda as consultas da pasta sql/ para uma lista de orders e aplica os dois IFs.

  sql/consulta_b2b_deliveries.sql  (Consulta B2B)  uma linha por carton
  sql/consulta_b2c_linha_tempo.sql (Consulta B2C)  uma linha por order, linha do tempo
  sql/rastreio_order.sql           (Rastreio)      etapas desde a liberação + passo a passo do activity tracking

Os arquivos são os mesmos que se roda no cliente SQL: o app troca o "SET @orders = '...';" do começo pelas orders
coladas na tela e roda cada comando na mesma conexão. Tudo só leitura.

Os dois IFs (packed.formula do B2C e packed.formula_b2b do B2B) rodam nos cartons da Consulta B2B, que tem todos os
campos que eles usam. Vale o do B2C quando o SLA da order é Ecom; o do B2B, no resto.
"""
import os
import re

import pandas as pd
from sqlalchemy import text

import packed

PASTA_SQL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sql")
ARQ_B2B = "consulta_b2b_deliveries.sql"
ARQ_B2C = "consulta_b2c_linha_tempo.sql"
ARQ_RASTREIO = "rastreio_order.sql"
MAX_ORDERS = 1000

# SLA da Consulta B2B que contam como B2C (usam o IF do B2C)
SLA_B2C = {"Ecom Partner Program", "Ecom Persona", "Ecom Regular"}


def ler_orders(texto):
    """Orders coladas (uma por linha, ou separadas por vírgula, espaço, ponto e vírgula), sem repetir, na ordem."""
    return list(dict.fromkeys(re.findall(r"[A-Za-z0-9_\-]+", texto or "")))


def comandos(arquivo):
    """Os comandos do arquivo .sql, sem os comentários e sem o SET @orders (o app define o @orders)."""
    with open(os.path.join(PASTA_SQL, arquivo), encoding="utf-8") as f:
        sql = f.read()
    sql = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
    sql = re.sub(r"SET\s+@orders\s*=\s*'.*?'\s*;", "", sql, flags=re.S | re.I)
    return [c.strip() for c in sql.split(";") if c.strip()]


def rodar(conn, arquivo, orders):
    """Lista de resultados (um DataFrame por SELECT do arquivo) para as orders."""
    conn.execute(text("SET @orders = :orders"), {"orders": "\n".join(orders)})
    return [pd.read_sql(text(c), conn) for c in comandos(arquivo)]


def analisar(cartons, criteria=None):
    """Põe nos cartons da Consulta B2B as colunas dos dois IFs e qual vale. criteria: {Carton: Criteria}."""
    d = cartons.copy()
    if d.empty:
        return d
    texto = d.select_dtypes(exclude="number").columns
    d[texto] = d[texto].astype(object).where(d[texto].notna(), "")   # o IF trata vazio como ''
    d["Criteria"] = d["Carton"].map(criteria or {}).fillna("") if "Carton" in d else ""
    linhas = d.to_dict("records")
    d["Análise IF B2C"] = [packed.formula(l) for l in linhas]
    d["Análise IF B2B"] = [packed.formula_b2b(l) for l in linhas]
    d["Grupo"] = d["SLA"].map(lambda s: "B2C" if s in SLA_B2C else "B2B")
    d["Análise"] = d["Análise IF B2C"].where(d["Grupo"] == "B2C", d["Análise IF B2B"])
    return d


def resumo(orders, cartons):
    """Uma linha por order colada: grupo, SLA, status, cartons e a análise (resultados distintos dos cartons)."""
    junta = lambda s: " / ".join(dict.fromkeys(x for x in s if x))  # noqa: E731
    base = pd.DataFrame({"Order": [str(o) for o in orders]})
    if cartons.empty:
        return base.assign(Análise="Não achado no banco")
    c = cartons.assign(Order=cartons["Delivery"].astype(str))
    g = c.groupby("Order").agg(**{
        "Grupo": ("Grupo", "first"),
        "SLA": ("SLA", "first"),
        "Cliente": ("Cliente", "first"),
        "Status Mínimo": ("Status Minimo Delivery", "first"),
        "Status Máximo": ("Status Maximo Delivery", "first"),
        "Nota Fiscal": ("Nota Fiscal", "first"),
        "PIN": ("PIN", "first"),
        "Cartons": ("Carton", lambda s: sum(1 for x in s if x)),
        "Análise": ("Análise", junta),
        "Análise IF B2C": ("Análise IF B2C", junta),
        "Análise IF B2B": ("Análise IF B2B", junta),
    }).reset_index()
    r = base.merge(g, on="Order", how="left")
    r["Análise"] = r["Análise"].fillna("Não achado no banco")
    r["Cartons"] = r["Cartons"].astype("Int64")
    return r


def dados_regras(conn, orders, erros):
    """As consultas que as justificativas usam, para as orders coladas. Devolve (por order, detalhes).
    Cada consulta que falhar vira uma mensagem em erros e as outras seguem."""
    orders = [str(o) for o in orders]
    por_order = pd.DataFrame({"Order": orders})
    det = {"tarefas": pd.DataFrame(), "alocacoes": pd.DataFrame(), "cartons": pd.DataFrame()}

    def tenta(chave, f):
        try:
            return f()
        except Exception as e:  # noqa: BLE001
            erros[chave] = str(e)
            return None

    # tarefas PICK/PACK e PACK em aberto: a mais recente decide Picking / Packing putwall (auditoria no B2B)
    t = tenta("tarefas", lambda: packed.tarefas_abertas(conn, orders))
    if t is not None and not t.empty:
        t = t.assign(Order=t["ORDER_ID"].astype(str).where(t["ORDER_ID"].astype(str).isin(orders),
                                                            t["ORIGINAL_ORDER_ID"].astype(str)))
        det["tarefas"] = t.sort_values(["Order", "CREATED_TIMESTAMP"], ascending=[True, False])
        ult = det["tarefas"].drop_duplicates("Order").set_index("Order")
        por_order["Tarefa aberta (mais recente)"] = por_order["Order"].map(ult["TYPE_ID"])
        por_order["Tarefas abertas"] = por_order["Order"].map(t.groupby("Order").size()).fillna(0).astype(int)

    # alocações (Work Allocation e inventário), com o texto do status: é onde aparece o Ready for CM
    a = tenta("alocacoes", lambda: packed.alocacoes(conn, orders))
    if a is not None and not a.empty:
        det["alocacoes"] = a
        txt = a.assign(x=a["Descricao"].fillna(a["Status"].astype(str)))
        for tabela, col in (("Work Allocation (wr_allocation)", "Alocação WR"), ("Inventário (dci_allocation)", "Alocação inventário")):
            g = txt[txt["Tabela"] == tabela].groupby("Order")["x"].apply(lambda s: " / ".join(dict.fromkeys(s)))
            por_order[col] = por_order["Order"].map(g)

    c = tenta("cliente", lambda: packed.clientes(conn, orders))
    if c is not None and not c.empty:
        por_order["Cliente (app)"] = por_order["Order"].map(c.assign(Order=c["Order"].astype(str)).set_index("Order")["Cliente"])

    # cartons Ecom de 7000 a 7800: etiquetas, Danfe, NF e minutos parado (regra Sem Marketplace)
    k = tenta("cartons", lambda: packed.cartons(conn, orders))
    if k is not None and not k.empty:
        det["cartons"] = k.assign(**{"Sem Marketplace": k["ORDER_ID"].isin(packed.sem_marketplace(k))})
        por_order["Sem Marketplace"] = por_order["Order"].isin(packed.sem_marketplace(k)).map({True: "Sim", False: "Não"})

    sh = tenta("shortage", lambda: packed.shortage_olpn(conn, orders))
    if sh is not None:
        por_order["Shortage OLPN"] = por_order["Order"].map(sh).fillna("Sem shortage no carton")

    pn = tenta("picked_nf", lambda: packed.picked_nf(conn, orders))
    if pn is not None and not pn.empty:
        pn = pn.set_index("Order")
        for col in pn.columns:
            por_order[col] = por_order["Order"].map(pn[col])

    co = tenta("criteria_order", lambda: packed.criteria_por_order(conn, orders))
    if co is not None:
        por_order["Criteria Order (7 dias)"] = por_order["Order"].map(co)
    return por_order, det


def consultar(conn, orders):
    """Roda as três consultas e os IFs. Cada consulta que falhar vira uma mensagem em 'erros' e as outras seguem.
    Devolve {'resumo', 'regras', 'detalhes', 'b2b', 'b2c', 'rastreio', 'atividades', 'erros'}."""
    out = {"b2b": pd.DataFrame(), "b2c": pd.DataFrame(), "rastreio": pd.DataFrame(),
           "atividades": pd.DataFrame(), "erros": {}}
    out["regras"], out["detalhes"] = dados_regras(conn, orders, out["erros"])
    for chave, arquivo in (("b2b", ARQ_B2B), ("b2c", ARQ_B2C), ("rastreio", ARQ_RASTREIO)):
        try:
            res = rodar(conn, arquivo, orders)
            out[chave] = res[0] if res else pd.DataFrame()
            if chave == "rastreio" and len(res) > 1:
                out["atividades"] = res[1]
        except Exception as e:  # noqa: BLE001
            out["erros"][chave] = str(e)
    criteria = {}
    if not out["b2b"].empty:
        try:   # Criteria da última atividade de cada carton (regra B2C_LABEL do IF do B2C)
            cc = packed.com_criteria(conn, out["b2b"][["Carton"]].drop_duplicates())
            criteria = dict(zip(cc["Carton"], cc["Criteria"]))
        except Exception as e:  # noqa: BLE001
            out["erros"]["criteria"] = str(e)
    out["b2b"] = analisar(out["b2b"], criteria)
    out["resumo"] = resumo(orders, out["b2b"])
    return out
