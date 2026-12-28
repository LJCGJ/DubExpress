@echo off
setlocal
cd /d "%~dp0"
set "HF_HOME=%CD%\modelos"
set "PIP_CACHE_DIR=%CD%\pacotes"
set "TEMP=%CD%\temporarios"
set "TMP=%TEMP%"
if not exist "%TEMP%" mkdir "%TEMP%"
if not exist ".venv\Scripts\python.exe" (
    py -3.11 -m venv .venv
    if errorlevel 1 goto pythonerro
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -c "import numpy" 2>nul
if errorlevel 1 (
    "%PY%" -m pip install "numpy==1.26.4"
    if errorlevel 1 goto erro
)
if exist "ffmpeg.exe" set "DUB_FFMPEG=%CD%\ffmpeg.exe"
if defined DUB_FFMPEG goto opcoes
where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo Para audio e video, coloque ffmpeg.exe junto de Abrir.cmd ou no PATH.
)
:opcoes
echo.
echo DubExpress - Escolha uma opcao
echo 1. Abrir o estudio
echo 2. Instalar voz neural e baixar o modelo - varios GB, uma vez
echo 3. Rodar os testes de audio
echo 4. Sair
choice /c 1234 /n
if errorlevel 4 exit /b
if errorlevel 3 goto testes
if errorlevel 2 goto instalar
"%PY%" estudio.py
if errorlevel 1 goto erro
exit /b
:instalar
"%PY%" -m pip install -r requirements-neural.txt
if errorlevel 1 goto erro
"%PY%" dub.py --baixar-modelo
if errorlevel 1 goto erro
goto opcoes
:testes
"%PY%" -m unittest -v
pause
goto opcoes
:pythonerro
echo Instale o Python 3.11 x64 com o Python Launcher e o Tkinter.
:erro
echo Verifique as mensagens acima.
pause
exit /b 1
