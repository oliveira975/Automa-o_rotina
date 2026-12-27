"""Rotina V330 em Flask (o app Streamlit, rotina_01.py, continua ao lado), com duas páginas:

  Planilha tratada   upload da planilha, as regras aplicadas (regras.py) e as tabelas B2C, ECOM PERSONA e B2B com
                     filtros, os agrupamentos e o Excel com as três abas
  Consultar orders   uma aba por consulta (consultas.py), sem depender da planilha

Usa as mesmas regras e consultas do Streamlit (regras.py, consultas.py, packed.py, pasta sql/) e a mesma conexão
(banco.py, com o mesmo .env). Tudo só leitura.

Rodar:   .venv\\Scripts\\python.exe app_flask.py      ->  http://localhost:5000
Opções no .env (ou no ambiente): FLASK_HOST (padrão 127.0.0.1: só este computador; 0.0.0.0 abre para a rede) e
FLASK_PORT (padrão 5000).

A planilha e cada consulta rodam numa thread, em lotes de consultas.TAMANHO_LOTE orders; a página mostra a barra de andamento e
recarrega quando termina. Cada lote fica em cache por 10 min (repetir a consulta não vai ao banco de novo).
"""
import hashlib
import io
import os
import threading
import time
import uuid

import pandas as pd
from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, session, url_for

import banco
import consultas
import regras

app = Flask(__name__)
app.secret_key = os.urandom(24)                       # só para lembrar a última consulta de cada aba
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024   # arquivo de orders de até 50 MB

CATALOGO = consultas.CATALOGO
CACHE_TTL = 600          # segundos que um lote fica guardado
JOB_TTL = 3600           # segundos que o resultado de uma consulta fica disponível
LINHAS_NA_TELA = 2000    # por tabela; o Excel traz todas

_engine = None
_trava = threading.Lock()
_cache = {}              # (chave, lote) -> (quando, resultado)
_jobs = {}               # id -> dados da consulta (andamento e resultado)
_planilhas = {}          # id -> planilha tratada (andamento, abas, avisos)
PLANILHA_PADRAO = os.path.join(banco.PASTA_PROJETO, "Base Justificativa peças.xlsx")
PLANILHA_TESTE = os.path.join(banco.PASTA_PROJETO, "exemplos", "planilha_teste.xlsx")   # dados inventados
FILTROS_PADRAO = ["Status", "Type", "Justificativa", "Responsavel", "Cliente", "Tipo", "Análise", "Shortage OLPN"]


def engine():
    global _engine
    with _trava:
        if _engine is None:
            _engine = banco.criar_engine()
        return _engine


def roda_lote(chave, lote):
    """Um lote numa consulta, com cache de 10 min. Erro de conexão vira aviso (e não fica no cache)."""
    agora = time.time()
    with _trava:
        guardado = _cache.get((chave, lote))
        if guardado and agora - guardado[0] < CACHE_TTL:
            return guardado[1]
    try:
        with engine().connect() as conn:
            r = CATALOGO[chave][2](conn, list(lote))
    except Exception as e:  # noqa: BLE001
        return {"tabelas": {}, "erros": {"Conexão com o banco": str(e)}}
    with _trava:
        for k in [k for k, (t, _) in _cache.items() if agora - t >= CACHE_TTL]:
            del _cache[k]
        _cache[(chave, lote)] = (agora, r)
    return r


def roda_job(job):
    try:
        resultados = []
        for lote in job["lotes"]:
            resultados.append(roda_lote(job["chave"], lote))
            job["feitos"] += 1
        job["resultado"] = consultas.juntar(resultados)
    except Exception as e:  # noqa: BLE001
        job["resultado"] = {"tabelas": {}, "erros": {"Consulta": str(e)}}
    job["fim"] = time.time()


def limpa_jobs():
    agora = time.time()
    with _trava:
        for k in [k for k, j in _jobs.items() if agora - j["criado"] > JOB_TTL]:
            del _jobs[k]


def job_da_aba(chave):
    j = _jobs.get(session.get(f"job_{chave}", ""))
    return j if j and j["chave"] == chave else None


def tabela_html(d):
    """A tabela para a tela (até LINHAS_NA_TELA linhas), sem índice e com vazio no lugar de NaN."""
    return d.head(LINHAS_NA_TELA).to_html(index=False, na_rep="", border=0, classes="tabela", escape=True)


# ---------------------------------------------------------------- páginas
@app.get("/")
def inicio():
    return redirect(url_for("planilha"))


@app.get("/consultar")
def consultar():
    limpa_jobs()
    chave = request.args.get("aba") or next(iter(CATALOGO))
    if chave not in CATALOGO:
        abort(404)
    job = job_da_aba(chave)
    tabelas = []
    if job and job["fim"]:
        tabelas = [(nome, len(d), tabela_html(d) if not d.empty else "") for nome, d in job["resultado"]["tabelas"].items()]
    return render_template("consultar.html", pagina="consultar", catalogo=CATALOGO, chave=chave, job=job, tabelas=tabelas,
                           linhas_na_tela=LINHAS_NA_TELA, max_orders=consultas.MAX_ORDERS,
                           tamanho_lote=consultas.TAMANHO_LOTE, mensagem=request.args.get("msg"))


@app.post("/consultar/<chave>")
def iniciar(chave):
    if chave not in CATALOGO:
        abort(404)
    orders = consultas.ler_orders(request.form.get("orders", ""))
    arquivo = request.files.get("arquivo")
    if arquivo and arquivo.filename:
        try:
            orders += consultas.orders_do_arquivo(arquivo.filename, arquivo.read())
        except Exception as e:  # noqa: BLE001
            return redirect(url_for("consultar", aba=chave, msg=f"Não consegui ler as orders de {arquivo.filename}: {e}"))
    orders = list(dict.fromkeys(orders))
    if not orders:
        return redirect(url_for("consultar", aba=chave, msg="Cole ou envie pelo menos uma order."))
    if len(orders) > consultas.MAX_ORDERS:
        return redirect(url_for("consultar", aba=chave,
                                msg=f"São {len(orders)} orders; o limite é {consultas.MAX_ORDERS} por consulta."))
    job = {"id": uuid.uuid4().hex, "chave": chave, "orders": len(orders), "lotes": consultas.em_lotes(orders),
           "feitos": 0, "fim": None, "resultado": None, "excel": None, "criado": time.time()}
    with _trava:
        _jobs[job["id"]] = job
    session[f"job_{chave}"] = job["id"]
    threading.Thread(target=roda_job, args=(job,), daemon=True).start()
    return redirect(url_for("consultar", aba=chave))


@app.get("/andamento/<job_id>")
def andamento(job_id):
    j = _jobs.get(job_id) or abort(404)
    return jsonify(feitos=j["feitos"], total=len(j["lotes"]), fim=bool(j["fim"]))


@app.get("/excel/<job_id>")
def excel(job_id):
    j = _jobs.get(job_id)
    if not j or not j["fim"]:
        abort(404)
    if j["excel"] is None:   # montado uma vez por consulta
        j["excel"] = consultas.excel_tabelas(j["resultado"]["tabelas"])
    titulo = CATALOGO[j["chave"]][0].replace(" ", "_").replace("/", "-").replace("→", "-")
    return send_file(io.BytesIO(j["excel"]), as_attachment=True,
                     download_name=f"{titulo}_{pd.Timestamp.now():%Y-%m-%d_%H%M}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------------------------------------------------------- planilha tratada
def trata_planilha(p, conteudo):
    def terminou(_aba):
        p["feitos"] += 1
    try:
        p["abas"], p["tem_nf"], p["erro"] = regras.processar(conteudo, engine(), ao_terminar=terminou)
        p["linhas"] = sum(len(t) for t in p["abas"].values())
    except ValueError as e:   # aba Export ou colunas faltando
        p["falha"] = f"Não consegui usar {p['origem']}: {e}"
    except Exception as e:  # noqa: BLE001
        p["falha"] = f"Não consegui tratar {p['origem']}: {e}"
    p["fim"] = time.time()


def limpa_planilhas():
    agora = time.time()
    with _trava:
        for k in [k for k, p in _planilhas.items() if agora - p["criado"] > JOB_TTL]:
            del _planilhas[k]


def planilha_da_sessao():
    return _planilhas.get(session.get("planilha", ""))


def filtros_da_url():
    """{coluna: [valores]} dos parâmetros f:<coluna> da URL."""
    return {k[2:]: request.args.getlist(k) for k in request.args if k.startswith("f:") and request.args.getlist(k)}


def url_sem(aba, extra, filtros, col, valor):
    """A URL da tabela sem um dos valores filtrados (o × da etiqueta)."""
    resto = {f"f:{c}": [x for x in vs if not (c == col and x == valor)] for c, vs in filtros.items()}
    return url_for("planilha", aba=aba, col=extra, **{k: v for k, v in resto.items() if v})


@app.post("/planilha")
def enviar_planilha():
    limpa_planilhas()
    escolha = request.form.get("origem")
    if escolha in ("pasta", "teste"):
        arq = PLANILHA_PADRAO if escolha == "pasta" else PLANILHA_TESTE
        if not os.path.exists(arq):
            return redirect(url_for("planilha", msg=f"Não achei {os.path.relpath(arq, banco.PASTA_PROJETO)}."))
        with open(arq, "rb") as f:
            conteudo = f.read()
        origem = (f"{os.path.basename(arq)} (da pasta do projeto)" if escolha == "pasta"
                  else "Planilha de teste (dados inventados)")
    else:
        f = request.files.get("planilha")
        if not f or not f.filename:
            return redirect(url_for("planilha", msg="Escolha a planilha (.xlsx) para enviar."))
        conteudo, origem = f.read(), f.filename
    marca = hashlib.sha1(conteudo).hexdigest()
    with _trava:   # a mesma planilha tratada há menos de 10 min: aproveita (não consulta o banco de novo)
        igual = next((p for p in _planilhas.values() if p["marca"] == marca and not p.get("falha")
                      and time.time() - p["criado"] < CACHE_TTL), None)
    if igual:
        session["planilha"] = igual["id"]
        return redirect(url_for("planilha"))
    p = {"id": uuid.uuid4().hex, "origem": origem, "marca": marca, "criado": time.time(), "feitos": 0, "fim": None,
         "abas": None, "tem_nf": True, "erro": None, "falha": None, "linhas": 0, "excel": {}}
    with _trava:
        _planilhas[p["id"]] = p
    session["planilha"] = p["id"]
    threading.Thread(target=trata_planilha, args=(p, conteudo), daemon=True).start()
    return redirect(url_for("planilha"))


@app.get("/planilha/andamento/<pid>")
def andamento_planilha(pid):
    p = _planilhas.get(pid) or abort(404)
    return jsonify(feitos=p["feitos"], total=3, fim=bool(p["fim"]))


@app.get("/planilha")
def planilha():
    limpa_planilhas()
    p = planilha_da_sessao()
    aba = request.args.get("aba") or regras.ABAS[0]
    if aba not in regras.ABAS and aba != "Agrupamentos":
        abort(404)
    ctx = dict(pagina="planilha", p=p, aba=aba, abas_nomes=regras.ABAS, mensagem=request.args.get("msg"),
               tem_padrao=os.path.exists(PLANILHA_PADRAO), tem_teste=os.path.exists(PLANILHA_TESTE),
               linhas_na_tela=LINHAS_NA_TELA)
    if p and p["fim"] and not p["falha"]:
        ctx["contagens"] = {a: len(t) for a, t in p["abas"].items()}
        if aba == "Agrupamentos":
            ctx["agrupamentos"] = [(nome, [(t, d.to_html(border=0, classes="tabela", na_rep=""))
                                           for t, d in regras.agrupamentos(dados).items()])
                                   for nome, dados in p["abas"].items()]
        else:
            dados = p["abas"][aba]
            filtros = filtros_da_url()
            extra = [c for c in request.args.getlist("col") if c in dados.columns]
            candidatas = regras.colunas_para_filtro(dados) if not dados.empty else []
            mostradas = [c for c in FILTROS_PADRAO + extra + list(filtros) if c in candidatas]
            mostradas = list(dict.fromkeys(mostradas))
            filtrado = regras.filtrar(dados, filtros)
            ctx.update(
                total=len(dados), linhas=len(filtrado),
                sem_justificativa=int(filtrado["Justificativa"].isna().sum()) if len(dados) else 0,
                packed=int((filtrado["Status"] == "Packed").sum()) if len(dados) else 0,
                filtros=[(c, sorted(dados[c].dropna().astype(str).unique()), filtros.get(c, [])) for c in mostradas],
                mais_colunas=[c for c in candidatas if c not in mostradas], colunas_extra=extra,
                filtros_url={f"f:{c}": v for c, v in filtros.items()},
                etiquetas=[(c, v, url_sem(aba, extra, filtros, c, v)) for c, vs in filtros.items() for v in vs],
                url_excel=url_for("excel_planilha", aba=aba, **{f"f:{c}": v for c, v in filtros.items()}),
                nome=f"Tabela {aba}", html=tabela_html(filtrado) if len(filtrado) else "")
    return render_template("planilha.html", **ctx)


@app.get("/planilha/excel")
def excel_planilha():
    p = planilha_da_sessao()
    if not p or not p["fim"] or p["falha"]:
        abort(404)
    aba = request.args.get("aba") if request.args.get("aba") in regras.ABAS else regras.ABAS[0]
    filtros = filtros_da_url()
    chave = (aba, tuple(sorted((c, tuple(v)) for c, v in filtros.items())))
    if chave not in p["excel"]:   # cada combinação de aba + filtros montada uma vez
        p["excel"][chave] = regras.excel_abas({**p["abas"], aba: regras.filtrar(p["abas"][aba], filtros)})
    return send_file(io.BytesIO(p["excel"][chave]), as_attachment=True,
                     download_name=f"V330_{pd.Timestamp.now():%Y-%m-%d_%H%M}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    porta = int(os.environ.get("FLASK_PORT") or 5000)
    print(f"Rotina V330 (Flask) em http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{porta}")
    try:
        from waitress import serve
        serve(app, host=host, port=porta, threads=8)
    except ImportError:
        app.run(host=host, port=porta, threaded=True)
