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


def consultar(conn, orders):
    """Roda as três consultas e os IFs. Cada consulta que falhar vira uma mensagem em 'erros' e as outras seguem.
    Devolve {'resumo', 'b2b', 'b2c', 'rastreio', 'atividades', 'erros'}."""
    out = {"b2b": pd.DataFrame(), "b2c": pd.DataFrame(), "rastreio": pd.DataFrame(),
           "atividades": pd.DataFrame(), "erros": {}}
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
