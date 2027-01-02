"""Rotina V330 em Flask (o app Streamlit, rotina_01.py, continua ao lado), com quatro páginas:

  Planilha tratada   upload da planilha, as regras aplicadas (regras.py) e as tabelas B2C, ECOM PERSONA e B2B com
                     filtros, a edição de Justificativa e Responsavel na tela (edicao.py), os agrupamentos e o Excel
  Resumo do dia      upload da planilha do dia e os agrupamentos dela; as regras rodam (com o
                     banco) e entram os agrupamentos de justificativa
  Agregação          upload da planilha já tratada (o Excel baixado, com os ajustes) e só os agrupamentos, sem banco
  Consultar orders   uma aba por consulta (consultas.py), sem depender da planilha

Usa as mesmas regras e consultas do Streamlit (regras.py, consultas.py, packed.py, pasta sql/) e a mesma conexão
(banco.py, com o mesmo .env). Tudo só leitura.

Rodar:   .venv\\Scripts\\python.exe app_flask.py      ->  http://localhost:5012
Opções no .env (ou no ambiente): FLASK_HOST (padrão 127.0.0.1: só este computador; 0.0.0.0 abre para a rede) e
FLASK_PORT (padrão 5012).

A planilha e cada consulta rodam numa thread, em lotes de consultas.TAMANHO_LOTE orders; a página mostra a barra de andamento e
recarrega quando termina. Cada lote fica em cache por 10 min (repetir a consulta não vai ao banco de novo).
"""
import hashlib
import html
import io
import os
import threading
import time
import uuid

import pandas as pd
from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, session, url_for

import banco
import consultas
import edicao
import packed
import regras

app = Flask(__name__)


def chave_da_sessao():
    """A chave do cookie, guardada em salvas/: ao reabrir o app, o navegador volta para a mesma planilha."""
    arq = os.path.join(edicao.PASTA, "sessao.key")
    os.makedirs(edicao.PASTA, exist_ok=True)
    if not os.path.exists(arq):
        with open(arq, "wb") as f:
            f.write(os.urandom(32))
    with open(arq, "rb") as f:
        return f.read()


app.secret_key = chave_da_sessao()
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024   # arquivo de orders de até 50 MB

CATALOGO = consultas.CATALOGO
CACHE_TTL = 600          # segundos que um lote fica guardado
JOB_TTL = 3600           # segundos que o resultado de uma consulta fica disponível
LINHAS_NA_TELA = 2000    # por tabela; o Excel traz todas

_engine = None
_trava = threading.Lock()
_trava_edicao = threading.RLock()   # uma edição (ou abertura de planilha salva) por vez
_cache = {}              # (chave, lote) -> (quando, resultado)
_jobs = {}               # id -> dados da consulta (andamento e resultado)
_planilhas = {}          # id -> planilha tratada (andamento, abas, avisos)
_resumos = {}            # id -> planilha do Resumo do dia ou da Agregação (as partes e o Excel)
PLANILHA_PADRAO = os.path.join(banco.PASTA_PROJETO, "Base Justificativa peças.xlsx")
PLANILHA_TESTE = os.path.join(banco.PASTA_PROJETO, "exemplos", "planilha_teste.xlsx")   # dados inventados
FILTROS_PADRAO = ["Status", "Type", "Justificativa", "Responsavel", "Cliente", "Tipo", "Análise"]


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


@app.template_filter("data_hora")
def data_hora(segundos):
    return time.strftime("%d/%m/%Y %H:%M", time.localtime(segundos))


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
        edicao.prepara(p)
        edicao.salvar({**p, "fim": time.time()})
    except ValueError as e:   # aba Export ou colunas faltando
        p["falha"] = f"Não consegui usar {p['origem']}: {e}"
    except Exception as e:  # noqa: BLE001
        p["falha"] = f"Não consegui tratar {p['origem']}: {e}"
    p["fim"] = time.time()


def limpa_planilhas():
    agora = time.time()
    with _trava:
        for guardadas in (_planilhas, _resumos):
            for k in [k for k, p in guardadas.items() if agora - p.get("usado", p["criado"]) > JOB_TTL]:
                del guardadas[k]


def planilha_da_sessao():
    """A planilha aberta neste navegador: da memória ou, depois de 1 h parada ou de reabrir o app, da pasta salvas/."""
    pid = session.get("planilha", "")
    p = _planilhas.get(pid)
    if p is None and pid:
        with _trava_edicao:
            p = _planilhas.get(pid) or edicao.abrir(pid)
            if p:
                with _trava:
                    _planilhas[pid] = p
    if p:
        p["usado"] = time.time()
    return p


def lembra_planilha(pid):
    session["planilha"] = pid
    session.permanent = True   # continua valendo depois de fechar o navegador


def celulas(col):
    """Os textos de uma coluna para a tela: vazio no lugar de NaN, data sem segundos, inteiro sem .0."""
    if pd.api.types.is_datetime64_any_dtype(col):
        so_data = (col.dropna() == col.dropna().dt.normalize()).all()
        return col.dt.strftime("%Y-%m-%d" if so_data else "%Y-%m-%d %H:%M").fillna("").tolist()
    return ["" if pd.isna(v) else str(int(v)) if isinstance(v, float) and v.is_integer() else str(v) for v in col]


def grupo_html(t):
    """Um agrupamento para a tela: uma linha só de cabeçalho (o nome das linhas no canto) e 1.234 com ponto."""
    t = t.map(lambda v: f"{v:,}".replace(",", "."))
    return t.rename_axis(index=None, columns=t.index.name).to_html(border=0, classes="tabela")


def colunas_repetidas(d, filtrado):
    """As colunas que não ajudam a decidir: com o mesmo valor em toda a aba ou vazias nas linhas do filtro. Saem só da
    tela."""
    fixas = ("Order", "SLA", "Status", *edicao.COLUNAS)
    return [c for c in d.columns if c not in fixas
            and (len(d) > 1 and d[c].nunique(dropna=False) <= 1 or filtrado[c].isna().all())]


def tabela_editavel(p, aba, d):
    """A tabela da tela com a caixa de marcar, a Order, as colunas editáveis e o resto (até LINHAS_NA_TELA linhas)."""
    fora = {"Order", *edicao.COLUNAS, *colunas_repetidas(p["abas"][aba], d)}
    d = d.head(LINHAS_NA_TELA)
    cols = ["Order", *edicao.COLUNAS] + [c for c in d.columns if c not in fora]
    e = html.escape
    datas = {c for c in cols if pd.api.types.is_datetime64_any_dtype(d[c])}
    partes = ['<table class="tabela editavel"><thead><tr><th class="marca-linha"><input type="checkbox" id="marca-todas" '
              'title="Marcar as linhas da tela"></th>', *(f"<th>{e(str(c))}</th>" for c in cols), "</tr></thead><tbody>"]
    for i, linha in zip(d.index, zip(*(celulas(d[c]) for c in cols))):
        partes.append(f'<tr data-i="{i}"><td class="marca-linha"><input type="checkbox" aria-label="Marcar a linha"></td>')
        for c, v in zip(cols, linha):
            if c in edicao.COLUNAS:
                partes.append(f'<td class="ed{" editada" if edicao.editada(p, aba, i, c) else ""}" data-col="{c}">{e(v)}</td>')
            elif c in datas and v:   # 24/12/26 09:51; data-v guarda 2026-12-24 09:51, para ordenar
                dia, _, hora = v.partition(" ")
                partes.append(f'<td data-v="{v}"><span class="data">{dia[8:]}/{dia[5:7]}/{dia[2:4]}</span> {hora}</td>')
            else:
                partes.append(f"<td{' class=order' if c == 'Order' else ''}>{e(v)}</td>")
        partes.append("</tr>")
    return "".join(partes) + "</tbody></table>"


JUSTIFICATIVAS_DAS_REGRAS = ["Atraso Operacional - Picking", regras.PACK_PUTWALL, regras.PACK_AUDITORIA, packed.RFCM,
                             packed.HELD_CM, "Sem nota", "Sem Marketplace", "Impacto de nota", "Issue de Interface", "Shortage",
                             "Pedido de Cancelamento", "Pedido de Divergência"]


def opcoes_da_edicao(p):
    """{coluna: valores} para as listas da edição: os das regras, as justificativas extras e os da planilha."""
    fixas = {"Justificativa": JUSTIFICATIVAS_DAS_REGRAS + edicao.extras(), "Responsavel": regras.RESPONSAVEIS}
    return {c: sorted({*fixas[c], *(v for d in p["abas"].values() for v in d[c].dropna().astype(str))}, key=str.lower)
            for c in edicao.COLUNAS}


def filtros_da_url():
    """{coluna: [valores]} dos parâmetros f:<coluna> da URL."""
    return {k[2:]: request.args.getlist(k) for k in request.args if k.startswith("f:") and request.args.getlist(k)}


def url_sem(aba, extra, filtros, col, valor):
    """A URL da tabela sem um dos valores filtrados (o × da etiqueta)."""
    resto = {f"f:{c}": [x for x in vs if not (c == col and x == valor)] for c, vs in filtros.items()}
    return url_for("planilha", aba=aba, col=extra, **{k: v for k, v in resto.items() if v})


def planilha_enviada():
    """(conteúdo, origem) da planilha do formulário: a enviada, a da pasta ou a de teste. ValueError se não veio."""
    escolha = request.form.get("origem")
    if escolha in ("pasta", "teste"):
        arq = PLANILHA_PADRAO if escolha == "pasta" else PLANILHA_TESTE
        if not os.path.exists(arq):
            raise ValueError(f"Não achei {os.path.relpath(arq, banco.PASTA_PROJETO)}.")
        with open(arq, "rb") as f:
            return f.read(), (f"{os.path.basename(arq)} (da pasta do projeto)" if escolha == "pasta"
                              else "Planilha de teste (dados inventados)")
    f = request.files.get("planilha")
    if not f or not f.filename:
        raise ValueError("Escolha a planilha (.xlsx) para enviar.")
    return f.read(), f.filename


@app.post("/planilha")
def enviar_planilha():
    limpa_planilhas()
    try:
        conteudo, origem = planilha_enviada()
    except ValueError as e:
        return redirect(url_for("planilha", msg=str(e)))
    marca = hashlib.sha1(conteudo).hexdigest()
    with _trava:   # a mesma planilha tratada há menos de 10 min: aproveita (não consulta o banco de novo)
        igual = next((p for p in _planilhas.values() if p["marca"] == marca and not p.get("falha")
                      and time.time() - p["criado"] < CACHE_TTL), None)
    if igual:
        lembra_planilha(igual["id"])
        return redirect(url_for("planilha"))
    p = {"id": uuid.uuid4().hex, "origem": origem, "marca": marca, "criado": time.time(), "feitos": 0, "fim": None,
         "abas": None, "tem_nf": True, "erro": None, "falha": None, "linhas": 0, "excel": {}}
    with _trava:
        _planilhas[p["id"]] = p
    lembra_planilha(p["id"])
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
               linhas_na_tela=LINHAS_NA_TELA, salvas=edicao.listar())
    if p and p["fim"] and not p["falha"]:
        ctx.update(alteradas=edicao.total_editadas(p), desfazer=len(p["historico"]))
        ctx["contagens"] = {a: len(t) for a, t in p["abas"].items()}
        if aba == "Agrupamentos":
            ctx["agrupamentos"] = [(nome, [(t, grupo_html(d))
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
                filtros=[(c, [regras.VAZIO] * bool(dados[c].isna().any()) + sorted(dados[c].dropna().astype(str).unique()),
                          filtros.get(c, [])) for c in mostradas],
                mais_colunas=[c for c in candidatas if c not in mostradas], colunas_extra=extra,
                filtros_cru=filtros, filtros_url={f"f:{c}": v for c, v in filtros.items()},
                etiquetas=[(c, v, url_sem(aba, extra, filtros, c, v)) for c, vs in filtros.items() for v in vs],
                url_excel=url_for("excel_planilha", aba=aba, **{f"f:{c}": v for c, v in filtros.items()}),
                nome=f"Tabela {aba}", html=tabela_editavel(p, aba, filtrado) if len(filtrado) else "",
                extras=edicao.extras(), orders=celulas(filtrado["Order"]), opcoes=opcoes_da_edicao(p), ocultas=colunas_repetidas(dados, filtrado), tamanho_maximo=edicao.TAMANHO_MAXIMO)
    return render_template("planilha.html", **ctx)


@app.post("/planilha/abrir/<pid>")
def abrir_planilha(pid):
    if edicao.abrir(pid) is None:
        return redirect(url_for("planilha", msg="Não achei essa planilha salva."))
    lembra_planilha(pid)
    return redirect(url_for("planilha"))


def edita(acao):
    """Roda acao(planilha, pedido em JSON) com a trava e devolve a resposta em JSON (erro: {"erro": mensagem})."""
    pedido = request.get_json()
    with _trava_edicao:
        p = planilha_da_sessao()
        if not p or not p["fim"] or p["falha"]:
            return jsonify(erro="A planilha não está mais aberta. Recarregue a página."), 404
        if pedido.get("planilha") != p["id"]:   # outra planilha foi aberta em outra guia
            return jsonify(erro="Outra planilha foi aberta neste navegador. Recarregue a página."), 409
        try:
            return jsonify(acao(p, pedido))
        except (KeyError, TypeError, ValueError) as e:
            return jsonify(erro=str(e)), 400
        except OSError as e:
            return jsonify(erro=f"Não consegui gravar na pasta salvas: {e}"), 500


@app.post("/planilha/editar")
def editar_planilha():
    """{"planilha", "aba", "celulas": [{"i", "col", "valor"}]} ou, para todas as linhas do filtro (também as que não
    estão na tela), {"planilha", "aba", "filtros", "linhas": quantas a tela diz que são, "valores": {coluna: valor}}."""
    def acao(p, pedido):
        aba, extras = pedido["aba"], edicao.extras()
        conhecidas = {j.lower(): j for j in extras + JUSTIFICATIVAS_DAS_REGRAS}

        def escrita(col, valor):   # "sem NOTA" vira "Sem nota": a mesma justificativa não se divide na Agregação
            if col == "Responsavel":
                return regras.grafia_responsavel(valor)
            v = edicao.texto(valor) if isinstance(valor, str) else None
            return conhecidas.get(v.lower(), valor) if v and col == "Justificativa" else valor

        def aplica(pedidos):
            r = edicao.editar(p, [(a, i, c, escrita(c, v)) for a, i, c, v in pedidos])
            novas = {}
            for c in r["celulas"]:
                if c["col"] == "Justificativa" and c["valor"] and c["valor"].lower() not in conhecidas:
                    novas.setdefault(c["valor"].lower(), c["valor"])
            if novas:   # fora das regras: fica na lista das próximas planilhas
                edicao.grava_extras(extras + list(novas.values()))
                r.update(lista_de_justificativas(p))
            return r

        if "celulas" in pedido:
            return aplica([(aba, c["i"], c["col"], c["valor"]) for c in pedido["celulas"]])
        d = regras.filtrar(p["abas"][aba], pedido["filtros"])
        if len(d) != pedido["linhas"]:
            raise ValueError("as linhas deste filtro mudaram com as edições. Recarregue a página e aplique de novo")
        return aplica([(aba, int(i), c, v) for i in d.index for c, v in pedido["valores"].items()])
    return edita(acao)


def lista_de_justificativas(p):
    return {"extras": edicao.extras(), "opcoes": opcoes_da_edicao(p)["Justificativa"]}


@app.post("/planilha/justificativas")
def mudar_justificativas():
    """{"planilha", "adicionar": texto} ou {"planilha", "remover": texto}: a lista das que estão fora das regras.
    Remover tira só da lista; as células que já usam a justificativa não mudam."""
    def acao(p, pedido):
        extras = edicao.extras()
        nova = edicao.texto(pedido.get("adicionar"))
        if nova:
            if len(nova) > edicao.TAMANHO_MAXIMO:
                raise ValueError(f"o texto passa de {edicao.TAMANHO_MAXIMO} caracteres")
            if nova.lower() in {j.lower() for j in extras + JUSTIFICATIVAS_DAS_REGRAS}:
                raise ValueError("essa justificativa já está na lista")
            edicao.grava_extras(extras + [nova])
        elif pedido.get("remover") in extras:
            edicao.grava_extras([j for j in extras if j != pedido["remover"]])
        return lista_de_justificativas(p)
    return edita(acao)


@app.post("/planilha/desfazer")
def desfazer_planilha():
    return edita(lambda p, _: edicao.desfazer(p))


@app.post("/planilha/agregar")
def agregar_planilha():
    """Leva a planilha aberta, com as edições, para a página Agregação."""
    p = planilha_da_sessao()
    if not p or not p["fim"] or p["falha"]:
        return redirect(url_for("planilha"))
    with _trava_edicao:
        partes = regras.encurta_atraso(regras.partes_do_resumo(list(p["abas"].values())))
    agora = time.time()
    r = {"id": uuid.uuid4().hex, "pagina": "agregacao", "origem": p["origem"], "marca": None, "criado": agora,
         "partes": partes, "feitos": 3, "fim": agora, "tratada": True, "pronta": True, "erro": None, "falha": None,
         "excel": None}
    with _trava:
        _resumos[r["id"]] = r
    session["agregacao"] = r["id"]
    return redirect(url_for("resumo", pagina="agregacao"))


@app.get("/planilha/excel")
def excel_planilha():
    p = planilha_da_sessao()
    if not p or not p["fim"] or p["falha"]:
        abort(404)
    aba = request.args.get("aba") if request.args.get("aba") in regras.ABAS else regras.ABAS[0]
    filtros = filtros_da_url()
    chave = (p["versao"], aba, tuple(sorted((c, tuple(v)) for c, v in filtros.items())))
    if chave not in p["excel"]:   # cada combinação de aba + filtros montada uma vez (de novo depois de editar)
        p["excel"] = {k: v for k, v in p["excel"].items() if k[0] == chave[0]}
        p["excel"][chave] = regras.excel_abas({**p["abas"], aba: regras.filtrar(p["abas"][aba], filtros)})
    return send_file(io.BytesIO(p["excel"][chave]), as_attachment=True,
                     download_name=f"V330_{pd.Timestamp.now():%Y-%m-%d_%H%M}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------------------------------------------------------- resumo do dia e agregação (a mesma tela)
def trata_resumo(r):
    def terminou(_aba):
        r["feitos"] += 1
    try:
        r["partes"], r["erro"] = regras.tratar_resumo(r["partes"]["Geral"], engine(), ao_terminar=terminou)
        r["tratada"] = True
    except Exception as e:  # noqa: BLE001
        r["falha"] = str(e)   # os agrupamentos da planilha continuam na tela
    r["fim"] = time.time()


@app.post("/<any(resumo, agregacao):pagina>")
def enviar_resumo(pagina):
    limpa_planilhas()
    origem = "a planilha"
    try:
        conteudo, origem = planilha_enviada()
    except ValueError as e:
        return redirect(url_for("resumo", pagina=pagina, msg=str(e)))
    marca = hashlib.sha1(conteudo).hexdigest()
    with _trava:   # a mesma planilha há menos de 10 min: aproveita (não consulta o banco de novo)
        igual = next((r for r in _resumos.values() if r["marca"] == marca and r["pagina"] == pagina and not r["falha"]
                      and time.time() - r["criado"] < CACHE_TTL), None)
    if igual:
        session[pagina] = igual["id"]
        return redirect(url_for("resumo", pagina=pagina))
    try:
        partes = regras.ler_resumo(conteudo)
        if pagina == "agregacao":
            regras.confere_tratada(partes["Geral"])
            partes = regras.encurta_atraso(partes)
    except Exception as e:  # noqa: BLE001
        return redirect(url_for("resumo", pagina=pagina, msg=f"Não consegui usar {origem}: {e}"))
    r = {"id": uuid.uuid4().hex, "pagina": pagina, "origem": origem, "marca": marca, "criado": time.time(), "partes": partes,
         "feitos": 0, "fim": None, "tratada": False, "erro": None, "falha": None, "excel": None}
    r["pronta"] = pagina == "agregacao" or regras.ja_tratada(partes["Geral"])   # já tratada: só agrupa, sem consultar o banco
    if r["pronta"]:
        r["tratada"], r["fim"] = True, time.time()
    with _trava:
        _resumos[r["id"]] = r
    session[pagina] = r["id"]
    if not r["pronta"]:
        threading.Thread(target=trata_resumo, args=(r,), daemon=True).start()
    return redirect(url_for("resumo", pagina=pagina))


@app.get("/resumo/andamento/<rid>")
def andamento_resumo(rid):
    r = _resumos.get(rid) or abort(404)
    return jsonify(feitos=r["feitos"], total=3, fim=bool(r["fim"]))


@app.get("/<any(resumo, agregacao):pagina>")
def resumo(pagina):
    limpa_planilhas()
    r = _resumos.get(session.get(pagina, ""))
    aba, medida = request.args.get("aba", "Geral"), request.args.get("medida", "pedidos")
    if aba not in ("Geral", *regras.ABAS) or medida not in regras.MEDIDAS:
        abort(404)
    ctx = dict(pagina=pagina, r=r, aba=aba, medida=medida, medidas=regras.MEDIDAS, mensagem=request.args.get("msg"),
               tem_padrao=os.path.exists(PLANILHA_PADRAO), tem_teste=os.path.exists(PLANILHA_TESTE))
    if r:
        tratada = r["tratada"]   # lida antes das partes: a thread troca as partes e só depois marca tratada
        d = r["partes"][aba]
        if tratada:
            resp = d["Responsavel"].value_counts()
            cartoes = [("Dhl", int(resp.get("Dhl", 0))), ("Adidas", int(resp.get("Adidas", 0))),
                       ("Sem justificativa", int(d["Justificativa"].isna().sum()))]
        else:
            cartoes = [(s, int(n)) for s, n in d["Status"].value_counts().head(3).items()]
        ctx.update(contagens={a: len(t) for a, t in r["partes"].items()}, pedidos=len(d),
                   tem_pecas="Peças" in d.columns, pecas=int(d["Peças"].sum()) if "Peças" in d.columns else 0,
                   cartoes=cartoes,
                   grupos=[(t, grupo_html(g)) for t, g in regras.resumo(d, medida, tratada).items()])
    return render_template("resumo.html", **ctx)


@app.get("/<any(resumo, agregacao):pagina>/excel")
def excel_resumo(pagina):
    r = _resumos.get(session.get(pagina, "")) or abort(404)
    if not r["fim"]:
        abort(404)
    if r["excel"] is None:
        r["excel"] = regras.excel_resumo(r["partes"], r["tratada"])
    return send_file(io.BytesIO(r["excel"]), as_attachment=True,
                     download_name=f"{'Resumo' if pagina == 'resumo' else 'Agregacao'}_{pd.Timestamp.now():%Y-%m-%d_%H%M}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    porta = int(os.environ.get("FLASK_PORT") or 5012)
    print(f"Rotina V330 (Flask) em http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{porta}")
    try:
        from waitress import serve
        serve(app, host=host, port=porta, threads=8)
    except ImportError:
        app.run(host=host, port=porta, threaded=True)
