"""Aba Consultar orders: roda as consultas da pasta sql/ para uma lista de orders e aplica os dois IFs.

  sql/consulta_b2b_deliveries.sql  (Consulta B2B)  uma linha por carton
  sql/consulta_b2c_linha_tempo.sql (Consulta B2C)  uma linha por order, linha do tempo
  sql/rastreio_order.sql           (Rastreio)      etapas desde a liberação + passo a passo do activity tracking

Os arquivos são os mesmos que se roda no cliente SQL: o app troca o "SET @orders = '...';" do começo pelas orders
coladas na tela e roda cada comando na mesma conexão. Tudo só leitura.

Cada consulta tem a sua caixa de orders na tela. A Consulta B2B leva o IF do B2B (packed.formula_b2b) em cada
carton; a Consulta B2C leva o IF do B2C (packed.formula), calculado nos cartons das deliveries, como nas
justificativas.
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
ARQ_CLIENTE = "cliente_order.sql"
MAX_ORDERS = 30000     # por consulta (protege o banco)
TAMANHO_LOTE = 500     # orders por ida ao banco; as listas maiores vão em lotes e os resultados são juntados

def ler_orders(texto):
    """Orders coladas (uma por linha, ou separadas por vírgula, espaço, ponto e vírgula), sem repetir, na ordem."""
    return list(dict.fromkeys(re.findall(r"[A-Za-z0-9_\-]+", texto or "")))


def orders_do_arquivo(nome, conteudo):
    """Orders de um arquivo enviado: Excel/CSV pela coluna Order (ou a primeira coluna); TXT como texto colado."""
    import io
    nome = (nome or "").lower()
    if nome.endswith((".xlsx", ".xls", ".csv")):
        d = (pd.read_csv(io.BytesIO(conteudo), dtype=str, sep=None, engine="python") if nome.endswith(".csv")
             else pd.read_excel(io.BytesIO(conteudo), dtype=str))
        col = next((c for c in d.columns if str(c).strip().lower() in ("order", "orders", "delivery", "order_id")),
                   d.columns[0])
        return ler_orders("\n".join(d[col].dropna().astype(str).str.replace(r"\.0$", "", regex=True)))
    return ler_orders(conteudo.decode("utf-8", errors="ignore"))


def em_lotes(orders, tamanho=TAMANHO_LOTE):
    """[orders[0:500], orders[500:1000], ...]"""
    orders = list(orders)
    return [tuple(orders[i:i + tamanho]) for i in range(0, len(orders), tamanho)]


def juntar(resultados):
    """Junta os resultados dos lotes ({"tabelas", "erros"} de cada um) num só: as tabelas de mesmo nome são
    empilhadas; os erros ganham o número do lote quando há mais de um."""
    tabelas, erros = {}, {}
    varios = len(resultados) > 1
    for n, r in enumerate(resultados, 1):
        for nome, d in r["tabelas"].items():
            tabelas.setdefault(nome, []).append(d)
        for nome, e in r["erros"].items():
            erros[f"{nome} (lote {n})" if varios else nome] = e
    juntas = {}
    for nome, ds in tabelas.items():
        cheios = [d for d in ds if not d.empty]
        juntas[nome] = pd.concat(cheios, ignore_index=True) if cheios else ds[0]
    return {"tabelas": juntas, "erros": erros}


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


def junta(s):
    """Resultados distintos, na ordem, separados por ' / '."""
    return " / ".join(dict.fromkeys(str(x) for x in s if x))


def texto_vazio(d):
    """Colunas de texto sem NaN (o IF trata vazio como '')."""
    d = d.copy()
    texto = d.select_dtypes(exclude="number").columns
    d[texto] = d[texto].astype(object).where(d[texto].notna(), "")
    return d


def base_orders(orders):
    return pd.DataFrame({"Order": [str(o) for o in orders]})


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


# ---------------------------------------------------------------- as quatro consultas da aba (cada uma com sua caixa)
# Cada função devolve {"tabelas": {nome da aba: DataFrame}, "erros": {consulta: mensagem}}.

def consulta_b2b(conn, orders):
    """Consulta B2B (Consulta1, por carton) + IF do B2B em cada carton; resumo por order."""
    erros = {}
    try:
        res = rodar(conn, ARQ_B2B, orders)
        cartons = texto_vazio(res[0]) if res else pd.DataFrame()
    except Exception as e:  # noqa: BLE001
        return {"tabelas": {}, "erros": {"Consulta B2B": str(e)}}
    resumo = base_orders(orders)
    if not cartons.empty:
        cartons["Análise IF B2B"] = [packed.formula_b2b(l) for l in cartons.to_dict("records")]
        g = cartons.assign(Order=cartons["Delivery"].astype(str)).groupby("Order").agg(**{
            "SLA": ("SLA", "first"), "Cliente": ("Cliente", "first"),
            "Status Mínimo": ("Status Minimo Delivery", "first"), "Status Máximo": ("Status Maximo Delivery", "first"),
            "Nota Fiscal": ("Nota Fiscal", "first"), "PIN": ("PIN", "first"),
            "Cartons": ("Carton", lambda s: sum(1 for x in s if x)), "Análise IF B2B": ("Análise IF B2B", junta),
        }).reset_index()
        resumo = resumo.merge(g, on="Order", how="left")
        resumo["Cartons"] = resumo["Cartons"].astype("Int64")
    resumo["Análise IF B2B"] = resumo.get("Análise IF B2B", pd.Series(index=resumo.index, dtype=object)).fillna("Não achado no banco")
    return {"tabelas": {"Resumo B2B": resumo, "Cartons": cartons}, "erros": erros}


def consulta_b2c(conn, orders):
    """Consulta B2C (linha do tempo, por order) + IF do B2C. O IF usa os cartons das deliveries (posição, status do
    carton, cross reference, Criteria do activity tracking), como nas justificativas."""
    erros = {}
    linha = pd.DataFrame()
    try:
        res = rodar(conn, ARQ_B2C, orders)
        linha = res[0] if res else pd.DataFrame()
    except Exception as e:  # noqa: BLE001
        erros["Consulta B2C"] = str(e)
    deliv = pd.DataFrame()
    try:
        deliv = packed.deliveries(conn, orders)
        try:
            deliv = packed.com_criteria(conn, deliv)
        except Exception as e:  # noqa: BLE001
            erros["Criteria do activity tracking (B2C_LABEL)"] = str(e)
    except Exception as e:  # noqa: BLE001
        erros["Deliveries (IF do B2C)"] = str(e)
    if not deliv.empty:
        deliv = deliv.assign(**{"Análise IF B2C": [packed.formula(l) for l in deliv.to_dict("records")]})
    analise = packed.analise_por_order(deliv) if not deliv.empty else {}
    resumo = base_orders(orders)
    resumo["Análise IF B2C"] = resumo["Order"].map(analise).fillna("Não achado no banco")
    if not linha.empty:
        resumo = resumo.merge(linha.assign(order_id=linha["order_id"].astype(str)), left_on="Order",
                              right_on="order_id", how="left").drop(columns="order_id")
    return {"tabelas": {"Linha do tempo B2C": resumo, "Cartons (IF do B2C)": deliv}, "erros": erros}


def consulta_rastreio(conn, orders):
    """Rastreio: etapas desde a liberação (por order) e o passo a passo do activity tracking."""
    try:
        res = rodar(conn, ARQ_RASTREIO, orders)
    except Exception as e:  # noqa: BLE001
        return {"tabelas": {}, "erros": {"Rastreio": str(e)}}
    tabelas = {"Etapas": res[0] if res else pd.DataFrame()}
    if len(res) > 1:
        tabelas["Activity tracking"] = res[1]
    return {"tabelas": tabelas, "erros": {}}


def consulta_cliente(conn, orders):
    """Cliente, SLA e Canal de cada order (regras da Consulta B2B), com os campos de onde saem; resumo por cliente."""
    try:
        res = rodar(conn, ARQ_CLIENTE, orders)
    except Exception as e:  # noqa: BLE001
        return {"tabelas": {}, "erros": {"Cliente": str(e)}}
    c = res[0] if res else pd.DataFrame()
    por_order = base_orders(orders)
    if not c.empty:
        por_order = por_order.merge(c.assign(Order=c["Order"].astype(str)), on="Order", how="left")
    for col in ("Cliente", "SLA"):
        if col not in por_order:
            por_order[col] = pd.Series(None, index=por_order.index, dtype=object)
    por_order["Cliente"] = por_order["Cliente"].fillna("Não achado no banco")
    resumo = (por_order.assign(SLA=por_order["SLA"].fillna("")).groupby(["Cliente", "SLA"]).size()
              .rename("Orders").reset_index().sort_values("Orders", ascending=False, ignore_index=True))
    return {"tabelas": {"Cliente por order": por_order, "Orders por cliente": resumo}, "erros": {}}


def consulta_justificativas(conn, orders):
    """As consultas das regras de justificativa (tarefas, alocações/RFCM, cliente, cartons, shortage, picked -> NF)."""
    erros = {}
    por_order, det = dados_regras(conn, orders, erros)
    return {"tabelas": {"Dados das justificativas": por_order, "Tarefas abertas": det["tarefas"],
                        "Alocações (RFCM)": det["alocacoes"], "Cartons (Sem Marketplace)": det["cartons"]},
            "erros": erros}
