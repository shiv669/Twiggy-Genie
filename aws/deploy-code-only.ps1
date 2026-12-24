param([switch]$EnableTodayEvaluationBudget)
$ErrorActionPreference = 'Stop'
$region = 'ap-southeast-2'
$account = '642804682752'
$serviceName = 'twiggy-genie-api'
$databaseName = 'twiggy-genie-db'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $projectRoot

$identity = aws sts get-caller-identity --region $region --query Account --output text 2>$null
if ($LASTEXITCODE -ne 0 -or $identity -ne $account) { throw 'Twiggy AWS account verification failed' }
$services = aws lightsail get-container-services --region $region --output json 2>$null | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Twiggy service inspection failed' }
$service = @($services.containerServices | Where-Object { $_.containerServiceName -eq $serviceName })
if ($service.Count -ne 1 -or $service[0].power -ne 'small' -or $service[0].scale -ne 1) {
    throw 'Existing Twiggy service configuration did not match the approved footprint'
}
$database = aws lightsail get-relational-database --region $region --relational-database-name $databaseName `
    --query 'relationalDatabase.{state:state,publiclyAccessible:publiclyAccessible}' --output json 2>$null | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $database.state -ne 'available' -or $database.publiclyAccessible) {
    throw 'Private Twiggy database verification failed'
}

$history = aws lightsail get-container-service-deployments --region $region --service-name $serviceName `
    --output json 2>$null | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Twiggy deployment inspection failed' }
if (@($history.deployments | Where-Object { $_.state -eq 'IN_PROGRESS' }).Count -gt 0) {
    throw 'Another Twiggy deployment is in progress'
}
$active = @($history.deployments | Where-Object { $_.state -eq 'ACTIVE' -and $_.publicEndpoint } |
    Sort-Object version -Descending | Select-Object -First 1)[0]
if (-not $active -or -not $active.containers.api.image -or -not $active.containers.web.image) {
    throw 'Complete active Twiggy deployment is unavailable'
}

$apiEnvironment = @{}
foreach ($entry in $active.containers.api.environment.psobject.Properties) {
    $apiEnvironment[$entry.Name] = $entry.Value
}
$temporaryBudgetKeys = @('GENIE_TEMPORARY_EVALUATION_BUDGET_UNTIL_UTC',
    'GENIE_TEMPORARY_EVALUATION_TOKEN_BUDGET',
    'GENIE_TEMPORARY_EVALUATION_GATEWAY_MICRODOLLAR_BUDGET')
foreach ($key in $temporaryBudgetKeys) { $apiEnvironment.Remove($key) }
if ($EnableTodayEvaluationBudget) {
    $apiEnvironment['GENIE_TEMPORARY_EVALUATION_TOKEN_BUDGET'] = '1000000'
    $apiEnvironment['GENIE_TEMPORARY_EVALUATION_GATEWAY_MICRODOLLAR_BUDGET'] = '240000'
    $apiEnvironment['GENIE_TEMPORARY_EVALUATION_BUDGET_UNTIL_UTC'] =
        [DateTime]::UtcNow.Date.AddDays(1).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
}
$restrictedDatabase = [string]$apiEnvironment['DATABASE_URL'] -match '^postgresql://twiggy_app:'
$forbiddenRuntimeKeys = @('MIGRATION_DATABASE_URL','TWIGGY_APP_PASSWORD','TWIGGY_OLD_APP_PASSWORD',
    'AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY','AWS_SESSION_TOKEN')
if (-not $restrictedDatabase -or ($forbiddenRuntimeKeys | Where-Object { $apiEnvironment.ContainsKey($_) })) {
    throw 'Active API runtime credential boundary is not eligible for code-only deployment'
}
if ($apiEnvironment['GENIE_PROVIDER'] -ne 'vercel_gateway' -or
    $apiEnvironment['GENIE_MODEL'] -ne 'nvidia/nemotron-3.5-super-vl' -or
    [string]$apiEnvironment['GENIE_FALLBACKS']) {
    throw 'Active inference route differs from the approved route'
}

$releaseCommit = (git rev-parse HEAD).Trim()
$sourceCommit = (git rev-list -1 HEAD -- Dockerfile requirements-linux.lock src scripts migrations twiggy twiggy_genie_v1 certs web).Trim()
if ($LASTEXITCODE -ne 0 -or $releaseCommit.Length -ne 40 -or $sourceCommit.Length -ne 40) {
    throw 'Git source identity is unavailable'
}
if (@(git status --porcelain).Count -gt 0) { throw 'Commit and review all changes before deployment' }
$imageTag = $sourceCommit.Substring(0, 12)
$imageLocal = "twiggy-genie-api:$imageTag"
$plugin = Join-Path $projectRoot 'tools\lightsailctl.exe'
if (-not (Test-Path -LiteralPath $plugin)) { throw 'Official Lightsail image plugin is unavailable' }
$env:PATH = (Split-Path $plugin) + [IO.Path]::PathSeparator + $env:PATH

$buildStdout = Join-Path $env:TEMP ('twiggy-build-' + [guid]::NewGuid().ToString('N') + '.out')
$buildStderr = Join-Path $env:TEMP ('twiggy-build-' + [guid]::NewGuid().ToString('N') + '.err')
try {
    $dockerExe = (Get-Command docker.exe -ErrorAction Stop).Source
    $build = Start-Process -FilePath $dockerExe -ArgumentList @('build','--tag',$imageLocal,'.') `
        -Wait -PassThru -NoNewWindow -RedirectStandardOutput $buildStdout -RedirectStandardError $buildStderr
    if ($build.ExitCode -ne 0) { throw 'Twiggy API image build failed' }
} finally {
    Remove-Item -LiteralPath $buildStdout,$buildStderr -Force -ErrorAction SilentlyContinue
}
$images = aws lightsail get-container-images --region $region --service-name $serviceName --output json 2>$null | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Twiggy image registry inspection failed' }
$apiImage = @($images.containerImages | Where-Object { $_.image -like "*:twiggy-genie-api.twiggy-$imageTag.*" } |
    Select-Object -First 1).image
if (-not $apiImage) {
    $pushStdout = Join-Path $env:TEMP ('twiggy-push-' + [guid]::NewGuid().ToString('N') + '.out')
    $pushStderr = Join-Path $env:TEMP ('twiggy-push-' + [guid]::NewGuid().ToString('N') + '.err')
    try {
        $awsExe = (Get-Command aws.exe -ErrorAction Stop).Source
        $pushArgs = @('lightsail','push-container-image','--region',$region,'--service-name',$serviceName,
            '--label',"twiggy-$imageTag",'--image',$imageLocal)
        $push = Start-Process -FilePath $awsExe -ArgumentList $pushArgs -Wait -PassThru -NoNewWindow `
            -RedirectStandardOutput $pushStdout -RedirectStandardError $pushStderr
        if ($push.ExitCode -ne 0) { throw 'Twiggy API image upload failed' }
    } finally {
        Remove-Item -LiteralPath $pushStdout,$pushStderr -Force -ErrorAction SilentlyContinue
    }
    for ($attempt = 0; $attempt -lt 30 -and -not $apiImage; $attempt++) {
        Start-Sleep -Seconds 2
        $images = aws lightsail get-container-images --region $region --service-name $serviceName --output json 2>$null | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0) { throw 'Twiggy image registry verification failed' }
        $apiImage = @($images.containerImages | Where-Object { $_.image -like "*:twiggy-genie-api.twiggy-$imageTag.*" } |
            Select-Object -First 1).image
    }
}
if (-not $apiImage) { throw 'Uploaded Twiggy API image did not become available' }

$deployment = @{
    serviceName = $serviceName
    containers = @{
        api = @{ image = $apiImage; environment = $apiEnvironment; ports = $active.containers.api.ports }
        web = @{ image = $active.containers.web.image; environment = $active.containers.web.environment;
                 ports = $active.containers.web.ports }
    }
    publicEndpoint = @{ containerName = 'web'; containerPort = 3000; healthCheck = @{
        healthyThreshold = 2; unhealthyThreshold = 2; timeoutSeconds = 5; intervalSeconds = 10;
        path = '/ready'; successCodes = '200'
    } }
}
if ($active.containers.api.command) { $deployment.containers.api.command = $active.containers.api.command }
if ($active.containers.web.command) { $deployment.containers.web.command = $active.containers.web.command }
$tempPath = Join-Path $env:TEMP ('twiggy-code-release-' + [guid]::NewGuid().ToString('N') + '.json')
try {
    [IO.File]::WriteAllText($tempPath, '', (New-Object Text.UTF8Encoding($false)))
    $acl = New-Object Security.AccessControl.FileSecurity
    $acl.SetAccessRuleProtection($true, $false)
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($sid,
        [Security.AccessControl.FileSystemRights]::FullControl,
        [Security.AccessControl.AccessControlType]::Allow)))
    Set-Acl -LiteralPath $tempPath -AclObject $acl
    [IO.File]::WriteAllText($tempPath, ($deployment | ConvertTo-Json -Depth 12 -Compress),
        (New-Object Text.UTF8Encoding($false)))
    & aws lightsail create-container-service-deployment --region $region --cli-input-json ('file://' + $tempPath) `
        --output json > $null 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'Twiggy code-only deployment request failed' }
} finally {
    Remove-Item -LiteralPath $tempPath -Force -ErrorAction SilentlyContinue
}

$version = $null
for ($attempt = 0; $attempt -lt 60; $attempt++) {
    $latest = aws lightsail get-container-service-deployments --region $region --service-name $serviceName `
        --query 'sort_by(deployments,&version)[-1].{version:version,state:state}' --output json 2>$null | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'Twiggy deployment state could not be verified' }
    if ($latest.state -eq 'ACTIVE') { $version = $latest.version; break }
    if ($latest.state -in @('FAILED','INACTIVE')) { throw "Twiggy code-only deployment entered $($latest.state)" }
    Start-Sleep -Seconds 10
}
if (-not $version) { throw 'Twiggy code-only deployment did not activate within ten minutes' }

$baseUrl = ([string]$service[0].url).TrimEnd('/')
$ready = $false
$securityHeaders = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    try {
        $reply = Invoke-WebRequest -Uri ($baseUrl + '/ready') -UseBasicParsing -TimeoutSec 8
        $ready = $reply.StatusCode -eq 200
        $securityHeaders = [bool]$reply.Headers['Content-Security-Policy'] -and
            [bool]$reply.Headers['Strict-Transport-Security']
        if ($ready -and $securityHeaders) { break }
    } catch {}
    Start-Sleep -Seconds 5
}
if (-not $ready -or -not $securityHeaders) { throw 'Public readiness or security headers failed after activation' }
$verifyStdout = Join-Path $env:TEMP ('twiggy-verify-' + [guid]::NewGuid().ToString('N') + '.out')
$verifyStderr = Join-Path $env:TEMP ('twiggy-verify-' + [guid]::NewGuid().ToString('N') + '.err')
try {
    $awsExe = (Get-Command aws.exe -ErrorAction Stop).Source
    $verifyArgs = @('lightsail','get-container-service-deployments','--region',$region,
        '--service-name',$serviceName,'--query',
        'sort_by(deployments,&version)[-1].{version:version,state:state,api:containers.api.image}',
        '--output','json')
    $verification = Start-Process -FilePath $awsExe -ArgumentList $verifyArgs -Wait -PassThru -NoNewWindow `
        -RedirectStandardOutput $verifyStdout -RedirectStandardError $verifyStderr
    if ($verification.ExitCode -ne 0) { throw 'Active source verification failed' }
    $deployed = Get-Content -LiteralPath $verifyStdout -Raw | ConvertFrom-Json
} finally {
    Remove-Item -LiteralPath $verifyStdout,$verifyStderr -Force -ErrorAction SilentlyContinue
}
if (-not $deployed -or $deployed.version -ne $version -or $deployed.state -ne 'ACTIVE' -or
    $deployed.api -ne $apiImage) {
    throw 'Active API image does not match the source commit image'
}

$record = @{
    url = $baseUrl + '/'
    deployedAt = [DateTime]::UtcNow.ToString('o')
    webImage = $deployed.containers.web.image
    region = $region
    apiImage = $apiImage
    sourceCommit = $sourceCommit
    releaseCommit = $releaseCommit
    service = $serviceName
    previousDeploymentVersion = $active.version
    deploymentVersion = $version
    account = $account
    database = $databaseName
    deploymentMode = 'code_only_no_migration_no_rotation'
}
$deploymentPath = Join-Path $PSScriptRoot 'deployment.json'
[IO.File]::WriteAllText($deploymentPath, ($record | ConvertTo-Json -Depth 4),
    (New-Object Text.UTF8Encoding($false)))
Write-Output "TWIGGY_CODE_ONLY_RELEASE_OK version=$version source=$sourceCommit release_commit=$releaseCommit readiness=ok security_headers=ok database_rotation=skipped migrations=skipped"
