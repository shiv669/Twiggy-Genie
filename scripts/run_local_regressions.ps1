param([int]$ApiPort = 3001, [int]$DbPort = 55432)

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
$env:TWIGGY_ALLOW_FIXTURE_MUTATIONS = '1'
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
    $apiProcess = Start-Process -FilePath $python -WorkingDirectory $repo -ArgumentList @('-m','uvicorn','server:app','--app-dir','src','--host','127.0.0.1','--port',[string]$ApiPort,'--no-access-log') -PassThru -WindowStyle Hidden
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
    foreach ($arguments in $commands) {
        Write-Output ('RUN ' + ($arguments -join ' '))
        & $python @arguments
        if ($LASTEXITCODE -ne 0) { throw ('Regression command failed: ' + ($arguments -join ' ')) }
    }
} finally {
    if ($apiProcess) { Stop-Process -Id $apiProcess.Id -ErrorAction SilentlyContinue }
    docker rm -f $dbName *> $null
    Pop-Location
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
