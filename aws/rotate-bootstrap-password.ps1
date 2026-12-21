$ErrorActionPreference = 'Stop'
$region = 'ap-southeast-2'
$name = 'twiggy-genie-db'
$secretsPath = Join-Path $PSScriptRoot '.secrets.clixml'
if (-not (Test-Path $secretsPath)) { throw 'Local encrypted Twiggy secrets are missing' }
$identity = aws sts get-caller-identity --region $region --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $identity.Account -ne '642804682752') { throw 'Unexpected AWS account' }
$database = aws lightsail get-relational-database --region $region --relational-database-name $name --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $database.relationalDatabase.name -ne $name -or $database.relationalDatabase.publiclyAccessible) {
    throw 'Expected private Twiggy database was not found'
}
$bytes = New-Object byte[] 32
$random = [Security.Cryptography.RandomNumberGenerator]::Create()
try { $random.GetBytes($bytes) } finally { $random.Dispose() }
$replacement = ([BitConverter]::ToString($bytes)).Replace('-', '').ToLowerInvariant()
$temporary = Join-Path $env:TEMP ('twiggy-rotation-' + [guid]::NewGuid().ToString('N') + '.json')
try {
    $payload = @{relationalDatabaseName=$name;masterUserPassword=$replacement;applyImmediately=$true} | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($temporary, $payload, (New-Object Text.UTF8Encoding($false)))
    & aws lightsail update-relational-database --region $region --cli-input-json ('file://' + $temporary) --output json > $null
    if ($LASTEXITCODE -ne 0) { throw 'Master password rotation failed' }
} finally { Remove-Item -LiteralPath $temporary -ErrorAction SilentlyContinue }
$stored = Import-Clixml -LiteralPath $secretsPath
$stored.master = ConvertTo-SecureString $replacement -AsPlainText -Force
$stored | Export-Clixml -LiteralPath $secretsPath
$replacement = $null
Write-Output 'TWIGGY_MASTER_PASSWORD_ROTATED; previous bootstrap deployment credential invalidated'
