param(
    [string]$BindHost = "0.0.0.0",
    [int]$Port = 8765,
    [string]$Mode = "auto"
)

$ErrorActionPreference = "Stop"
$RepoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoDir

function Find-Python {
    $candidates = @()
    foreach ($cmdName in @("python", "python3", "py")) {
        $found = Get-Command $cmdName -All -ErrorAction SilentlyContinue
        foreach ($item in $found) {
            if ($item.Source -and $item.Source -notmatch '\\WindowsApps\\') {
                $candidates += $item.Source
            }
        }
    }

    $searchRoots = @(
        "$env:LOCALAPPDATA\Programs\Python\Python*\python.exe",
        "C:\Program Files\Python*\python.exe",
        "C:\Python*\python.exe"
    )
    foreach ($pattern in $searchRoots) {
        $paths = Get-Item -Path $pattern -ErrorAction SilentlyContinue |
            Sort-Object -Property FullName -Descending |
            Select-Object -ExpandProperty FullName
        if ($paths) {
            $candidates += $paths
        }
    }

    foreach ($exe in ($candidates | Select-Object -Unique)) {
        try {
            & $exe --version 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) {
                return $exe
            }
        } catch {
            continue
        }
    }
    return $null
}

$PythonExe = Find-Python
if (-not $PythonExe) {
    Write-Error "Python 3.11+ is required but was not found on this machine."
    exit 1
}

if (-not (Test-Path "$RepoDir\.venv\Scripts\python.exe")) {
    Write-Host "[PT Audio Assistant] Creating Python virtual environment in .venv ($PythonExe) ..." -ForegroundColor Cyan
    & $PythonExe -m venv .venv
}

$VenvPy = "$RepoDir\.venv\Scripts\python.exe"
Write-Host "[PT Audio Assistant] Installing/updating Python dependencies ..." -ForegroundColor Cyan
& $VenvPy -m pip install --quiet --upgrade pip
& $VenvPy -m pip install --quiet -e ".[dev]"

$DistIndex = "$RepoDir\frontend\dist\index.html"
if (-not (Test-Path $DistIndex)) {
    $NpmCmd = Get-Command npm -ErrorAction SilentlyContinue
    if (-not $NpmCmd -and (Test-Path "C:\Program Files\nodejs\npm.cmd")) {
        $env:PATH = "C:\Program Files\nodejs;$env:PATH"
        $NpmCmd = Get-Command npm -ErrorAction SilentlyContinue
    }
    if ($NpmCmd -and (Test-Path "$RepoDir\frontend\package.json")) {
        Write-Host "[PT Audio Assistant] Building frontend bundle ..." -ForegroundColor Cyan
        Push-Location "$RepoDir\frontend"
        npm install
        npm run build
        Pop-Location
    } else {
        Write-Host "[PT Audio Assistant] Note: frontend/dist not found and npm is unavailable; starting API only." -ForegroundColor Yellow
    }
}

$LanIp = (& $VenvPy -c "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('8.8.8.8',80)); print(s.getsockname()[0]); s.close()" 2>$null)
if (-not $LanIp) { $LanIp = "127.0.0.1" }

Write-Host ""
Write-Host "==========================================================" -ForegroundColor DarkYellow
Write-Host "  PT Audio Assistant — Music Mixing Edition" -ForegroundColor White
Write-Host "  Local URL : http://127.0.0.1:$Port" -ForegroundColor Green
Write-Host "  iPad/LAN  : http://$LanIp`:$Port" -ForegroundColor Green
Write-Host "  PTSL Mode : $Mode (Pro Tools 2026.11 @ 127.0.0.1:31416)" -ForegroundColor Gray
Write-Host "==========================================================" -ForegroundColor DarkYellow
Write-Host ""

Start-Job -ScriptBlock {
    param($p)
    Start-Sleep -Seconds 2
    Start-Process "http://127.0.0.1:$p"
} -ArgumentList $Port | Out-Null

& $VenvPy -m pt_audio_assistant serve --host $BindHost --port $Port --mode $Mode
