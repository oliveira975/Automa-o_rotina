"""A entrada do Rotina_V330.exe (gerado pelo gerar_exe.bat). Faz o que o iniciar.bat faz: confere o .env, abre o app e o
navegador. Se algo falha, a janela fica aberta com o erro. Fora do .exe, use o iniciar.bat ou o app_flask.py."""
import os
import socket
import sys
import threading
import time
import traceback
import webbrowser


def responde(porta):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def abre_navegador(porta):
    for _ in range(60):
        if responde(porta):
            webbrowser.open(f"http://localhost:{porta}")
            return
        time.sleep(1)


def main():
    print("Abrindo a Rotina V330... (pode levar alguns segundos)", flush=True)
    import banco   # aqui dentro: um erro ao carregar também aparece na janela
    if not os.path.exists(os.path.join(banco.PASTA_PROJETO, ".env")):
        raise SystemExit(f"Não achei o .env. Ponha o .env e o azure-mysql-ca.pem nesta pasta:\n  {banco.PASTA_PROJETO}")
    import app_flask
    porta = app_flask.porta()
    if responde(porta):
        print(f"A porta {porta} já está em uso: abrindo o que já está aberto.")
        webbrowser.open(f"http://localhost:{porta}")
        time.sleep(3)
        return
    threading.Thread(target=abre_navegador, args=(porta,), daemon=True).start()
    print("Para parar o app, feche esta janela.")
    app_flask.servir()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except BaseException as e:  # noqa: BLE001
        print(f"\n{e}" if isinstance(e, SystemExit) else "\n" + traceback.format_exc())
        try:
            input("\nAperte Enter para fechar.")
        except EOFError:
            pass
        sys.exit(1)
