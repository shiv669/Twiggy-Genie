param([switch]$Execute, [string]$ApprovalPhrase = '')
$ErrorActionPreference = 'Stop'
$region = 'ap-southeast-2'
$identity = aws sts get-caller-identity --region $region --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $identity.Account -ne '642804682752') { throw 'Unexpected AWS account' }
$services = aws lightsail get-container-services --region $region --output json | ConvertFrom-Json
$databases = aws lightsail get-relational-databases --region $region --output json | ConvertFrom-Json
$service = @($services.containerServices | Where-Object { $_.containerServiceName -eq 'twiggy-genie-api' })
$database = @($databases.relationalDatabases | Where-Object { $_.name -eq 'twiggy-genie-db' })
if (-not $Execute) {
    [pscustomobject]@{action='DRY_RUN';service=$service.Count;database=$database.Count;
                     note='Only exact Twiggy names are eligible'} | ConvertTo-Json
    return
}
if ($ApprovalPhrase -ne 'DELETE TWIGGY ONLY') { throw 'Explicit cleanup phrase required' }
if ($service.Count -gt 0) {
    if (-not @($service[0].tags | Where-Object { $_.key -eq 'Project' -and $_.value -eq 'TwiggyGenie' }).Count) { throw 'Service tag mismatch' }
    aws lightsail delete-container-service --region $region --service-name 'twiggy-genie-api' --query 'operations[].status' --output text
    if ($LASTEXITCODE -ne 0) { throw 'Twiggy service deletion failed' }
}
if ($database.Count -gt 0) {
    if (-not @($database[0].tags | Where-Object { $_.key -eq 'Project' -and $_.value -eq 'TwiggyGenie' }).Count) { throw 'Database tag mismatch' }
    $snapshot = 'twiggy-genie-final-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddHHmmss')
    aws lightsail delete-relational-database --region $region --relational-database-name 'twiggy-genie-db' --final-relational-database-snapshot-name $snapshot --query 'operations[].status' --output text
    if ($LASTEXITCODE -ne 0) { throw 'Twiggy database deletion failed' }
    Write-Output "Final Twiggy database snapshot: $snapshot (storage charges may continue)"
}
