"""Gera exemplos/planilha_teste.xlsx: uma planilha de entrada INVENTADA, no formato da aba Export, para testar o app
sem dados reais (pode ir para o GitHub).

As orders começam com 9 (B2C, 9 dígitos) e 8 (B2B, 10 dígitos), para não se confundir com orders reais. O
banco_teste.py também cria os dados delas no banco local de teste, então a planilha passa por todas as regras.

Uso:  .venv\\Scripts\\python.exe planilha_teste.py
"""
import os
import random

import pandas as pd

PASTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exemplos")
ARQUIVO = os.path.join(PASTA, "planilha_teste.xlsx")

# (SLA, canal, B2B?, {Status: quantidade})
GRUPOS = [
    ("ECOM PURE", "Ecom Regular", False, {"Allocated": 90, "Packed": 45, "Released": 8, "Shortage": 4, "Cancelled": 3}),
    ("ECOM PP", "Ecom Partner Program", False, {"Allocated": 55, "Packed": 60, "Released": 8, "Shortage": 3}),
    ("SAC", "Ecom Regular", False, {"Allocated": 6, "Packed": 4}),
    ("ECOM PERSONA", "Ecom Personalização", False, {"Allocated": 8, "Packed": 10, "Released": 2}),
    ("FRANCHISE", "FRANCHISE", True, {"Allocated": 25, "Packed": 6, "Packing": 4, "Released": 20}),
    ("WHS KEY ACCOUNT", "KEY ACCOUNT PHO", True, {"Allocated": 4, "Packing": 5, "Released": 5}),
    ("WHS OTHERS", "Wholesales", True, {"Allocated": 15, "Packed": 4, "Released": 25}),
    ("PROMO 24H", "MKT", True, {"Allocated": 4, "Packed": 3, "Released": 2}),
]


def gerar(semente=330):
    rnd = random.Random(semente)
    base = pd.Timestamp.now().normalize() - pd.Timedelta(days=3)
    linhas, n_b2c, n_b2b = [], 0, 0
    for sla, canal, b2b, status_qtd in GRUPOS:
        for status, qtd in status_qtd.items():
            for _ in range(qtd):
                if b2b:
                    n_b2b += 1
                    order = str(8000000000 + n_b2b)
                else:
                    n_b2c += 1
                    order = str(900000000 + n_b2c)
                criacao = base + pd.Timedelta(minutes=rnd.randint(0, 60 * 24 * 2))
                pecas = rnd.choice([1, 1, 1, 2, 3]) if not b2b else rnd.randint(5, 300)
                packed = data_nf = None
                if status == "Packed":
                    packed = criacao + pd.Timedelta(hours=rnd.randint(2, 30), minutes=rnd.randint(0, 59))
                    sorteio = rnd.random()
                    if sorteio < 0.70:        # NF logo depois do packed
                        data_nf = packed + pd.Timedelta(minutes=rnd.randint(2, 50))
                    elif sorteio < 0.85:      # NF mais de 1 h depois (Impacto de nota, se 1 peça)
                        data_nf = packed + pd.Timedelta(hours=rnd.randint(2, 10))
                    # o resto fica sem NF (Sem nota)
                detalhe = rnd.choices(["Em Análise", "Cancelamento", "Divergência Pedido"], weights=[92, 5, 3])[0]
                linhas.append({
                    "Order": order, "Result original": "Not Loaded", "SLA": sla, "canal": canal, "Status": status,
                    "Data de criação": criacao, "npgi": criacao.normalize() + pd.Timedelta(days=3, hours=23),
                    "Data base": criacao.normalize(), "packed": packed, "Data NF": data_nf,
                    "Dias a adicionar SLA": float(rnd.choice([0, 1, 2])), "Dias a adicionar feriados": 0.0,
                    "Target original date": base + pd.Timedelta(days=6), "Data shipped": None,
                    "Status_Analise": "Em Análise", "Detalhe_Analise": detalhe,
                    "Justificativa": None, "Responsavel": None, "Peças": float(pecas),
                })
    return pd.DataFrame(linhas)


if __name__ == "__main__":
    os.makedirs(PASTA, exist_ok=True)
    d = gerar()
    with pd.ExcelWriter(ARQUIVO, engine="openpyxl") as w:
        d.to_excel(w, sheet_name="Export", index=False)
    print(f"{ARQUIVO}: {len(d)} linhas")
    print(d.groupby(["SLA", "Status"]).size().to_string())
