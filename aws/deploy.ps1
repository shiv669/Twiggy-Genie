param(
    [Parameter(Mandatory=$true)][string]$ApprovalPhrase
)
$ErrorActionPreference = 'Stop'
$region = 'ap-southeast-2'
$account = '642804682752'
$serviceName = 'twiggy-genie-api'
$databaseName = 'twiggy-genie-db'
$secretFile = Join-Path $PSScriptRoot '.secrets.clixml'
if ($ApprovalPhrase -ne 'CREATE TWIGGY $30/MONTH') { throw 'Approval phrase does not match the reviewed resource plan' }
$identity = aws sts get-caller-identity --region $region --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $identity.Account -ne $account) { throw 'Unexpected AWS account' }
Set-Location (Resolve-Path (Join-Path $PSScriptRoot '..'))
$commit = (git rev-parse HEAD).Trim()
$pending = @(git status --porcelain | Where-Object { $_ -notmatch 'aws/deployment\.json$' })
if ($LASTEXITCODE -ne 0 -or $pending.Count -gt 0) { throw 'Commit and review all source changes before deployment' }
$imageCommit = (git rev-list -1 HEAD -- Dockerfile requirements-linux.lock src scripts migrations twiggy twiggy_genie_v1 certs web).Trim()
$version = $imageCommit.Substring(0,12)
$plugin = Join-Path (Get-Location) 'tools\lightsailctl.exe'
if (-not (Test-Path $plugin)) { throw 'Download official lightsailctl into tools\lightsailctl.exe first' }
$env:PATH = (Split-Path $plugin) + [IO.Path]::PathSeparator + $env:PATH

function New-HexSecret {
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return ([BitConverter]::ToString($bytes)).Replace('-', '').ToLowerInvariant()
}
function From-Secure([Security.SecureString]$value) {
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($value)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
}
function Invoke-LightsailJson([string]$operation, [object]$payload) {
    $path = Join-Path $env:TEMP ('twiggy-' + [guid]::NewGuid().ToString('N') + '.json')
    try {
        [IO.File]::WriteAllText($path, ($payload | ConvertTo-Json -Depth 12 -Compress), (New-Object Text.UTF8Encoding($false)))
        & aws lightsail $operation --region $region --cli-input-json ('file://' + $path) --output json > $null
        if ($LASTEXITCODE -ne 0) { throw "Lightsail $operation failed" }
    } finally { Remove-Item -LiteralPath $path -ErrorAction SilentlyContinue }
}
function Read-Services {
    $result = aws lightsail get-container-services --region $region --output json | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'Could not read container services' }
    return @($result.containerServices | Where-Object { $_.containerServiceName -eq $serviceName })
}
function Read-Databases {
    $result = aws lightsail get-relational-databases --region $region --output json | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'Could not read relational databases' }
    return @($result.relationalDatabases | Where-Object { $_.name -eq $databaseName })
}
function Wait-For([scriptblock]$probe, [string]$label) {
    for ($attempt=0; $attempt -lt 60; $attempt++) {
        $result = & $probe
        if ($result -eq 'READY') { return }
        if ($result -match 'FAILED|ERROR') { throw "$label entered failure state: $result" }
        Start-Sleep -Seconds 10
    }
    throw "$label did not become ready within ten minutes"
}

$existingService = @(Read-Services)
$existingDatabase = @(Read-Databases)
if (-not (Test-Path $secretFile)) {
    if ($existingDatabase.Count -gt 0) { throw 'Database exists but local encrypted Twiggy secrets are missing' }
    @{master=(ConvertTo-SecureString (New-HexSecret) -AsPlainText -Force);
      app=(ConvertTo-SecureString (New-HexSecret) -AsPlainText -Force)} | Export-Clixml -LiteralPath $secretFile
}
$secrets = Import-Clixml -LiteralPath $secretFile
$master = From-Secure $secrets.master
$appPassword = From-Secure $secrets.app
if ($existingDatabase.Count -eq 0) {
    Invoke-LightsailJson 'create-relational-database' @{
        relationalDatabaseName=$databaseName; relationalDatabaseBlueprintId='postgres_16';
        relationalDatabaseBundleId='micro_2_0'; masterDatabaseName='twiggy';
        masterUsername='twiggyadmin'; masterUserPassword=$master; publiclyAccessible=$false;
        tags=@(@{key='Project';value='TwiggyGenie'},@{key='Environment';value='Development'})
    }
}
if ($existingService.Count -eq 0) {
    & aws lightsail create-container-service --region $region --service-name $serviceName --power small --scale 1 --tags 'key=Project,value=TwiggyGenie' 'key=Environment,value=Development' --query 'containerService.containerServiceName' --output text > $null
    if ($LASTEXITCODE -ne 0) { throw 'Container service creation failed' }
}
Wait-For { $item=@(Read-Databases)[0]; if ($item.state -eq 'available') {'READY'} else {$item.state} } 'Twiggy database'
Wait-For { $item=@(Read-Services)[0]; if ($item.state -in @('READY','RUNNING')) {'READY'} else {$item.state} } 'Twiggy container service'
$database = @(Read-Databases)[0]
if ($database.publiclyAccessible) { throw 'Twiggy database is publicly accessible; refusing deployment' }
$dbHost = $database.masterEndpoint.address
if (-not $dbHost) { throw 'Twiggy database endpoint is missing' }
$service = @(Read-Services)[0]
$publicUrl = [string]$service.url
if (-not $publicUrl.StartsWith('https://')) { throw 'Managed HTTPS service URL is unavailable' }
$hostName = ([uri]$publicUrl).Host

docker build --tag "twiggy-genie-api:$version" . > $null
if ($LASTEXITCODE -ne 0) { throw 'Docker build failed' }
$published = aws lightsail get-container-images --region $region --service-name $serviceName --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not discover existing Twiggy images' }
$image = @($published.containerImages | Where-Object { $_.image -like "*:twiggy-genie-api.twiggy-$version.*" } | Select-Object -First 1).image
if (-not $image) {
    & aws lightsail push-container-image --region $region --service-name $serviceName --label "twiggy-$version" --image "twiggy-genie-api:$version" > $null
    if ($LASTEXITCODE -ne 0) { throw 'Image push failed' }
    $published = aws lightsail get-container-images --region $region --service-name $serviceName --output json | ConvertFrom-Json
    $image = @($published.containerImages | Where-Object { $_.image -like "*:twiggy-genie-api.twiggy-$version.*" } | Select-Object -First 1).image
    if (-not $image) { throw 'Uploaded image not found in Lightsail image registry' }
}
$webImage = @($published.containerImages | Where-Object { $_.image -like "*:twiggy-genie-web.web-$version.*" } | Select-Object -First 1).image
if (-not $webImage) {
    Push-Location (Join-Path (Get-Location) 'web')
    try {
        docker build --file Dockerfile --tag "twiggy-genie-web:$version" . > $null
        if ($LASTEXITCODE -ne 0) { throw 'Web Docker build failed' }
    } finally { Pop-Location }
    & aws lightsail push-container-image --region $region --service-name $serviceName --label "web-$version" --image "twiggy-genie-web:$version" > $null
    if ($LASTEXITCODE -ne 0) { throw 'Web image push failed' }
    $published = aws lightsail get-container-images --region $region --service-name $serviceName --output json | ConvertFrom-Json
    $webImage = @($published.containerImages | Where-Object { $_.image -like "*:twiggy-genie-web.web-$version.*" } | Select-Object -First 1).image
    if (-not $webImage) { throw 'Uploaded web image not found in Lightsail image registry' }
}
$common = @{PORT='8000';TWIGGY_ENV='production';PGSSLROOTCERT='/app/certs/rds-ap-southeast-2.crt'}
$masterEnv = $common.Clone()
$masterEnv.DATABASE_URL = "postgresql://twiggyadmin:$master@${dbHost}:5432/twiggy"
$masterEnv.TWIGGY_APP_PASSWORD = $appPassword
$history = aws lightsail get-container-service-deployments --region $region --service-name $serviceName --query 'deployments[].{version:version,state:state,publicEndpoint:publicEndpoint,containers:{api:containers.api.image,web:containers.web.image,bootstrap:containers.bootstrap.image}}' --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect Twiggy deployments' }
$latest = @($history | Sort-Object version -Descending | Select-Object -First 1)[0]
$apiAlreadyPresent = $latest -and $latest.containers.api
if (-not $apiAlreadyPresent) {
    if (-not $latest) {
        Invoke-LightsailJson 'create-container-service-deployment' @{
            serviceName=$serviceName;
            containers=@{bootstrap=@{image=$image;command=@('sh','-c','python scripts/bootstrap.py && sleep 3600');environment=$masterEnv}}
        }
    } elseif (-not $latest.containers.bootstrap) { throw 'Unexpected existing Twiggy deployment' }
    $booted = $false
    for ($attempt=0; $attempt -lt 40; $attempt++) {
        $lines = aws lightsail get-container-log --region $region --service-name $serviceName --container-name bootstrap --query 'logEvents[].message' --output text 2>$null
        if ($lines -match 'BOOTSTRAP_COMPLETE restaurants=120 dishes=3000 users=0 orders=0') { $booted=$true; break }
        Start-Sleep -Seconds 10
    }
    if (-not $booted) { throw 'Bootstrap completion was not observed; inspect Twiggy deployment logs before proceeding' }
    Wait-For {
        $progress = aws lightsail get-container-service-deployments --region $region --service-name $serviceName --query 'sort_by(deployments,&version)[-1].state' --output text
        if ($progress -eq 'ACTIVE') {'READY'} else {$progress}
    } 'Twiggy bootstrap deployment'
}
$application = $common.Clone()
$application.DATABASE_URL = "postgresql://twiggy_app:$appPassword@${dbHost}:5432/twiggy"
$application.MCP_ALLOWED_HOSTS = 'localhost:8000,127.0.0.1:8000'
$origin = $publicUrl.TrimEnd('/')
$clientOrigins = "$origin,http://localhost:6274,http://127.0.0.1:6274"
$application.MCP_ALLOWED_ORIGINS = $clientOrigins
$application.GENIE_MCP_URL = 'http://127.0.0.1:8000/mcp'
$application.WEATHER_ENABLED = 'false'
$frontend = @{
    NODE_ENV='production'; PORT='3000'; GENIE_BACKEND_URL='http://localhost:8000';
    WEB_ORIGIN=$origin; MCP_CLIENT_ORIGINS=$clientOrigins
}
$history = aws lightsail get-container-service-deployments --region $region --service-name $serviceName --query 'deployments[].{version:version,state:state,publicEndpoint:publicEndpoint,containers:{api:containers.api.image,web:containers.web.image,bootstrap:containers.bootstrap.image}}' --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect Twiggy deployments before update' }
$previousDeployment = @($history | Where-Object { $_.state -eq 'ACTIVE' -and $_.publicEndpoint } | Sort-Object version -Descending | Select-Object -First 1)[0]
if ($apiAlreadyPresent -and -not $previousDeployment) { throw 'No active public deployment is available for rollback' }
$webAlreadyPresent = $latest -and $latest.containers.web -and $latest.containers.web -eq $webImage
if (-not $apiAlreadyPresent -or $latest.containers.api -ne $image -or -not $webAlreadyPresent) {
    Invoke-LightsailJson 'create-container-service-deployment' @{
        serviceName=$serviceName;
        containers=@{
            web=@{image=$webImage;environment=$frontend;ports=@{'3000'='HTTP'}};
            api=@{image=$image;environment=$application;ports=@{'8000'='HTTP'}}
        };
        publicEndpoint=@{containerName='web';containerPort=3000;healthCheck=@{
            healthyThreshold=2;unhealthyThreshold=2;timeoutSeconds=5;intervalSeconds=10;
            path='/ready';successCodes='200'}}
    }
}
Wait-For {
    $progress = aws lightsail get-container-service-deployments --region $region --service-name $serviceName --query 'sort_by(deployments,&version)[-1].state' --output text
    if ($progress -eq 'ACTIVE') {'READY'} else {$progress}
} 'Twiggy API deployment'
$ready = $false
for ($attempt=0; $attempt -lt 60; $attempt++) {
    try {
        $reply = Invoke-WebRequest -Uri ($publicUrl.TrimEnd('/') + '/ready') -UseBasicParsing -TimeoutSec 8
        if ($reply.StatusCode -eq 200) { $ready=$true;break }
    } catch {}
    Start-Sleep -Seconds 10
}
if (-not $ready) { throw 'Public readiness did not pass within ten minutes; inspect Twiggy logs' }
$active = aws lightsail get-container-service-deployments --region $region --service-name $serviceName --query 'sort_by(deployments,&version)[-1].version' --output text
if ($LASTEXITCODE -ne 0) { throw 'Deployment is ready but its version could not be recorded' }
$previousVersion = $null
if ($previousDeployment) { $previousVersion = $previousDeployment.version }
$evidence = @{account=$account;region=$region;service=$serviceName;database=$databaseName;
    sourceCommit=$commit;apiImage=$image;webImage=$webImage;url=$publicUrl;
    previousDeploymentVersion=$previousVersion;deploymentVersion=[int]$active;
    deployedAt=(Get-Date).ToUniversalTime().ToString('o')}
$evidence | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'deployment.json') -Encoding UTF8
Write-Output "TWIGGY_DEPLOYED $publicUrl source=$commit api=$image web=$webImage rollback=$($previousDeployment.version)"
