@echo off
cd /d "%~dp0"
title Discord Bot Launcher

where py >nul 2>&1
if %errorlevel%==0 (
    py -3 main.py
) else (
    where python >nul 2>&1
    if %errorlevel%==0 (
        python main.py
    ) else (
        echo Python est introuvable dans le PATH.
        echo Installe Python ou ajoute-le au PATH, puis relance ce fichier.
        pause
        exit /b 1
    )
)

echo.
echo Le bot s'est arrete. Code de sortie : %errorlevel%
pause
