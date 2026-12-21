param([Parameter(Mandatory=$true)][string]$BaseUrl)
$ErrorActionPreference = 'Stop'
$root = $BaseUrl.TrimEnd('/')
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$bearer = (Invoke-RestMethod -Uri "$root/api/eval/token" -Method Post -ContentType 'application/json' -Body $profile).token
if (-not $bearer) { throw 'Evaluation token issuance failed' }
$sessionFile = Join-Path $env:TEMP ('twiggy-inspector-' + [guid]::NewGuid().ToString('N') + '.json')
$session = @{mcpServers=@{twiggy=@{type='http';url="$root/mcp";headers=@{Authorization="Bearer $bearer"}}}} |
    ConvertTo-Json -Depth 6
[IO.File]::WriteAllText($sessionFile, $session, (New-Object Text.UTF8Encoding($false)))

function Call-Inspector([string]$tool, [string[]]$arguments = @()) {
    $command = @('--yes','@modelcontextprotocol/inspector@2.20.0','--cli','--config',$sessionFile,
        '--server','twiggy','--method','tools/call','--tool-name',$tool)
    foreach ($argument in $arguments) { $command += @('--tool-arg',$argument) }
    $raw = & npx @command
    if ($LASTEXITCODE -ne 0) { throw "Inspector failed calling $tool" }
    $reply = ($raw -join "`n") | ConvertFrom-Json
    if (-not $reply.structuredContent) { throw "Inspector returned no structured result for $tool" }
    return $reply.structuredContent
}

try {
$version = (& npx --yes '@modelcontextprotocol/inspector@2.20.0' --cli --version | Select-Object -Last 1).Trim()
$catalogue = Call-Inspector 'search_restaurants' @('limit=1')
if (-not $catalogue.ok -or $catalogue.data.total_count -lt 1) { throw 'Inspector search failed' }
$choice = $catalogue.data.items[0]
$restaurant = $choice.restaurant.id
$dish = $choice.dish.id
$menu = Call-Inspector 'get_menu' @("restaurant_id=$restaurant")
$initialCart = Call-Inspector 'view_cart'
if (-not $menu.ok -or $initialCart.data.items.Count -ne 0) { throw 'Inspector menu or read-only isolation failed' }
$added = Call-Inspector 'add_to_cart' @("dish_id=$dish",'quantity=1')
$changed = Call-Inspector 'add_to_cart' @('action=set',"dish_id=$dish",'quantity=1')
$preview = Call-Inspector 'preview_order'
if (-not $added.ok -or -not $changed.ok -or -not $preview.ok) { throw 'Inspector cart or preview failed' }
$confirmation = $preview.data.confirmation_id
$placed = Call-Inspector 'place_order' @("confirmation_id=$confirmation")
if ($placed.code -ne 'ORDER_PLACED') { throw "Inspector placement failed: $($placed.code)" }
$order = $placed.data.order_id
$tracked = Call-Inspector 'track_order' @("order_id=$order")
$cancelled = Call-Inspector 'cancel_order' @("order_id=$order")
if (-not $tracked.ok -or -not $cancelled.ok) { throw 'Inspector track or cancel failed' }
@{client="MCP Inspector CLI $version";transport='Streamable HTTP';tool_calls=8;
  restaurant_id=$restaurant;dish_id=$dish;order_id=$order;placement=$placed.code;
  tracking=$tracked.data.status;cancellation=$cancelled.data.status} | ConvertTo-Json -Compress
} finally {
    try { Invoke-RestMethod -Uri "$root/api/auth/logout" -Method Post -Headers @{Authorization="Bearer $bearer"} | Out-Null } catch {}
    Remove-Item -LiteralPath $sessionFile -ErrorAction SilentlyContinue
}
