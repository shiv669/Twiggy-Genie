param([int]$ApiPort = 3001, [int]$DbPort = 55432, [switch]$GenieAcceptance, [switch]$GenieOnly, [switch]$GenieRestart, [switch]$GenieFault, [switch]$GenieReceiptFault, [switch]$WebAcceptance, [switch]$WebFaultAcceptance, [switch]$OfficialEval, [switch]$AdversarialEval, [switch]$GenieHoldout, [switch]$FeatureAcceptance, [switch]$GroupAcceptance, [switch]$McpAppsAcceptance, [switch]$Phase8BGeneralization, [switch]$CloudflareReleaseEval, [switch]$CloudflareReleaseFailuresOnly, [switch]$CloudflareReleaseQuantityOnly, [switch]$CloudflareReleaseQualityOnly, [switch]$CloudflareReleaseSimpleOnly, [ValidateSet('development', 'unseen_holdout')][string[]]$Phase8BPartitions = @('development', 'unseen_holdout'), [string[]]$GenieHoldoutScenario, [string]$GenieHoldoutOutput = 'results/phase7-genie-holdout.json', [string]$CasesFile, [string]$Partition = 'all', [int[]]$OfficialCases)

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
$webProcess = $null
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
if ($WebFaultAcceptance) { $env:GENIE_MODEL = 'nvidia/twiggy-unavailable-model-probe'; $env:GENIE_BROWSER_PROVIDER_FAULT = '1' }
if ($GenieReceiptFault) { $env:GENIE_TEST_MODE = '1'; $env:GENIE_TEST_CRASH_AFTER_MCP_PLACEMENT = '1' }
if ($McpAppsAcceptance) { $env:GENIE_ALLOWED_ORIGINS = 'http://127.0.0.1:8080,http://localhost:8080' }
if ($CloudflareReleaseEval) { $env:GENIE_PROVIDER = 'cloudflare'; $env:GENIE_MODEL = '@cf/openai/gpt-oss-120b'; $env:GENIE_FALLBACKS = '' }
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
    if ($GenieOnly -and -not ($GenieAcceptance -or $GenieFault -or $GenieReceiptFault -or $WebAcceptance -or $WebFaultAcceptance -or $OfficialEval -or $AdversarialEval -or $GenieHoldout -or $FeatureAcceptance -or $GroupAcceptance -or $McpAppsAcceptance -or $Phase8BGeneralization -or $CloudflareReleaseEval)) { throw '-GenieOnly requires an acceptance mode' }
    if ($GenieOnly) { $commands = @() }
    $env:TWIGGY_INFERENCE_BUDGET_DB_TEST = '1'
    foreach ($arguments in $commands) {
        Write-Output ('RUN ' + ($arguments -join ' '))
        & $python @arguments
        if ($LASTEXITCODE -ne 0) { throw ('Regression command failed: ' + ($arguments -join ' ')) }
    }
    Remove-Item Env:TWIGGY_INFERENCE_BUDGET_DB_TEST -ErrorAction SilentlyContinue
    if ($FeatureAcceptance) {
        Write-Output 'RUN scripts/phase8b_feature_acceptance.py'
        & $python scripts/phase8b_feature_acceptance.py
        if ($LASTEXITCODE -ne 0) { throw 'Phase 8B feature acceptance failed' }
    }
    if ($GroupAcceptance) {
        $env:TWIGGY_GROUP_DB_ACCEPTANCE = '1'
        Write-Output 'RUN disposable group transaction regression'
        & $python -m pytest -q tests/test_group_checkout_integration.py
        Remove-Item Env:TWIGGY_GROUP_DB_ACCEPTANCE -ErrorAction SilentlyContinue
        if ($LASTEXITCODE -ne 0) { throw 'Group checkout transaction acceptance failed' }
        Write-Output 'RUN scripts/group_api_acceptance.py'
        & $python scripts/group_api_acceptance.py "http://127.0.0.1:$ApiPort"
        if ($LASTEXITCODE -ne 0) { throw 'Group API acceptance failed' }
    }
    if ($McpAppsAcceptance) {
        Write-Output 'RUN scripts/mcp_apps_host_acceptance.py'
        & $python scripts/mcp_apps_host_acceptance.py "http://127.0.0.1:$ApiPort"
        if ($LASTEXITCODE -ne 0) { throw 'MCP Apps host acceptance failed' }
    }
    if ($Phase8BGeneralization) {
        foreach ($partitionName in $Phase8BPartitions) {
            $evidencePath = "results/phase8b-$partitionName.json"
            Write-Output "RUN scripts/phase8b_generalization.py --partition $partitionName --execute"
            & $python scripts/phase8b_generalization.py --base "http://127.0.0.1:$ApiPort" --partition $partitionName --execute --output $evidencePath
            if ($LASTEXITCODE -ne 0) { throw "Phase 8B $partitionName evaluation runner failed" }
        }
    }
    if ($CloudflareReleaseEval) {
        Write-Output 'RUN sanitized Cloudflare release evaluator through the isolated authenticated API'
        $caseArguments = @('--case', 'simple_choice', '--case', 'constraints_and_allergy', '--case', 'quantity_followup', '--case', 'substitution', '--case', 'ambiguity', '--case', 'checkout_gate', '--case', 'fresh_read_only', '--case', 'fresh_hinglish')
        if ($CloudflareReleaseFailuresOnly) { $caseArguments = @('--case', 'constraints_and_allergy', '--case', 'quantity_followup', '--case', 'substitution') }
        if ($CloudflareReleaseQuantityOnly) { $caseArguments = @('--case', 'quantity_followup') }
        if ($CloudflareReleaseQualityOnly) { $caseArguments = @('--case', 'ambiguity', '--case', 'fresh_hinglish') }
        if ($CloudflareReleaseSimpleOnly) { $caseArguments = @('--case', 'simple_choice') }
        & $python 'scripts/cloudflare_release_eval.py' '--base' "http://127.0.0.1:$ApiPort" @caseArguments
        if ($LASTEXITCODE -ne 0) { throw 'Sanitized Cloudflare release evaluator failed to run' }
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
    if ($GenieReceiptFault) {
        Write-Output 'RUN scripts/genie_receipt_acceptance.py prepare'
        & $python scripts/genie_receipt_acceptance.py prepare "http://127.0.0.1:$ApiPort"
        if ($LASTEXITCODE -ne 0) { throw 'Receipt fault setup failed' }
        Write-Output 'RUN scripts/genie_receipt_acceptance.py crash'
        & $python scripts/genie_receipt_acceptance.py crash "http://127.0.0.1:$ApiPort"
        if ($LASTEXITCODE -ne 0) { throw 'Expected application crash was not observed' }
        Remove-Item Env:GENIE_TEST_CRASH_AFTER_MCP_PLACEMENT -ErrorAction SilentlyContinue
        if ($apiProcess) { Stop-Process -Id $apiProcess.Id -ErrorAction SilentlyContinue }
        $apiProcess = Start-Process -FilePath $python -WorkingDirectory $repo -ArgumentList @('-m','uvicorn','server:app','--app-dir','src','--host','127.0.0.1','--port',[string]$ApiPort,'--no-access-log') -PassThru -WindowStyle Hidden -RedirectStandardError (Join-Path $repo 'results/genie-server-receipt-restart-error.log') -RedirectStandardOutput (Join-Path $repo 'results/genie-server-receipt-restart-output.log')
        $restartReady = $false
        for ($attempt = 0; $attempt -lt 30; $attempt++) {
            try { $reply = Invoke-WebRequest -Uri "http://127.0.0.1:$ApiPort/ready" -TimeoutSec 2 -UseBasicParsing; if ($reply.StatusCode -eq 200) { $restartReady = $true; break } }
            catch { Start-Sleep -Seconds 1 }
        }
        if (-not $restartReady) { throw 'Receipt recovery API did not become ready' }
        Write-Output 'RUN scripts/genie_receipt_acceptance.py reconcile'
        & $python scripts/genie_receipt_acceptance.py reconcile "http://127.0.0.1:$ApiPort"
        if ($LASTEXITCODE -ne 0) { throw 'Receipt reconciliation failed' }
    }
    if ($OfficialEval) {
        Write-Output 'RUN scripts/official_evaluation.py'
        $officialArgs = @('--base', "http://127.0.0.1:$ApiPort")
        if ($CasesFile) { $officialArgs += @('--cases-file', $CasesFile, '--partition', $Partition) }
        if ($OfficialCases.Count -gt 0) { $officialArgs += '--case'; $officialArgs += $OfficialCases }
        & $python scripts/official_evaluation.py @officialArgs
        if ($LASTEXITCODE -ne 0) { throw 'Official intent evaluation failed' }
    }
    if ($AdversarialEval) {
        Write-Output 'RUN scripts/mcp_adversarial_eval.py'
        & $python scripts/mcp_adversarial_eval.py
        if ($LASTEXITCODE -ne 0) { throw 'Direct MCP adversarial evaluation failed' }
    }
    if ($GenieHoldout) {
        Write-Output 'RUN scripts/genie_adversarial_eval.py'
        $holdoutArgs = @('scripts/genie_adversarial_eval.py', '--output', $GenieHoldoutOutput)
        foreach ($scenario in $GenieHoldoutScenario) { $holdoutArgs += @('--scenario', $scenario) }
        & $python @holdoutArgs
        if ($LASTEXITCODE -ne 0) { throw 'Genie holdout evaluation failed' }
    }
    if ($WebAcceptance) {
        Push-Location (Join-Path $repo 'web')
        try {
            $env:GENIE_BACKEND_URL = "http://127.0.0.1:$ApiPort"
            Write-Output 'RUN npm run build'
            npm run build
            if ($LASTEXITCODE -ne 0) { throw 'Frontend production build failed' }
            $webPortUsed = Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue
            if ($webPortUsed) { throw 'Port 3000 is in use; stop the existing local web process first' }
            $node = (Get-Command node.exe -ErrorAction Stop).Source
            $webProcess = Start-Process -FilePath $node -WorkingDirectory (Join-Path $repo 'web') -ArgumentList @('node_modules/next/dist/bin/next','start','--hostname','127.0.0.1','--port','3000') -PassThru -WindowStyle Hidden -RedirectStandardError (Join-Path $repo 'results/genie-web-server-error.log') -RedirectStandardOutput (Join-Path $repo 'results/genie-web-server-output.log')
            $webReady = $false
            for ($attempt = 0; $attempt -lt 30; $attempt++) {
                try { $reply = Invoke-WebRequest -Uri 'http://127.0.0.1:3000' -TimeoutSec 2 -UseBasicParsing; if ($reply.StatusCode -eq 200) { $webReady = $true; break } }
                catch { Start-Sleep -Seconds 1 }
            }
            if (-not $webReady) { throw 'Next.js did not become ready within 30 seconds' }
            Write-Output 'RUN npm run test:e2e'
            npm run test:e2e
            if ($LASTEXITCODE -ne 0) { throw 'Browser acceptance failed' }
        } finally {
            if ($webProcess -and -not $webProcess.HasExited) { Stop-Process -Id $webProcess.Id -Force -ErrorAction SilentlyContinue }
            Remove-Item Env:GENIE_BACKEND_URL -ErrorAction SilentlyContinue
            Pop-Location
        }
    }
    if ($WebFaultAcceptance) {
        Push-Location (Join-Path $repo 'web')
        try {
            $env:GENIE_BACKEND_URL = "http://127.0.0.1:$ApiPort"
            npm run build
            if ($LASTEXITCODE -ne 0) { throw 'Frontend production build failed' }
            if (Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue) { throw 'Port 3000 is in use; stop the existing local web process first' }
            $node = (Get-Command node.exe -ErrorAction Stop).Source
            $webProcess = Start-Process -FilePath $node -WorkingDirectory (Join-Path $repo 'web') -ArgumentList @('node_modules/next/dist/bin/next','start','--hostname','127.0.0.1','--port','3000') -PassThru -WindowStyle Hidden -RedirectStandardError (Join-Path $repo 'results/genie-web-fault-error.log') -RedirectStandardOutput (Join-Path $repo 'results/genie-web-fault-output.log')
            $webReady = $false
            for ($attempt = 0; $attempt -lt 30; $attempt++) {
                try { $reply = Invoke-WebRequest -Uri 'http://127.0.0.1:3000' -TimeoutSec 2 -UseBasicParsing; if ($reply.StatusCode -eq 200) { $webReady = $true; break } }
                catch { Start-Sleep -Seconds 1 }
            }
            if (-not $webReady) { throw 'Next.js did not become ready within 30 seconds' }
            npm run test:e2e -- tests/provider-failure.spec.ts
            if ($LASTEXITCODE -ne 0) { throw 'Browser provider failure acceptance failed' }
        } finally {
            if ($webProcess -and -not $webProcess.HasExited) { Stop-Process -Id $webProcess.Id -Force -ErrorAction SilentlyContinue }
            Remove-Item Env:GENIE_BACKEND_URL -ErrorAction SilentlyContinue
            Pop-Location
        }
    }
} finally {
    $ownedApiProcesses = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*uvicorn server:app*--port $ApiPort*" }
    foreach ($process in $ownedApiProcesses) { Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue }
    if ($apiProcess -and -not $apiProcess.HasExited) { Stop-Process -Id $apiProcess.Id -Force -ErrorAction SilentlyContinue }
    $ownedNextProcesses = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'node.exe' -and $_.CommandLine -like "*$repo*web*next start*--port 3000*" }
    foreach ($process in $ownedNextProcesses) { Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue }
    $ownedTestDatabase = docker ps -a --filter "name=^/$dbName$" --format '{{.Names}}'
    if ($ownedTestDatabase -eq $dbName) { try { docker rm -f $dbName *> $null } catch { } }
    Remove-Item -LiteralPath (Join-Path $repo 'results/genie-restart-state.json') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $repo 'results/genie-receipt-state.json') -ErrorAction SilentlyContinue
    Remove-Item Env:GENIE_TEST_CRASH_AFTER_MCP_PLACEMENT -ErrorAction SilentlyContinue
    Remove-Item Env:GENIE_TEST_MODE -ErrorAction SilentlyContinue
    Remove-Item Env:TWIGGY_GROUP_DB_ACCEPTANCE -ErrorAction SilentlyContinue
    Pop-Location
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:GENIE_MODEL -ErrorAction SilentlyContinue
    Remove-Item Env:GENIE_PROVIDER -ErrorAction SilentlyContinue
    Remove-Item Env:GENIE_FALLBACKS -ErrorAction SilentlyContinue
    Remove-Item Env:GENIE_BROWSER_PROVIDER_FAULT -ErrorAction SilentlyContinue
}
