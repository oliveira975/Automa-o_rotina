"""Rotina V330 em Flask: a página Consultar orders (o app Streamlit, rotina_01.py, continua ao lado).

Usa as mesmas consultas e regras do Streamlit (consultas.py, packed.py, pasta sql/) e a mesma conexão (banco.py,
com o mesmo .env). Tudo só leitura.

Rodar:   .venv\\Scripts\\python.exe app_flask.py      ->  http://localhost:5000
Opções no .env (ou no ambiente): FLASK_HOST (padrão 127.0.0.1: só este computador; 0.0.0.0 abre para a rede) e
FLASK_PORT (padrão 5000).

Cada consulta roda numa thread, em lotes de consultas.TAMANHO_LOTE orders; a página mostra a barra de andamento e
recarrega quando termina. Cada lote fica em cache por 10 min (repetir a consulta não vai ao banco de novo).
"""
import io
import os
import threading
import time
import uuid

import pandas as pd
from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, session, url_for

import banco
import consultas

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
    return redirect(url_for("consultar"))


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
    return render_template("consultar.html", catalogo=CATALOGO, chave=chave, job=job, tabelas=tabelas,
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


if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    porta = int(os.environ.get("FLASK_PORT") or 5000)
    print(f"Rotina V330 (Flask) em http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{porta}")
    try:
        from waitress import serve
        serve(app, host=host, port=porta, threads=8)
    except ImportError:
        app.run(host=host, port=porta, threaded=True)
