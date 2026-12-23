param([Parameter(Mandatory=$true)][int]$DeploymentVersion)
$ErrorActionPreference = 'Stop'
$region = 'ap-southeast-2'
$service = 'twiggy-genie-api'
$secretsPath = Join-Path $PSScriptRoot '.secrets.clixml'
if (-not (Test-Path -LiteralPath $secretsPath)) { throw 'Local encrypted Twiggy secrets are missing' }
$stored = Import-Clixml -LiteralPath $secretsPath
$appPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($stored.app)
try { $appPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($appPointer) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($appPointer) }
$identity = aws sts get-caller-identity --region $region --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $identity.Account -ne '642804682752') { throw 'Unexpected AWS account' }
$history = aws lightsail get-container-service-deployments --region $region --service-name $service --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not read Twiggy deployment history' }
$previous = @($history.deployments | Where-Object { $_.version -eq $DeploymentVersion })
if ($previous.Count -ne 1 -or -not $previous[0].publicEndpoint) { throw 'Requested application deployment version is unavailable' }
$database = aws lightsail get-relational-database --region $region --relational-database-name 'twiggy-genie-db' --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $database.relationalDatabase.publiclyAccessible) { throw 'Expected private Twiggy database was not found' }
$endpoint = $database.relationalDatabase.masterEndpoint.address
$expectedDatabaseUrl = "postgresql://twiggy_app:$appPassword@${endpoint}:5432/twiggy"
$targetApi = $previous[0].containers.api
if (-not $targetApi -or $targetApi.environment.DATABASE_URL -cne $expectedDatabaseUrl) {
    throw 'Rollback target does not use the currently active restricted database credential'
}
if ($targetApi.environment.MIGRATION_DATABASE_URL -or $targetApi.environment.TWIGGY_OLD_APP_PASSWORD) {
    throw 'Rollback target contains retired migration credentials'
}
$payload = @{serviceName=$service;containers=$previous[0].containers;publicEndpoint=$previous[0].publicEndpoint}
$path = Join-Path $env:TEMP ('twiggy-rollback-' + [guid]::NewGuid().ToString('N') + '.json')
try {
    [IO.File]::WriteAllText($path, ($payload | ConvertTo-Json -Depth 12 -Compress), (New-Object Text.UTF8Encoding($false)))
    aws lightsail create-container-service-deployment --region $region --cli-input-json ('file://' + $path) --query 'containerService.currentDeployment.version' --output text
    if ($LASTEXITCODE -ne 0) { throw 'Rollback request failed' }
} finally { Remove-Item -LiteralPath $path -ErrorAction SilentlyContinue }
