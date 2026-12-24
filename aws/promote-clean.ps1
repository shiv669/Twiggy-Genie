$ErrorActionPreference = 'Stop'
$region = 'ap-southeast-2'
$account = '642804682752'
$serviceName = 'twiggy-genie-api'
$databaseName = 'twiggy-genie-db'

$identity = aws sts get-caller-identity --region $region --output json 2>$null | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $identity.Account -ne $account) { throw 'Unexpected AWS account' }
$service = aws lightsail get-container-services --region $region --output json 2>$null | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not verify the existing Twiggy service' }
$service = @($service.containerServices | Where-Object { $_.containerServiceName -eq $serviceName })
$database = aws lightsail get-relational-database --region $region --relational-database-name $databaseName `
    --query 'relationalDatabase.{state:state,publiclyAccessible:publiclyAccessible}' --output json 2>$null | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $service.Count -ne 1 -or $database.state -ne 'available' -or $database.publiclyAccessible) {
    throw 'Existing Twiggy service or private database validation failed'
}

$url = [string]$service[0].url
if (-not $url.StartsWith('https://')) { throw 'Managed HTTPS endpoint is unavailable' }
$history = aws lightsail get-container-service-deployments --region $region --service-name $serviceName `
    --output json 2>$null | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect Twiggy deployment state' }
$active = @($history.deployments | Where-Object { $_.state -eq 'ACTIVE' -and $_.publicEndpoint } |
    Sort-Object version -Descending | Select-Object -First 1)[0]
if (-not $active -or -not $active.containers.api.image -or -not $active.containers.web.image) {
    throw 'A complete active Twiggy deployment is required'
}

$apiEnv = @{}
foreach ($property in $active.containers.api.environment.psobject.Properties) {
    if ($property.Name -notin @('MIGRATION_DATABASE_URL','TWIGGY_APP_PASSWORD','TWIGGY_OLD_APP_PASSWORD')) {
        $apiEnv[$property.Name] = $property.Value
    }
}
if (-not $apiEnv.ContainsKey('DATABASE_URL') -or -not $apiEnv.ContainsKey('AI_GATEWAY_API_KEY')) {
    throw 'Active API deployment is missing its required server configuration'
}
$api = @{ image=$active.containers.api.image; environment=$apiEnv; ports=$active.containers.api.ports }
if ($active.containers.api.command) { $api.command = $active.containers.api.command }
$web = @{ image=$active.containers.web.image; environment=$active.containers.web.environment;
          ports=$active.containers.web.ports }
if ($active.containers.web.command) { $web.command = $active.containers.web.command }
$payload = @{
    serviceName=$serviceName
    containers=@{api=$api;web=$web}
    publicEndpoint=@{containerName='web';containerPort=3000;healthCheck=@{
        healthyThreshold=2;unhealthyThreshold=2;timeoutSeconds=5;intervalSeconds=10;
        path='/ready';successCodes='200'}}
}
$path = Join-Path $env:TEMP ('twiggy-promote-' + [guid]::NewGuid().ToString('N') + '.json')
try {
    $content = $payload | ConvertTo-Json -Depth 12 -Compress
    [IO.File]::WriteAllText($path, $content, (New-Object Text.UTF8Encoding($false)))
    $acl = New-Object Security.AccessControl.FileSecurity
    $acl.SetAccessRuleProtection($true, $false)
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($sid,
        [Security.AccessControl.FileSystemRights]::FullControl,
        [Security.AccessControl.AccessControlType]::Allow)))
    Set-Acl -LiteralPath $path -AclObject $acl
    & aws lightsail create-container-service-deployment --region $region --cli-input-json ('file://' + $path) `
        --output json > $null 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'Clean Twiggy promotion request failed' }
} finally {
    Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
}

$version = $null
for ($attempt = 0; $attempt -lt 60; $attempt++) {
    $latest = aws lightsail get-container-service-deployments --region $region --service-name $serviceName `
        --query 'sort_by(deployments,&version)[-1].{version:version,state:state}' --output json 2>$null | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'Could not verify the clean deployment state' }
    if ($latest.state -eq 'ACTIVE') { $version = $latest.version; break }
    if ($latest.state -in @('FAILED','INACTIVE')) { throw "Clean deployment entered $($latest.state)" }
    Start-Sleep -Seconds 10
}
if (-not $version) { throw 'Clean deployment did not become active within ten minutes' }

$ready = $false
$headers = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    try {
        $reply = Invoke-WebRequest -Uri ($url.TrimEnd('/') + '/ready') -UseBasicParsing -TimeoutSec 8
        $ready = $reply.StatusCode -eq 200
        $headers = [bool]$reply.Headers['Content-Security-Policy'] -and
            [bool]$reply.Headers['Strict-Transport-Security']
        if ($ready -and $headers) { break }
    } catch {}
    Start-Sleep -Seconds 5
}
if (-not $ready -or -not $headers) { throw 'Clean public readiness or security headers did not verify' }

$secretFile = Join-Path $PSScriptRoot '.secrets.clixml'
if (Test-Path -LiteralPath $secretFile) {
    $secrets = Import-Clixml -LiteralPath $secretFile
    if ($secrets.pendingApp) {
        $secrets.app = $secrets.pendingApp
        $secrets.Remove('pendingApp')
        $saved = Join-Path $PSScriptRoot ('.secrets.completed.' + [guid]::NewGuid().ToString('N') + '.clixml')
        try { $secrets | Export-Clixml -LiteralPath $saved; Move-Item -LiteralPath $saved -Destination $secretFile -Force }
        finally { Remove-Item -LiteralPath $saved -ErrorAction SilentlyContinue }
    }
}
Write-Output "TWIGGY_CLEAN_PROMOTION_OK version=$version api_image=$($active.containers.api.image) web_image=$($active.containers.web.image) migration_credentials=removed readiness=ok security_headers=ok"
