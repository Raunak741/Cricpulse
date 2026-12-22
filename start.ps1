# Sets up whatever is missing and starts CricPulse on http://localhost:8000
param([int]$Port = 8000, [switch]$Rebuild)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$py = "$root\backend\.venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "Creating the Python environment (first run only)"
    python -m venv "$root\backend\.venv"
    & $py -m pip install -q --disable-pip-version-check -r "$root\backend\requirements-dev.txt"
}
if (-not (Test-Path "$root\.env")) {
    # A private admin password for this machine. .env is never committed.
    $secret = & $py -c "import secrets; print(secrets.token_hex(32))"
    $password = & $py -c "import secrets; print(secrets.token_urlsafe(12))"
    [IO.File]::WriteAllText("$root\.env", ((Get-Content "$root\.env.example" -Raw) -replace '(?m)^JWT_SECRET=\r?$', "JWT_SECRET=$secret" -replace '(?m)^ADMIN_EMAIL=\r?$', "ADMIN_EMAIL=admin@cricpulse.local" -replace '(?m)^ADMIN_PASSWORD=\r?$', "ADMIN_PASSWORD=$password"))
    Write-Host "Wrote .env with an admin account. Add GEMINI_API_KEY there to turn the AI on."
}
if ($Rebuild -or -not (Test-Path "$root\frontend\out\index.html")) {
    # Use the installed Node if there is one, else the copy that comes with the Python packages.
    $node = if (Get-Command node -ErrorAction SilentlyContinue) { (Get-Command node).Source } else { "$root\backend\.venv\Lib\site-packages\nodejs_wheel\node.exe" }
    $env:Path = "$(Split-Path $node);$env:Path"
    $npm = Get-ChildItem (Split-Path $node) -Recurse -Filter npm-cli.js -ErrorAction SilentlyContinue | Select-Object -First 1
    Push-Location "$root\frontend"
    try {
        if (-not (Test-Path node_modules)) { & $node $npm.FullName ci --no-audit --no-fund }
        & $node node_modules\next\dist\bin\next build
        if ($LASTEXITCODE) { throw "The web app did not build" }
    } finally { Pop-Location }
}
Write-Host "CricPulse is on http://localhost:$Port  (Ctrl+C to stop)"
Push-Location "$root\backend"
try { & $py -m uvicorn app.main:app --port $Port --ws-per-message-deflate false } finally { Pop-Location }
