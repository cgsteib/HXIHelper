# Build the installer on your own Windows PC (GitHub Actions does the same on release).
# Needs: Python 3.10+ and Inno Setup 6 (https://jrsoftware.org/isdl.php).
# Run from the repository root:  powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
$ErrorActionPreference = "Stop"
if (-not (Test-Path .venv)) { py -3 -m venv .venv }
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\pyinstaller --noconfirm packaging\hxihelper.spec
$version = .\.venv\Scripts\python -c "import hxihelper; print(hxihelper.__version__)"
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { $iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" }
& $iscc "/DAppVersion=$version" packaging\installer.iss
Write-Host "Installer: dist\HXIHelper-Setup-$version.exe"
