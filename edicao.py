"""A edição da planilha tratada no navegador (Justificativa e Responsavel), salva na pasta salvas/ (fora do git):

  salvas/<id>.pkl    a planilha como saiu das regras (gravada uma vez)
  salvas/<id>.json   nome, data e linhas, para a lista de planilhas salvas
  salvas/<id>.jsonl  uma linha por alteração, gravada na hora; desfazer também é uma linha
  salvas/justificativas.json  as justificativas fora das regras, que entram na lista de todas as planilhas

Abrir uma planilha salva = ler o .pkl e refazer as alterações do .jsonl. Quem chama cuida da trava (uma edição por vez).
"""
import json
import os
import pickle
import re

import pandas as pd

import banco

PASTA = os.path.join(banco.PASTA_PROJETO, "salvas")
COLUNAS = ("Justificativa", "Responsavel")   # as únicas que dá para editar
TAMANHO_MAXIMO = 200
CAMPOS = ("id", "origem", "marca", "criado", "feitos", "fim", "abas", "tem_nf", "erro", "falha", "linhas")


def caminho(pid, ext):
    if not re.fullmatch(r"[0-9a-f]{32}", pid or ""):
        raise ValueError("planilha inválida")
    return os.path.join(PASTA, f"{pid}.{ext}")


def texto(v):
    """O valor de uma célula: texto sem espaços sobrando, ou None se vazia."""
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return None
    return " ".join(str(v).split()) or None


def prepara(p):
    """Os campos da edição numa planilha recém-tratada ou recém-aberta."""
    for d in p["abas"].values():
        for c in COLUNAS:
            d[c] = d[c].astype(object)
    p.update(historico=[], originais={}, versao=0)


def salvar(p):
    """Grava a planilha tratada (uma vez, antes da primeira edição)."""
    os.makedirs(PASTA, exist_ok=True)
    for ext, grava in (("pkl", lambda f: pickle.dump({c: p[c] for c in CAMPOS}, f)),
                       ("json", lambda f: f.write(json.dumps({c: p[c] for c in ("id", "origem", "criado", "linhas")},
                                                             ensure_ascii=False).encode("utf-8")))):
        tmp = caminho(p["id"], ext) + ".tmp"
        with open(tmp, "wb") as f:
            grava(f)
        os.replace(tmp, caminho(p["id"], ext))   # nunca fica pela metade


def _aplica(p, mudancas):
    for aba, i, col, antes, depois in mudancas:
        p["originais"].setdefault((aba, i, col), antes)
        p["abas"][aba].at[i, col] = depois
    p["versao"] += 1


def _anota(p, registro):
    with open(caminho(p["id"], "jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")


def abrir(pid):
    """A planilha salva, com as alterações refeitas, ou None se não existe."""
    try:
        with open(caminho(pid, "pkl"), "rb") as f:
            p = pickle.load(f)
    except (FileNotFoundError, ValueError):
        return None
    prepara(p)
    p["excel"] = {}
    try:
        with open(caminho(pid, "jsonl"), encoding="utf-8") as f:
            linhas = f.read().split("\n")
    except FileNotFoundError:
        return p
    boas = []
    for linha in filter(None, linhas):
        try:
            r = json.loads(linha)
        except ValueError:   # o computador desligou no meio da gravação: vale até a anterior
            with open(caminho(pid, "jsonl"), "w", encoding="utf-8") as f:
                f.writelines(b + "\n" for b in boas)
            break
        boas.append(linha)
        if r == "desfaz":
            _aplica(p, [(a, i, c, d, x) for a, i, c, x, d in p["historico"].pop()])
        else:
            p["historico"].append(r)
            _aplica(p, r)
    return p


def listar(quantas=8):
    """As planilhas salvas mais recentes: id, origem, criado, linhas e quantas alterações."""
    try:
        nomes = [n[:-5] for n in os.listdir(PASTA) if re.fullmatch(r"[0-9a-f]{32}\.json", n)]
    except FileNotFoundError:
        return []
    salvas = []
    for pid in nomes:
        try:
            with open(caminho(pid, "json"), encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            continue
        salvas.append(s)
    salvas = sorted(salvas, key=lambda s: -s["criado"])[:quantas]
    for s in salvas:
        try:
            with open(caminho(s["id"], "jsonl"), encoding="utf-8") as f:
                s["alteracoes"] = sum(-1 if linha.strip() == '"desfaz"' else 1 for linha in f)
        except FileNotFoundError:
            s["alteracoes"] = 0
    return salvas


def extras():
    """As justificativas fora das regras já usadas ou adicionadas, em ordem alfabética."""
    try:
        with open(os.path.join(PASTA, "justificativas.json"), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return []


def grava_extras(lista):
    os.makedirs(PASTA, exist_ok=True)
    arq = os.path.join(PASTA, "justificativas.json")
    with open(arq + ".tmp", "w", encoding="utf-8") as f:
        json.dump(sorted(lista, key=str.lower), f, ensure_ascii=False, indent=1)
    os.replace(arq + ".tmp", arq)


def editada(p, aba, i, col):
    """A célula está diferente do que saiu das regras?"""
    chave = (aba, i, col)
    return chave in p["originais"] and texto(p["abas"][aba].at[i, col]) != p["originais"][chave]


def total_editadas(p):
    return sum(editada(p, *k) for k in p["originais"])


def _resposta(p, mudancas):
    sem = sum((d is None) - (a is None) for _, _, c, a, d in mudancas if c == "Justificativa")
    return {"celulas": [{"aba": a, "i": i, "col": c, "valor": d or "", "editada": editada(p, a, i, c)}
                        for a, i, c, _, d in mudancas],
            "sem": sem, "alteradas": total_editadas(p), "desfazer": len(p["historico"])}


def editar(p, pedidos):
    """Aplica [(aba, linha, coluna, valor)] como uma alteração só (um desfazer). ValueError se algo não vale: aí nada
    muda. Grava no disco antes de mudar na memória."""
    mudancas, indices = {}, {a: set(d.index) for a, d in p["abas"].items()}
    for aba, i, col, valor in pedidos:
        if aba not in indices or type(i) is not int or i not in indices[aba] or col not in COLUNAS:
            raise ValueError("célula inválida")
        if valor is not None and not isinstance(valor, str):
            raise ValueError("valor inválido")
        depois = texto(valor)
        if depois and len(depois) > TAMANHO_MAXIMO:
            raise ValueError(f"o texto passa de {TAMANHO_MAXIMO} caracteres")
        antes = texto(p["abas"][aba].at[i, col])
        mudancas[(aba, i, col)] = [aba, i, col, antes, depois]   # célula repetida: vale a última
    mudancas = [m for m in mudancas.values() if m[3] != m[4]]
    if mudancas:
        _anota(p, mudancas)
        p["historico"].append(mudancas)
        _aplica(p, mudancas)
    return _resposta(p, mudancas)


def desfazer(p):
    """Volta a última alteração."""
    if not p["historico"]:
        return _resposta(p, [])
    _anota(p, "desfaz")
    volta = [[a, i, c, d, x] for a, i, c, x, d in p["historico"].pop()]
    _aplica(p, volta)
    return _resposta(p, volta)
