param(
    [string]$OutputDir = (Join-Path $PSScriptRoot 'dist'),
    [string]$BuildDir = (Join-Path $PSScriptRoot 'build')
)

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

    $icon = Join-Path $PSScriptRoot 'src/assets/VideoSwitcher.ico'
    & $python -m PyInstaller --noconfirm --clean --windowed --onefile --name VideoSwitcher `
        --distpath $OutputDir --workpath $BuildDir --specpath $BuildDir `
        --icon $icon --add-data "${icon}:src/assets" --version-file (Join-Path $PSScriptRoot 'packaging/version.txt') `
        --collect-submodules winrt --collect-binaries cv2_enumerate_cameras (Join-Path $PSScriptRoot 'main.py')
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

    & $python (Join-Path $PSScriptRoot 'packaging/source_archive.py') (Join-Path $OutputDir 'VideoSwitcher-source.zip')
    if ($LASTEXITCODE -ne 0) { throw 'Could not package the application source.' }
}
finally {
    Pop-Location
}
