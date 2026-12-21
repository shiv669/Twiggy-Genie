param()
$ErrorActionPreference = 'Stop'
$region = 'ap-southeast-2'
$expected = '642804682752'
$identity = aws sts get-caller-identity --region $region --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $identity.Account -ne $expected) { throw 'Unexpected AWS account or STS failure' }
$services = aws lightsail get-container-services --region $region --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not list Lightsail container services' }
$databases = aws lightsail get-relational-databases --region $region --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not list Lightsail databases' }
$powers = aws lightsail get-container-service-powers --region $region --output json | ConvertFrom-Json
$bundles = aws lightsail get-relational-database-bundles --region $region --output json | ConvertFrom-Json
$blueprints = aws lightsail get-relational-database-blueprints --region $region --output json | ConvertFrom-Json
$service = @($services.containerServices | Where-Object { $_.containerServiceName -eq 'twiggy-genie-api' })
$database = @($databases.relationalDatabases | Where-Object { $_.name -eq 'twiggy-genie-db' })
$small = @($powers.powers | Where-Object { $_.name -eq 'small' -and $_.isActive })[0]
$micro = @($bundles.bundles | Where-Object { $_.bundleId -eq 'micro_2_0' -and $_.isActive })[0]
$postgres = @($blueprints.blueprints | Where-Object { $_.blueprintId -eq 'postgres_16' })[0]
if (-not $small -or -not $micro -or -not $postgres) { throw 'Selected plans are unavailable' }
[pscustomobject]@{
    account = $identity.Account
    region = $region
    service_exists = ($service.Count -gt 0)
    database_exists = ($database.Count -gt 0)
    service_power = $small.name
    service_monthly_usd = $small.price
    database_bundle = $micro.bundleId
    database_monthly_usd = $micro.price
    database_encrypted = $micro.isEncrypted
    postgres_version = $postgres.engineVersion
    estimated_monthly_usd = ($small.price + $micro.price)
    lightsailctl_available = ((Test-Path (Join-Path $PSScriptRoot '..\tools\lightsailctl.exe')) -or [bool](Get-Command lightsailctl -ErrorAction SilentlyContinue))
} | ConvertTo-Json
