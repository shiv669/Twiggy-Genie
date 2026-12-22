param([int]$ApiPort = 3001, [int]$DbPort = 55432, [switch]$GenieAcceptance, [switch]$GenieOnly, [switch]$GenieRestart, [switch]$GenieFault)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.ven\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Python interpreter missing: $python" }
$dbName = 'twiggy-agent-test-' + $PID
$randomBytes = New-Object byte[] 24
$generator = [Security.Cryptography.RandomNumberGenerator]::Create()
$generator.GetBytes($randomBytes)
$generator.Dispose()
$password = ([BitConverter]::ToString($randomBytes)).Replace('-', '')
$apiProcess = $null
$env:PGHOST = '127.0.0.1'
$env:PGPORT = [string]$DbPort
$env:PGUSER = 'twiggy'
$env:PGPASSWORD = $password
$env:PGDATABASE = 'twiggy'
$env:TWIGGY_TEST_URL = "http://127.0.0.1:$ApiPort"
$env:GENIE_MCP_URL = "http://127.0.0.1:$ApiPort/mcp"
$env:TWIGGY_ALLOW_FIXTURE_MUTATIONS = '1'
if ($GenieAcceptance) { $env:GENIE_LOCAL_DEBUG = '1' }
if ($GenieFault) { $env:GENIE_MODEL = 'nvidia/twiggy-unavailable-model-probe' }
Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
Remove-Item Env:TWIGGY_ENV -ErrorAction SilentlyContinue
Push-Location $repo
try {
    $existing = docker ps --filter "publish=$DbPort" --format '{{.Names}}'
    if ($existing) { throw "Port $DbPort is already used by a container: $existing" }
    docker run --name $dbName -e POSTGRES_USER=twiggy -e "POSTGRES_PASSWORD=$password" -e POSTGRES_DB=twiggy -p "127.0.0.1:${DbPort}:5432" -d postgres:16-alpine | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not create isolated PostgreSQL container' }
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        docker exec $dbName pg_isready -U twiggy -d twiggy *> $null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw 'PostgreSQL did not become ready within 30 seconds' }
    & $python scripts/migrate.py
    if ($LASTEXITCODE -ne 0) { throw 'Migrations failed' }
    & $python scripts/seed.py
    if ($LASTEXITCODE -ne 0) { throw 'Catalogue seed failed' }
    New-Item -ItemType Directory -Path (Join-Path $repo 'results') -Force | Out-Null
    $apiProcess = Start-Process -FilePath $python -WorkingDirectory $repo -ArgumentList @('-m','uvicorn','server:app','--app-dir','src','--host','127.0.0.1','--port',[string]$ApiPort,'--no-access-log') -PassThru -WindowStyle Hidden -RedirectStandardError (Join-Path $repo 'results/genie-server-error.log') -RedirectStandardOutput (Join-Path $repo 'results/genie-server-output.log')
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $reply = Invoke-WebRequest -Uri "http://127.0.0.1:$ApiPort/ready" -TimeoutSec 2 -UseBasicParsing
            if ($reply.StatusCode -eq 200) { $ready = $true; break }
        } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $ready) { throw 'API did not become ready within 30 seconds' }
    $commands = @(
        @('-m','pytest','-q'),
        @('scripts/oracle.py'),
        @('scripts/mcp_acceptance.py',"http://127.0.0.1:$ApiPort"),
        @('scripts/mcp_security.py',"http://127.0.0.1:$ApiPort")
    )
    if ($GenieOnly -and -not ($GenieAcceptance -or $GenieFault)) { throw '-GenieOnly requires -GenieAcceptance or -GenieFault' }
    if ($GenieOnly) { $commands = @() }
    foreach ($arguments in $commands) {
        Write-Output ('RUN ' + ($arguments -join ' '))
        & $python @arguments
        if ($LASTEXITCODE -ne 0) { throw ('Regression command failed: ' + ($arguments -join ' ')) }
    }
    if ($GenieAcceptance) {
        Write-Output 'RUN scripts/genie_acceptance.py'
        & $python scripts/genie_acceptance.py "http://127.0.0.1:$ApiPort"
        if ($LASTEXITCODE -ne 0) { throw 'Genie acceptance failed' }
        Write-Output 'RUN scripts/genie_injection_acceptance.py'
        & $python scripts/genie_injection_acceptance.py
        if ($LASTEXITCODE -ne 0) { throw 'Genie injection acceptance failed' }
    }
    if ($GenieRestart) {
        & $python scripts/genie_restart_acceptance.py before
        if ($LASTEXITCODE -ne 0) { throw 'Genie restart setup failed' }
        Stop-Process -Id $apiProcess.Id -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 1
        $apiProcess = Start-Process -FilePath $python -WorkingDirectory $repo -ArgumentList @('-m','uvicorn','server:app','--app-dir','src','--host','127.0.0.1','--port',[string]$ApiPort,'--no-access-log') -PassThru -WindowStyle Hidden -RedirectStandardError (Join-Path $repo 'results/genie-server-restart-error.log') -RedirectStandardOutput (Join-Path $repo 'results/genie-server-restart-output.log')
        $restartReady = $false
        for ($attempt = 0; $attempt -lt 30; $attempt++) {
            try {
                $reply = Invoke-WebRequest -Uri "http://127.0.0.1:$ApiPort/ready" -TimeoutSec 2 -UseBasicParsing
                if ($reply.StatusCode -eq 200) { $restartReady = $true; break }
            } catch { Start-Sleep -Seconds 1 }
        }
        if (-not $restartReady) { throw 'Restarted API did not become ready' }
        & $python scripts/genie_restart_acceptance.py after
        if ($LASTEXITCODE -ne 0) { throw 'Genie restart verification failed' }
    }
    if ($GenieFault) {
        Write-Output 'RUN scripts/genie_provider_fault.py'
        & $python scripts/genie_provider_fault.py
        if ($LASTEXITCODE -ne 0) { throw 'Genie provider fault acceptance failed' }
    }
} finally {
    if ($apiProcess) { Stop-Process -Id $apiProcess.Id -ErrorAction SilentlyContinue }
    docker rm -f $dbName *> $null
    Remove-Item -LiteralPath (Join-Path $repo 'results/genie-restart-state.json') -ErrorAction SilentlyContinue
    Pop-Location
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:GENIE_MODEL -ErrorAction SilentlyContinue
}
