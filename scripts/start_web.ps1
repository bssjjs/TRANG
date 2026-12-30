param(
    [int]$Port = 8000,
    [string]$BindHost = "0.0.0.0"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "[start_web] uv not found. Install uv first: https://docs.astral.sh/uv/"
    exit 1
}

if (-not (Test-Path -LiteralPath ".venv\Scripts\python.exe")) {
    Write-Host "[start_web] Python environment not found, running: uv sync"
    & uv sync
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[start_web] uv sync failed."
        exit $LASTEXITCODE
    }
}

$distIndex = "apps\web\dist\index.html"
if (-not (Test-Path -LiteralPath $distIndex)) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        Write-Host "[start_web] Frontend build missing and npm was not found."
        Write-Host "[start_web] Install Node.js and run 'cd apps/web && npm install && npm run build' first."
        exit 1
    }
    Write-Host "[start_web] Frontend build missing, building apps/web ..."
    Push-Location -LiteralPath "apps\web"
    try {
        if (-not (Test-Path -LiteralPath "node_modules")) {
            & npm install
            if ($LASTEXITCODE -ne 0) {
                Write-Host "[start_web] npm install failed."
                exit $LASTEXITCODE
            }
        }
        & npm run build
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[start_web] npm run build failed."
            exit $LASTEXITCODE
        }
    }
    finally {
        Pop-Location
    }
}

Write-Host "[start_web] Local URL: http://127.0.0.1:$Port/"
if ($BindHost -eq "0.0.0.0") {
    try {
        $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
            Where-Object {
                $_.IPAddress -notlike "127.*" -and
                $_.IPAddress -notlike "169.254.*" -and
                $_.AddressState -eq "Preferred"
            } |
            Select-Object -ExpandProperty IPAddress -Unique
        foreach ($ip in $ips) {
            Write-Host "[start_web] LAN URL:   http://${ip}:$Port/"
        }
    }
    catch {
        Write-Host "[start_web] Could not enumerate LAN addresses; run ipconfig to find the IPv4 address."
    }
}
Write-Host "[start_web] Default admin username: admin. The initial password is printed only on first startup and must be changed at first login."
Write-Host "[start_web] Press Ctrl+C to stop the server."

& uv run --no-sync odp web serve --host $BindHost --port $Port
exit $LASTEXITCODE
