@echo off
rem Inicia os dois apps (Flask e Streamlit), cada um na sua janela, e abre os dois no navegador.
rem Para parar um app, feche a janela dele.
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"

if not exist "%PY%" (
    echo Nao achei o .venv nesta pasta. Crie com:
    echo   py -3.14 -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)
if not exist ".env" (
    echo Nao achei o .env. Copie o .env.example para .env e preencha o usuario e a senha do banco.
    pause
    exit /b 1
)

set "FLASK_PORT=5000"
call :iniciar 5000 "Rotina V330 - Flask" "app_flask.py"
call :iniciar 8501 "Rotina V330 - Streamlit" "-m streamlit run rotina_01.py --server.port 8501 --server.headless true"
call :abrir 5000
call :abrir 8501
exit /b 0

:iniciar
rem porta ja em uso = app ja aberto: nao inicia outro
netstat -ano | findstr /r /c:":%1 .*LISTENING" >nul
if not errorlevel 1 (
    echo A porta %1 ja esta em uso: %~2 nao foi iniciado de novo.
    exit /b 0
)
echo Iniciando %~2 ...
start "%~2" /min cmd /k ""%PY%" %~3"
exit /b 0

:abrir
rem espera o app responder (ate 60 s) e abre no navegador
powershell -NoProfile -Command "for($i=0;$i -lt 60;$i++){try{(New-Object Net.Sockets.TcpClient('127.0.0.1',%1)).Close();exit 0}catch{Start-Sleep 1}};exit 1"
if errorlevel 1 (
    echo O app da porta %1 nao respondeu. Veja o erro na janela dele.
    pause
    exit /b 1
)
start "" http://localhost:%1
exit /b 0
