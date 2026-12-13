@echo off
setlocal

REM Native Windows launcher for Binance Dual-Market Quantitative Workbench
REM Runs all 75 Quantclass factors directly in native Python (zero browser Pyodide CDN dependency).

set ROOT_DIR=%~dp0
if "%PORT%"=="" set PORT=8000
if "%HOST%"=="" set HOST=127.0.0.1

echo ==^> [1/3] Checking Python environment...
python --version

if not exist "%ROOT_DIR%frontend\dist" (
  echo ==^> [2/3] Building frontend bundle...
  where pnpm >nul 2>nul
  if %ERRORLEVEL%==0 (
    pnpm --dir "%ROOT_DIR%frontend" install
    pnpm --dir "%ROOT_DIR%frontend" build
  ) else (
    npm --prefix "%ROOT_DIR%frontend" install
    npm --prefix "%ROOT_DIR%frontend" run build
  )
) else (
  echo ==^> [2/3] Frontend dist already built.
)

echo ==^> [3/3] Starting native FastAPI backend on http://%HOST%:%PORT% ...
echo     Open http://%HOST%:%PORT%/backtest?market=crypto in your browser.
cd /d "%ROOT_DIR%backend"
python -m uvicorn app.main:app --host %HOST% --port %PORT%
