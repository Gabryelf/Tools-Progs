$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
        py -3.12 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python 3.12 environment.' }
    }

    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    & $python -m pip --disable-pip-version-check install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Could not install build dependencies.' }

    & $python -m PyInstaller --noconfirm --clean --windowed --onefile --name VideoSwitcher `
        --collect-all pyvirtualcam --collect-binaries cv2_enumerate_cameras main.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
}
finally {
    Pop-Location
}
