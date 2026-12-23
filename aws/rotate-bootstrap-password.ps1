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
$stored = Import-Clixml -LiteralPath $secretsPath
if ($stored.pendingMaster) {
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($stored.pendingMaster)
    try { $replacement = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
} else {
    $bytes = New-Object byte[] 32
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $random.GetBytes($bytes) } finally { $random.Dispose() }
    $replacement = ([BitConverter]::ToString($bytes)).Replace('-', '').ToLowerInvariant()
    $stored.pendingMaster = ConvertTo-SecureString $replacement -AsPlainText -Force
    $stored.pendingOperationId = ''
    $pendingPath = Join-Path $PSScriptRoot ('.secrets.pending.' + [guid]::NewGuid().ToString('N') + '.clixml')
    try {
        $stored | Export-Clixml -LiteralPath $pendingPath
        Move-Item -LiteralPath $pendingPath -Destination $secretsPath -Force
    } finally { Remove-Item -LiteralPath $pendingPath -ErrorAction SilentlyContinue }
}
$operationId = [string]$stored.pendingOperationId
if (-not $operationId) {
    $operations = aws lightsail get-operations-for-resource --region $region `
        --resource-name $name --output json | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'Could not recover the pending database rotation operation' }
    $recent = @($operations.operations | Where-Object {
        $_.operationType -eq 'UpdateRelationalDatabase'
    } | Sort-Object createdAt -Descending | Select-Object -First 1)
    if ($recent.Count -gt 0 -and -not $recent[0].isTerminal) {
        $operationId = [string]$recent[0].id
    } elseif ($recent.Count -gt 0 -and $recent[0].status -eq 'Succeeded') {
        $operationId = [string]$recent[0].id
    }
}
if (-not $operationId) {
    $databaseState = aws lightsail get-relational-database --region $region `
        --relational-database-name $name --query 'relationalDatabase.state' --output text
    if ($LASTEXITCODE -ne 0 -or $databaseState -ne 'available') {
        throw 'Database is not available; encrypted pending secret was preserved for recovery'
    }
    $temporary = Join-Path $env:TEMP ('twiggy-rotation-' + [guid]::NewGuid().ToString('N') + '.json')
    try {
        $payload = @{relationalDatabaseName=$name;masterUserPassword=$replacement;applyImmediately=$true} | ConvertTo-Json -Compress
        [IO.File]::WriteAllText($temporary, $payload, (New-Object Text.UTF8Encoding($false)))
        $reply = & aws lightsail update-relational-database --region $region --cli-input-json ('file://' + $temporary) --output json | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0) { throw 'Master password rotation failed' }
    } finally { Remove-Item -LiteralPath $temporary -ErrorAction SilentlyContinue }
    $operationId = [string](@($reply.operations | Select-Object -First 1)[0].id)
    if (-not $operationId) { throw 'Rotation response did not include an operation identifier' }
}
$stored.pendingOperationId = $operationId
$pendingPath = Join-Path $PSScriptRoot ('.secrets.pending.' + [guid]::NewGuid().ToString('N') + '.clixml')
try {
    $stored | Export-Clixml -LiteralPath $pendingPath
    Move-Item -LiteralPath $pendingPath -Destination $secretsPath -Force
} finally { Remove-Item -LiteralPath $pendingPath -ErrorAction SilentlyContinue }
for ($attempt=0; $attempt -lt 90; $attempt++) {
    $operations = aws lightsail get-operations-for-resource --region $region `
        --resource-name $name --output json | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'Could not verify database rotation operation' }
    $matched = @($operations.operations | Where-Object {
        $_.id -eq $operationId
    } | Sort-Object createdAt -Descending | Select-Object -First 1)
    if ($matched.Count -gt 0 -and $matched[0].isTerminal) {
        if ($matched[0].status -ne 'Succeeded') { throw 'Master password rotation operation failed' }
        break
    }
    if ($attempt -eq 89) { throw 'Master password rotation remains pending; rerun to resume safely' }
    Start-Sleep -Seconds 10
}
$databaseState = aws lightsail get-relational-database --region $region `
    --relational-database-name $name --query 'relationalDatabase.state' --output text
if ($LASTEXITCODE -ne 0 -or $databaseState -ne 'available') { throw 'Database did not return to available state' }
$stored = Import-Clixml -LiteralPath $secretsPath
$stored.master = $stored.pendingMaster
$stored.Remove('pendingMaster')
$stored.Remove('pendingOperationId')
$completedPath = Join-Path $PSScriptRoot ('.secrets.rotated.' + [guid]::NewGuid().ToString('N') + '.clixml')
try {
    $stored | Export-Clixml -LiteralPath $completedPath
    Move-Item -LiteralPath $completedPath -Destination $secretsPath -Force
} finally { Remove-Item -LiteralPath $completedPath -ErrorAction SilentlyContinue }
$replacement = $null
Write-Output 'TWIGGY_MASTER_PASSWORD_ROTATED; operation succeeded and the encrypted local secret was updated'
