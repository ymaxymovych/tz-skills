param([switch]$OneWay, [switch]$DryRun)
$ErrorActionPreference = 'Stop'

# Лише теки <акаунт>\<організація> з ідентифікатором: службові (plugin-cache, skills-plugin, *-BACKUP) пропускаються.
$uuid = '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
function Get-Peers($root, $store) {
    $path = Join-Path $root $store
    if (!(Test-Path -LiteralPath $path -PathType Container) -or (Get-Item -LiteralPath $path).LinkType) { return }
    Get-ChildItem -LiteralPath $path -Directory |
        Where-Object { $_.Name -match $uuid -and !$_.LinkType } |
        ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -Directory } |
        Where-Object { $_.Name -match $uuid -and !$_.LinkType }
}

$base = "$env:APPDATA\Claude"
$mode = if ($OneWay) { 'OneWay' } else { 'All' }
$copied = $failed = $planned = 0
$cut = (Get-Date).AddSeconds(-10)
$found = $false
if (Get-Process -Name claude -ErrorAction SilentlyContinue) {
    Write-Warning 'перезапустіть Claude Desktop, щоб побачити чати'
}
try {
    if ($OneWay) {
        $config = "$base\config.json"
        try {
            $active = (Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json).lastKnownAccountUuid
            if ([string]::IsNullOrWhiteSpace($active)) { throw 'UUID відсутній' }
        } catch {
            throw "Не вдалося прочитати lastKnownAccountUuid з $config. Увійдіть у потрібний акаунт у Claude Desktop і повторіть -OneWay."
        }
    }
    $roots = @(Get-Item -Path $base, "$env:LOCALAPPDATA\Packages\Claude_*\LocalCache\Roaming\Claude" -ErrorAction SilentlyContinue |
        Where-Object { $_.PSIsContainer -and !$_.LinkType })
    foreach ($store in 'claude-code-sessions', 'local-agent-mode-sessions') {
        $peers = @(foreach ($root in $roots) { Get-Peers $root.FullName $store })
        Write-Output "$store peers=$($peers.Count)"
        if ($peers.Count -lt 2) { continue }
        $found = $true
        $targets = @($peers | Where-Object { !$OneWay -or $_.Parent.Name -eq $active })
        if (!$targets.Count) { Write-Warning "У $store немає теки активного акаунта"; continue }

        $newest = @{}
        foreach ($peer in $peers) {
            foreach ($file in Get-ChildItem -LiteralPath $peer.FullName -File -Filter 'local_*.json') {
                if ($file.LinkType -or $file.Name -notlike 'local_*.json' -or $file.LastWriteTime -gt $cut) { continue }
                $old = $newest[$file.Name]
                if (!$old -or $file.LastWriteTime -gt $old.LastWriteTime) { $newest[$file.Name] = $file }
            }
        }
        foreach ($target in $targets) {
            $count = 0
            foreach ($src in $newest.Values) {
                $dst = Join-Path $target.FullName $src.Name
                try {
                    if (Test-Path -LiteralPath $dst) {
                        $have = Get-Item -LiteralPath $dst -Force
                        if ($have.LinkType -or $have.PSIsContainer -or $have.LastWriteTime -ge $src.LastWriteTime) { continue }
                    }
                    $json = Get-Content -LiteralPath $src.FullName -Raw -Encoding UTF8
                    if ([string]::IsNullOrWhiteSpace($json)) { continue }
                    try { $null = ConvertFrom-Json -InputObject $json } catch { continue }
                    $count++
                    $planned++
                    if (!$DryRun) {
                        Copy-Item -LiteralPath $src.FullName -Destination $dst -Force
                        $copied++
                    }
                } catch {
                    $failed++
                    Write-Warning "$dst — $($_.Exception.Message)"
                }
            }
            Write-Output "$($target.FullName) planned=$count"
        }
    }
    if (!$found) { Write-Output 'нема що зводити: увійдіть хоча б у два акаунти в Claude Desktop' }
} catch {
    $failed++
    Write-Error $_ -ErrorAction Continue
}

$summary = "$(Get-Date -Format s) mode=$mode planned=$planned copied=$copied errors=$failed"
if ($DryRun) { Write-Output "DryRun $summary" }
else {
    Write-Output $summary
    $dir = "$env:LOCALAPPDATA\chat-list-sync"
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    Add-Content -LiteralPath "$dir\sync.log" -Value $summary -Encoding UTF8
}
if ($failed) { exit 1 }
exit 0
