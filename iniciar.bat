@echo off
rem Inicia os dois apps (Flask e Streamlit), cada um na sua janela, e abre os dois no navegador.
rem Para parar um app, feche a janela dele.
rem Usa o .venv da pasta, se existir. Sem ele, usa o Python do Windows e instala nele os pacotes que faltarem.
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"

if not exist "%PY%" (
    set "PY="
    call :achar py -3.14
    call :achar py -3
    call :achar python
)
if not defined PY (
    echo Nao achei o Python. Instale o Python 3.14 em https://www.python.org/downloads/ e abra este arquivo de novo.
    pause
    exit /b 1
)
"%PY%" -c "import pandas, sqlalchemy, openpyxl, mysql.connector, streamlit, dotenv, flask, waitress" >nul 2>nul
if errorlevel 1 (
    echo Instalando os pacotes que faltam. So na primeira vez; pode levar alguns minutos...
    "%PY%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Nao consegui instalar os pacotes. Veja o erro acima.
        pause
        exit /b 1
    )
)
if not exist ".env" (
    echo Nao achei o .env. Copie o .env.example para .env e preencha o usuario e a senha do banco.
    pause
    exit /b 1
)

set "FLASK_PORT=5012"
call :iniciar 5012 "Rotina V330 - Flask" "app_flask.py"
call :iniciar 8501 "Rotina V330 - Streamlit" "-m streamlit run rotina_01.py --server.port 8501 --server.headless true"
call :abrir 5012
call :abrir 8501
exit /b 0

:achar
rem o caminho do Python que o comando recebido abre; fica o primeiro que funcionar
if defined PY exit /b 0
for /f "delims=" %%P in ('%* -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%P"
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
