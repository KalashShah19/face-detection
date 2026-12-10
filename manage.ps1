# Dev convenience script (venv + uvicorn)
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("setup", "start", "stop", "status", "restart")]
    [string]$Action
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$VenvPython = Join-Path $Root "venv\Scripts\python.exe"
$LogsDir = Join-Path $Root "logs"
$PidFile = Join-Path $LogsDir "server.pid"
$LogFile = Join-Path $LogsDir "server.log"
$ErrLogFile = Join-Path $LogsDir "server.err.log"

$PackagedExe = Join-Path $Root "FaceSearch.exe"
$IsPackaged = Test-Path $PackagedExe

function Get-PythonExe {
    if (Test-Path $VenvPython) { return $VenvPython }
    $candidates = @(
        (Join-Path $env:USERPROFILE "Python310\python.exe"),
        (Join-Path $env:USERPROFILE "AppData\Local\Programs\Python\Python310\python.exe"),
        (Join-Path $env:USERPROFILE "AppData\Local\Programs\Python\Python311\python.exe"),
        (Join-Path $env:USERPROFILE "AppData\Local\Programs\Python\Python312\python.exe"),
        "C:\Python310\python.exe",
        "C:\Python311\python.exe",
        "C:\Python312\python.exe"
    )
    foreach ($cand in $candidates) {
        if (Test-Path $cand) { return $cand }
    }
    $cmd = Get-Command "python" -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike "*WindowsApps*") {
        return $cmd.Source
    }
    return $null
}

$PyExe = Get-PythonExe
$HasSource = Test-Path (Join-Path $Root "main.py")
$UsePython = [bool]($PyExe -and $HasSource)

function Ensure-Venv {
    if (Test-Path $VenvPython) {
        return
    }
    Write-Host "Creating venv..."
    $pyLauncher = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        try {
            & py -3.11 -m venv (Join-Path $Root "venv") 2>$null
        } catch {
        }
        if (-not (Test-Path $VenvPython)) {
            & py -3.10 -m venv (Join-Path $Root "venv")
        }
    }
    if (-not (Test-Path $VenvPython)) {
        & python -m venv (Join-Path $Root "venv")
    }
    if (-not (Test-Path $VenvPython)) {
        throw "Could not create a venv -- no suitable Python found (need 3.10+)."
    }
}

function Get-ConfigLine {
    if ($UsePython) {
        return (& $PyExe (Join-Path $Root "main.py") --print-config).Trim()
    }
    if ($IsPackaged) {
        return (& $PackagedExe --print-config).Trim()
    }
    if (Test-Path $VenvPython) {
        return (& $VenvPython (Join-Path $Root "main.py") --print-config).Trim()
    }
    return "127.0.0.1:8420"
}

function Get-ServerUrl {
    $cfg = Get-ConfigLine
    if ($cfg -match ':(\d+)') {
        return "http://127.0.0.1:$($matches[1])"
    }
    return "http://127.0.0.1:8420"
}

function Start-Server {
    if (Test-Path $PidFile) {
        $rawPid = (Get-Content $PidFile -ErrorAction SilentlyContinue | Out-String).Trim()
        if ($rawPid -match '^\d+$') {
            $existingId = [int]$rawPid
            $existing = Get-Process -Id $existingId -ErrorAction SilentlyContinue
            if ($existing) {
                $url = Get-ServerUrl
                Write-Host "Already running (PID $existingId)."
                Write-Host "  * URL: $url" -ForegroundColor Green
                return
            }
        }
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }
    New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null
    if ($UsePython) {
        $proc = Start-Process -FilePath $PyExe -ArgumentList "main.py" -WorkingDirectory $Root `
            -RedirectStandardOutput $LogFile -RedirectStandardError $ErrLogFile -PassThru -WindowStyle Hidden
    } elseif ($IsPackaged) {
        $proc = Start-Process -FilePath $PackagedExe -WorkingDirectory $Root `
            -RedirectStandardOutput $LogFile -RedirectStandardError $ErrLogFile -PassThru -WindowStyle Hidden
    } else {
        $proc = Start-Process -FilePath $VenvPython -ArgumentList "main.py" -WorkingDirectory $Root `
            -RedirectStandardOutput $LogFile -RedirectStandardError $ErrLogFile -PassThru -WindowStyle Hidden
    }
    $proc.Id | Out-File -FilePath $PidFile -Encoding ascii

    $url = Get-ServerUrl
    Write-Host "Started (PID $($proc.Id)). Waiting for $url/health ..."
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        try {
            $resp = Invoke-WebRequest -Uri "$url/health" -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -eq 200) {
                $ready = $true
                break
            }
        } catch {
        }
    }
    if ($ready) {
        Write-Host ""
        Write-Host "============================================================" -ForegroundColor Green
        Write-Host "  SHAH ABHAY PHOTOGRAPHY - SERVER IS READY & RUNNING!" -ForegroundColor Green
        Write-Host "  ----------------------------------------------------------"
        Write-Host "  * URL: $url" -ForegroundColor Green
        Write-Host "============================================================" -ForegroundColor Green
        Write-Host ""
    } else {
        Write-Host "Server did not respond within 30s -- check $LogFile and $ErrLogFile"
    }
}

function Stop-Server {
    if (-not (Test-Path $PidFile)) {
        Write-Host "Not running (no pid file)."
        return
    }
    $rawPid = (Get-Content $PidFile -ErrorAction SilentlyContinue | Out-String).Trim()
    if ($rawPid -match '^\d+$') {
        $procId = [int]$rawPid
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        Write-Host "Stopped (PID $procId)."
    } else {
        Write-Host "Cleared invalid pid file."
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

function Get-Status {
    if (-not (Test-Path $PidFile)) {
        Write-Host "Not running."
        return
    }
    $rawPid = (Get-Content $PidFile -ErrorAction SilentlyContinue | Out-String).Trim()
    if ($rawPid -match '^\d+$') {
        $procId = [int]$rawPid
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($proc) {
            $url = Get-ServerUrl
            Write-Host "Running (PID $procId)."
            Write-Host "  * URL: $url" -ForegroundColor Green
        } else {
            Write-Host "Stale pid file (process $procId not found)."
        }
    } else {
        Write-Host "Invalid pid file content: '$rawPid'."
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }
}

switch ($Action) {
    "setup" {
        if ($IsPackaged) {
            Write-Host "Packaged exe detected -- skipping Python/venv setup."
        } else {
            Ensure-Venv
            & $VenvPython -m pip install --upgrade pip
            & $VenvPython -m pip install -r (Join-Path $Root "requirements.txt")
        }
        Get-ConfigLine | Out-Null
        Write-Host "Project folder structure ready (data/, logs/, vector_store/, model_cache/, ...)."
    }
    "start" { Start-Server }
    "stop" { Stop-Server }
    "status" { Get-Status }
    "restart" { Stop-Server; Start-Sleep -Seconds 1; Start-Server }
}
