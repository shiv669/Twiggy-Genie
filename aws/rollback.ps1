param([Parameter(Mandatory=$true)][int]$DeploymentVersion)
$ErrorActionPreference = 'Stop'
$region = 'ap-southeast-2'
$service = 'twiggy-genie-api'
$identity = aws sts get-caller-identity --region $region --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $identity.Account -ne '642804682752') { throw 'Unexpected AWS account' }
$history = aws lightsail get-container-service-deployments --region $region --service-name $service --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not read Twiggy deployment history' }
$previous = @($history.deployments | Where-Object { $_.version -eq $DeploymentVersion })
if ($previous.Count -ne 1 -or -not $previous[0].publicEndpoint) { throw 'Requested application deployment version is unavailable' }
$payload = @{serviceName=$service;containers=$previous[0].containers;publicEndpoint=$previous[0].publicEndpoint}
$path = Join-Path $env:TEMP ('twiggy-rollback-' + [guid]::NewGuid().ToString('N') + '.json')
try {
    [IO.File]::WriteAllText($path, ($payload | ConvertTo-Json -Depth 12 -Compress), (New-Object Text.UTF8Encoding($false)))
    aws lightsail create-container-service-deployment --region $region --cli-input-json ('file://' + $path) --query 'containerService.currentDeployment.version' --output text
    if ($LASTEXITCODE -ne 0) { throw 'Rollback request failed' }
} finally { Remove-Item -LiteralPath $path -ErrorAction SilentlyContinue }
