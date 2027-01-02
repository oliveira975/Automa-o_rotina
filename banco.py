"""Conexão com o banco (só leitura), usada pelo app (app_flask.py).

Lê DB_USER, DB_PASS, DB_HOST, DB_PORT e DB_SSL_CA do .env da pasta do projeto (variável já definida no ambiente
vale mais que o .env).
"""
import os
import sys

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import URL

# PASTA_APP: o que vem com o app (templates, sql, exemplos). PASTA_PROJETO: o que é do usuário (.env, certificado, salvas/,
# planilha). São a mesma pasta, menos no .exe: lá o app fica numa pasta temporária e o resto, ao lado do .exe.
PASTA_APP = os.path.dirname(os.path.abspath(__file__))
PASTA_PROJETO = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else PASTA_APP
load_dotenv(os.path.join(PASTA_PROJETO, ".env"))


def caminho_ssl(valor):
    """O certificado SSL do DB_SSL_CA, do jeito que vier no .env: sem a variável, o azure-mysql-ca.pem da pasta do
    projeto; vazia, sem SSL (None). Tira aspas e espaços sobrando, aceita \\ ou /, %VARIAVEL% e ~, e caminho relativo
    vale a partir da pasta do projeto (não da pasta de onde o app foi aberto)."""
    if valor is None:
        valor = "azure-mysql-ca.pem"
    # entre aspas duplas o dotenv lê o \a, \n, \t... de "C:\AppData\novo\tmp" como caracteres de controle:
    # um caminho nunca tem esses caracteres, então volta para a barra e a letra
    v = valor.translate({7: "\\a", 8: "\\b", 9: "\\t", 10: "\\n", 11: "\\v", 12: "\\f", 13: "\\r"}).strip()
    while len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].strip()
    v = v.strip("\"'").strip()
    if not v:
        return None
    v = os.path.expanduser(os.path.expandvars(v))
    if not os.path.isabs(v):
        v = os.path.join(PASTA_PROJETO, v)
    v = os.path.normpath(v)
    if not os.path.isfile(v):
        raise FileNotFoundError(
            f"Certificado SSL não encontrado: {v}. Confira o DB_SSL_CA do .env: sem aspas, por exemplo "
            "DB_SSL_CA=azure-mysql-ca.pem (arquivo na pasta do projeto) ou DB_SSL_CA=C:/pasta/azure-mysql-ca.pem")
    return v


def criar_engine():
    """O engine do SQLAlchemy. DB_SSL_CA: sem a variável usa o certificado da Azure; vazia conecta sem SSL (banco
    local de teste). Crie um só por app e reaproveite (ele guarda as conexões)."""
    ssl_ca = caminho_ssl(os.environ.get("DB_SSL_CA"))
    args = {"use_pure": True, "auth_plugin": "mysql_native_password"}
    if ssl_ca:
        args["ssl_ca"] = ssl_ca
    return create_engine(
        URL.create("mysql+mysqlconnector", username=os.environ["DB_USER"], password=os.environ["DB_PASS"],
                   host=os.environ["DB_HOST"], port=int(os.environ.get("DB_PORT") or 3306)),
        connect_args=args,
        pool_pre_ping=True,
    )
