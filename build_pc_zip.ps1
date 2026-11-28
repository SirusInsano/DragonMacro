$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$dist = Join-Path $root "dist"
$stage = Join-Path $env:TEMP "dragonmacro-pc-stage"
$zip = Join-Path $dist "DragonMacro-PC.zip"

if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Path $stage -Force | Out-Null
New-Item -ItemType Directory -Path $dist -Force | Out-Null

$files = @(
  "run_dragonmacro.py",
  "pyproject.toml",
  "README.md",
  "Abrir DragonMacro.cmd"
)
foreach ($f in $files) {
  Copy-Item -LiteralPath (Join-Path $root $f) -Destination (Join-Path $stage $f) -Force
}
Copy-Item -LiteralPath (Join-Path $root "dragonmacro") -Destination (Join-Path $stage "dragonmacro") -Recurse -Force
Get-ChildItem -LiteralPath (Join-Path $stage "dragonmacro") -Recurse -Directory -Filter "__pycache__" |
  Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath (Join-Path $stage "dragonmacro") -Recurse -File -Filter "*.pyc" |
  Remove-Item -Force

$bootstrap = @'
@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %ERRORLEVEL% NEQ 0 (
  where python >nul 2>nul
  if %ERRORLEVEL% NEQ 0 (
    echo [DragonMacro] Python 3.12+ nao encontrado no PATH.
    pause
    exit /b 1
  )
  set "PY=python"
) else (
  set "PY=py -3.12"
)

if not exist ".venv\Scripts\python.exe" (
  echo [DragonMacro] Criando ambiente virtual...
  %PY% -m venv .venv
  if %ERRORLEVEL% NEQ 0 (
    echo [DragonMacro] Falha ao criar .venv — instale Python 3.12 com suporte a venv.
    pause
    exit /b 1
  )
)

echo [DragonMacro] Instalando dependencias...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -e ".[ocr]"
if %ERRORLEVEL% NEQ 0 (
  echo [DragonMacro] Falha na instalacao das dependencias.
  pause
  exit /b 1
)

echo [DragonMacro] Abrindo interface...
start "" ".venv\Scripts\pythonw.exe" "%~dp0run_dragonmacro.py"
endlocal
'@
[System.IO.File]::WriteAllText((Join-Path $stage "Instalar e Abrir.cmd"), $bootstrap, [System.Text.Encoding]::ASCII)

if (Test-Path $zip) { Remove-Item -Force $zip }
Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zip -CompressionLevel Optimal
Remove-Item -Recurse -Force $stage

$info = Get-Item -LiteralPath $zip
Write-Output "PC_ZIP $($info.FullName) $($info.Length)"
