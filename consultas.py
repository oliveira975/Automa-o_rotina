"""Página Consultar orders: uma consulta por aba, para uma lista de orders, sem depender da planilha.

  Packed (os dois IFs), Packing B2B (local da OLPN), Marketplace, Pick/Pack, Activity tracking e Shortage OLPN:
  as consultas das regras (packed.py);
  Cliente: sql/cliente_order.sql (Cliente, SLA e Canal).

O arquivo .sql é o mesmo que se roda no cliente SQL: o app troca o "SET @orders = '...';" do começo pelas
orders da tela e roda cada comando na mesma conexão. Tudo só leitura.
"""
import os
import re

import pandas as pd
from sqlalchemy import text

import packed

PASTA_SQL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sql")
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


def excel_tabelas(tabelas):
    """Os bytes de um Excel com uma aba por tabela. O Excel não aceita \\ / ? * [ ] : no nome da aba, nem mais de
    31 caracteres: esses caracteres viram '-'."""
    import io
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for nome, d in tabelas.items():
            d.to_excel(w, sheet_name=re.sub(r"[\\/?*\[\]:]", "-", nome)[:31], index=False)
    return buf.getvalue()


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


def base_orders(orders):
    return pd.DataFrame({"Order": [str(o) for o in orders]})


def tenta(erros, nome, f):
    """Roda f(); se falhar, guarda a mensagem em erros[nome] e devolve None (as outras partes seguem)."""
    try:
        return f()
    except Exception as e:  # noqa: BLE001
        erros[nome] = str(e)
        return None


def resultado(tabelas, erros):
    return {"tabelas": tabelas, "erros": erros}


# ---------------------------------------------------------------- as consultas da aba (cada uma com sua caixa)
# Cada função devolve {"tabelas": {nome da aba: DataFrame}, "erros": {consulta: mensagem}}.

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


# clientes Ecom (packed.clientes) que levam o IF do B2C; o resto leva o do B2B
CLIENTES_B2C = {'Meli', 'Magalu', 'Netshoes', 'Centauro', 'Dafiti', 'Ecom Regular', 'Ecom Persona', 'SAC', 'SAC Persona'}


def consulta_packed(conn, orders):
    """Packed: os cartons das deliveries com os dois IFs (B2C e B2B) e, por order, a Análise do IF que vale para
    ela (B2C para os clientes Ecom, B2B para o resto)."""
    erros = {}
    deliv = tenta(erros, "Deliveries", lambda: packed.deliveries(conn, orders))
    if deliv is None:
        return resultado({}, erros)
    if not deliv.empty:
        com = tenta(erros, "Criteria do activity tracking (B2C_LABEL)", lambda: packed.com_criteria(conn, deliv))
        if com is not None:   # sem a Criteria, o IF do B2C segue sem a regra B2C_LABEL
            deliv = com
        registros = deliv.to_dict("records")
        deliv["Análise IF B2C"] = [packed.formula(l) for l in registros]
        deliv["Análise IF B2B"] = [packed.formula_b2b(l) for l in registros]
    cli = tenta(erros, "Cliente", lambda: packed.clientes(conn, orders))
    co = tenta(erros, "Criteria da order", lambda: packed.criteria_por_order(conn, orders)) or {}
    r = base_orders(orders)
    if cli is not None and not cli.empty:
        r["Cliente"] = r["Order"].map(cli.assign(Order=cli["Order"].astype(str)).set_index("Order")["Cliente"])
    else:
        r["Cliente"] = pd.Series(None, index=r.index, dtype=object)
    r["IF"] = r["Cliente"].isin(CLIENTES_B2C).map({True: "B2C", False: "B2B"})
    if not deliv.empty:
        g = deliv.groupby("Order").agg(**{
            "Status Mínimo": ("Status Minimo Delivery", "first"), "Status Máximo": ("Status Maximo Delivery", "first"),
            "Nota Fiscal": ("Nota Fiscal", "first"), "PIN": ("PIN", "first"),
            "Cartons": ("Carton", lambda x: sum(1 for c in x if c)),
            "Análise IF B2C": ("Análise IF B2C", junta), "Análise IF B2B": ("Análise IF B2B", junta)})
        r = r.merge(g.reset_index(), on="Order", how="left")
        r["Cartons"] = r["Cartons"].astype("Int64")
        r["Análise"] = r["Análise IF B2C"].where(r["IF"] == "B2C", r["Análise IF B2B"])
    if "Análise" not in r:
        r["Análise"] = pd.Series(None, index=r.index, dtype=object)
    r["Análise"] = r["Análise"].astype(object).where(r["Análise"].notna(), "Não achado no banco")
    r["Criteria Order (7 dias)"] = r["Order"].map(co)
    return resultado({"Packed por order": r, "Cartons (os dois IFs)": deliv}, erros)


def consulta_marketplace(conn, orders):
    """Marketplace: os cartons Ecom de 7000 a 7800 (etiquetas, Danfe, NF, minutos parado) e a regra Sem Marketplace
    (2 etiquetas, Meli/Netshoes, NF e Danfe OK e parado há mais de 1 h)."""
    erros = {}
    k = tenta(erros, "Cartons", lambda: packed.cartons(conn, orders))
    if k is None:
        return resultado({}, erros)
    sem = packed.sem_marketplace(k) if not k.empty else set()
    if not k.empty:
        k = k.assign(**{"Sem Marketplace": k["ORDER_ID"].isin(sem).map({True: "Sim", False: "Não"})})
    r = base_orders(orders)
    com_carton = set(k["ORDER_ID"].astype(str)) if not k.empty else set()
    r["Sem Marketplace"] = ["Sim" if o in sem else "Não" if o in com_carton else "Sem carton Ecom de 7000 a 7800"
                            for o in r["Order"]]
    if not k.empty:
        r["Cartons"] = r["Order"].map(k.groupby(k["ORDER_ID"].astype(str)).size()).astype("Int64")
    return resultado({"Marketplace por order": r, "Cartons": k}, erros)


def consulta_pickpack(conn, orders):
    """Pick/Pack: as tarefas PICK/PACK e PACK em aberto; a mais recente decide a justificativa do Allocated."""
    erros = {}
    t = tenta(erros, "Tarefas", lambda: packed.tarefas_abertas(conn, orders))
    if t is None:
        return resultado({}, erros)
    r = base_orders(orders)
    if not t.empty:
        lista = set(r["Order"])
        t = t.assign(Order=t["ORDER_ID"].astype(str).where(t["ORDER_ID"].astype(str).isin(lista),
                                                            t["ORIGINAL_ORDER_ID"].astype(str)))
        t = t.sort_values(["Order", "CREATED_TIMESTAMP"], ascending=[True, False])
        ult = t.drop_duplicates("Order").set_index("Order")
        r["Tarefa aberta (mais recente)"] = r["Order"].map(ult["TYPE_ID"])
        r["Criada em"] = r["Order"].map(ult["CREATED_TIMESTAMP"])
        r["Tarefas abertas"] = r["Order"].map(t.groupby("Order").size()).fillna(0).astype(int)
    else:
        r["Tarefa aberta (mais recente)"] = pd.Series(None, index=r.index, dtype=object)
        r["Tarefas abertas"] = 0
    r["Justificativa (se Allocated)"] = r["Tarefa aberta (mais recente)"].map({
        "PICK/PACK": "Atraso Operacional - Picking",
        "PACK": "Packing putwall (B2C/Persona) / Packing auditoria (B2B)"}).astype(object)
    r["Justificativa (se Allocated)"] = r["Justificativa (se Allocated)"].where(
        r["Justificativa (se Allocated)"].notna(), "Sem tarefa PICK/PACK ou PACK aberta")
    return resultado({"Pick/Pack por order": r, "Tarefas abertas": t}, erros)


def consulta_atividades(conn, orders):
    """Activity tracking dos últimos 7 dias: o passo a passo e, por order, a última atividade e a última Criteria."""
    erros = {}
    a = tenta(erros, "Activity tracking", lambda: packed.atividades(conn, orders))
    if a is None:
        return resultado({}, erros)
    r = base_orders(orders)
    if not a.empty:
        a = a.sort_values(["Order", "Quando"])
        ult = a.drop_duplicates("Order", keep="last").set_index("Order")
        crit = a[a["Criteria"].fillna("").astype(str).str.strip() != ""].drop_duplicates("Order", keep="last").set_index("Order")
        r["Atividades"] = r["Order"].map(a.groupby("Order").size()).fillna(0).astype(int)
        r["Última atividade"] = r["Order"].map(ult["Quando"])
        r["Última transação"] = r["Order"].map(ult["Transação"])
        r["Último local (Para)"] = r["Order"].map(ult["Para"])
        r["Última Criteria"] = r["Order"].map(crit["Criteria"])
    else:
        r["Atividades"] = 0
    return resultado({"Activity tracking por order": r, "Atividades": a}, erros)


def consulta_shortage(conn, orders):
    """Shortage OLPN: os cartons com shortage (totais por carton) e o resultado por order."""
    erros = {}
    m = tenta(erros, "Shortage no carton", lambda: packed.shortage_cartons(conn, orders))
    if m is None:
        return resultado({}, erros)
    r = base_orders(orders)
    r["Shortage OLPN"] = r["Order"].map(packed.shortage_por_order(m)).fillna("Sem shortage no carton")
    if not m.empty:
        r["Cartons com shortage"] = r["Order"].map(m.groupby("Order").size()).fillna(0).astype(int)
    return resultado({"Shortage por order": r, "Cartons com shortage": m}, erros)


def consulta_packing_b2b(conn, orders):
    """Packing B2B: o local atual dos cartons (OLPN) da order. É o que vai na coluna Análise das linhas Packing
    do B2B."""
    erros = {}
    d = tenta(erros, "Local da OLPN", lambda: packed.locais_olpn(conn, orders))
    if d is None:
        return resultado({}, erros)
    r = base_orders(orders)
    r["Análise"] = r["Order"].map(packed.local_por_order(d)).fillna(packed.SEM_OLPN)
    if not d.empty:
        r["Cartons"] = r["Order"].map(d.groupby("Order").size()).fillna(0).astype(int)
        r["Status dos cartons"] = r["Order"].map(d.groupby("Order")["Status Carton"].apply(junta))
    return resultado({"Packing B2B por order": r, "Cartons (local atual)": d}, erros)


# ---------------------------------------------------------------- catálogo: uma aba por consulta (Streamlit e Flask)
CATALOGO = {
    "packed": ("Packed", "Os cartons das deliveries com os dois IFs (B2C e B2B). Por order, a Análise é a do IF que "
                         "vale para ela: B2C para os clientes Ecom (Meli, Magalu, Netshoes, Ecom, SAC...), B2B para o "
                         "resto.", consulta_packed),
    "packing_b2b": ("Packing B2B", "O local atual (current location) dos cartons (OLPN) da order: é o que vai na "
                                   "coluna Análise das linhas Packing da Tabela B2B.", consulta_packing_b2b),
    "marketplace": ("Marketplace", "Os cartons Ecom de 7000 a 7800 (etiquetas, Danfe, NF, minutos parado) e a regra Sem "
                                   "Marketplace: 2 etiquetas, Meli/Netshoes, NF e Danfe OK e parado há mais de 1 h.",
                    consulta_marketplace),
    "pickpack": ("Pick/Pack", "As tarefas PICK/PACK e PACK em aberto; a mais recente decide a justificativa do "
                              "Allocated.", consulta_pickpack),
    "atividades": ("Activity tracking", "O passo a passo do activity tracking dos últimos 7 dias e, por order, a "
                                        "última atividade e a última Criteria.", consulta_atividades),
    "shortage": ("Shortage OLPN", "Os cartons com shortage (totais por carton) e o resultado por order: total (a gente "
                                  "roda), inventário (item picked/picking) ou parcial.", consulta_shortage),
    "cliente": ("Cliente", "Cliente, SLA e Canal de cada order (sql/cliente_order.sql), pelas regras da Consulta1 (B2B), "
                           "com os campos de onde eles saem; e quantas orders por cliente.", consulta_cliente),
}
