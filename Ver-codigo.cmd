@echo off
setlocal
cd /d "%~dp0"
set "EDITOR_VSC="
for %%V in ("%LocalAppData%\Programs\Microsoft VS Code\Code.exe" "%ProgramFiles%\Microsoft VS Code\Code.exe" "%ProgramFiles(x86)%\Microsoft VS Code\Code.exe") do if exist "%%~V" set "EDITOR_VSC=%%~V"
if defined EDITOR_VSC goto abrir
where code.cmd >nul 2>nul
if errorlevel 1 goto manual
call code.cmd --new-window "DubExpress.code-workspace" "dub.py" "motor.py" "neural.py" "estudio.py" "painel.py" "test_dub.py" "Abrir.cmd" "requirements-neural.txt" "README.md" "exemplos\piloto.json" "exemplos\revisao\painel.html" "exemplos\revisao\relatorio.json" "exemplos\revisao\roteiro.json"
exit /b
:abrir
start "" "%EDITOR_VSC%" --new-window "DubExpress.code-workspace" "dub.py" "motor.py" "neural.py" "estudio.py" "painel.py" "test_dub.py" "Abrir.cmd" "requirements-neural.txt" "README.md" "exemplos\piloto.json" "exemplos\revisao\painel.html" "exemplos\revisao\relatorio.json" "exemplos\revisao\roteiro.json"
exit /b
:manual
echo Abra DubExpress.code-workspace no Visual Studio Code.
pause
