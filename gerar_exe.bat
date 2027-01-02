@echo off
rem Gera o dist\Rotina_V330.exe com o PyInstaller. Para abrir o app sem gerar o .exe, use o iniciar.bat.
rem O .env (senha) e o certificado NAO entram no .exe: ficam ao lado dele.
setlocal
cd /d "%~dp0"
set "PYI=6.22.3"
set "EXE=dist\Rotina_V330.exe"
set "PY=%~dp0.venv\Scripts\python.exe"

if not exist "%PY%" (
    set "PY="
    call :achar py -3.14
    call :achar py -3
    call :achar python
)
if not defined PY (
    echo Nao achei o Python. Instale o Python 3.14 em https://www.python.org/downloads/ e abra este arquivo de novo.
    goto :erro
)

echo [1/3] Conferindo os pacotes...
"%PY%" -m pip install -q --disable-pip-version-check -r requirements.txt pyinstaller==%PYI%
if errorlevel 1 (
    echo Nao consegui instalar os pacotes. Veja o erro acima.
    goto :erro
)

if exist "%EXE%" del "%EXE%" >nul 2>nul
if exist "%EXE%" (
    echo O %EXE% esta aberto. Feche a janela dele e rode este arquivo de novo.
    goto :erro
)

echo [2/3] Gerando o .exe. Leva alguns minutos...
"%PY%" -m PyInstaller exe.py --name Rotina_V330 --onefile --console --noconfirm --clean --log-level WARN ^
  --distpath dist --workpath build --specpath build ^
  --add-data "%~dp0templates;templates" --add-data "%~dp0static;static" --add-data "%~dp0sql;sql" ^
  --add-data "%~dp0exemplos;exemplos" ^
  --collect-submodules mysql.connector ^
  --exclude-module streamlit --exclude-module pyarrow --exclude-module matplotlib --exclude-module tkinter ^
  --exclude-module PIL --exclude-module IPython --exclude-module pytest
if errorlevel 1 goto :falhou
if not exist "%EXE%" goto :falhou

echo [3/3] Pronto: %~dp0%EXE%
echo.
echo Para usar, deixe na MESMA pasta do .exe:
echo   - o .env, com o usuario e a senha do banco
echo   - o azure-mysql-ca.pem
echo Quem receber o .env recebe a senha do banco junto.
pause
exit /b 0

:falhou
echo O PyInstaller nao gerou o .exe. Veja o erro acima.
:erro
pause
exit /b 1

:achar
rem o caminho do Python que o comando recebido abre; fica o primeiro que funcionar
if defined PY exit /b 0
for /f "delims=" %%P in ('%* -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%P"
exit /b 0
