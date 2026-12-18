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

function Get-ProjDir($cwd) { ($cwd -replace '^([A-Za-z]):', '$1-') -replace '[\\/:. ]', '-' }

$base = "$env:APPDATA\Claude"
$statusDir = "$env:LOCALAPPDATA\chat-list-sync"
$utf8NoBom = New-Object Text.UTF8Encoding($false)
$tasksAdded = $tasksIntent = $linked = $restored = 0
$codePeers = $codeTargets = @()
$copies = @{}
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
        $targets = @($peers | Where-Object { !$OneWay -or $_.Parent.Name -eq $active })
        if ($store -eq 'claude-code-sessions') {
            $codePeers = $peers
            $codeTargets = $targets
        }
        if ($peers.Count -lt 2) { continue }
        $found = $true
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
                    if ($store -eq 'claude-code-sessions') { $copies[$dst] = $src.FullName }
                } catch {
                    $failed++
                    Write-Warning "$dst — $($_.Exception.Message)"
                }
            }
            Write-Output "$($target.FullName) planned=$count"
        }
    }
    # Реєстри лише з тих самих UUID-тек Code, що й картки.
    $files = @(foreach ($peer in $codePeers) {
      Get-ChildItem -LiteralPath $peer.FullName -File -Filter 'scheduled-tasks.json' |
        Where-Object { !$_.LinkType -and $_.Name -eq 'scheduled-tasks.json' }
    })
    # Тека нового акаунта може ще не мати реєстру: тоді кладемо туди найсвіжіший цілий файл
    # (у ньому є службові позначки застосунку, тому не складаємо його з нуля).
    $newestReg = $files | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($newestReg) {
        foreach ($peer in $codeTargets) {
            $reg = Join-Path $peer.FullName 'scheduled-tasks.json'
            if (Test-Path -LiteralPath $reg) { continue }
            try { $n = @((Get-Content -LiteralPath $newestReg.FullName -Raw -Encoding utf8 | ConvertFrom-Json -EA Stop).scheduledTasks).Count } catch { continue }
            if (!$DryRun) { Copy-Item -LiteralPath $newestReg.FullName -Destination $reg -EA Stop }
            $tasksAdded += $n
            Write-Output "$reg — новий реєстр задач ($n)"
        }
        if (!$DryRun) {
            $files = @(foreach ($peer in $codePeers) {
              Get-ChildItem -LiteralPath $peer.FullName -File -Filter 'scheduled-tasks.json' | Where-Object { !$_.LinkType }
            })
        }
    }
    $best = @{}; $bestTime = @{}
    foreach ($f in $files) {
      try { $d = Get-Content -LiteralPath $f.FullName -Raw -Encoding utf8 | ConvertFrom-Json -EA Stop } catch { continue }
      foreach ($t in @($d.scheduledTasks)) {
        if (-not $t.id) { continue }
        if (-not $best.ContainsKey($t.id) -or $f.LastWriteTime -gt $bestTime[$t.id]) {
          $best[$t.id] = $t; $bestTime[$t.id] = $f.LastWriteTime
        }
      }
    }
    foreach ($f in $files) {
      if ($OneWay -and $f.Directory.Parent.Name -ne $active) { continue }
      if ($f.LastWriteTime -gt (Get-Date).AddSeconds(-15)) { continue }
      try { $d = Get-Content -LiteralPath $f.FullName -Raw -Encoding utf8 | ConvertFrom-Json -EA Stop } catch { continue }
      $have = @{}; foreach ($t in @($d.scheduledTasks)) { if ($t.id) { $have[$t.id] = $true } }
      $missing = @($best.Keys | Where-Object { -not $have.ContainsKey($_) })
      # Змінюємо лише намір, службові поля останнього запуску лишаємо.
      $intent = @('enabled', 'cronExpression', 'fireAt')
      $updated = @()
      foreach ($t in @($d.scheduledTasks)) {
        if (-not $t.id -or -not $best.ContainsKey($t.id)) { continue }
        $b = $best[$t.id]
        foreach ($k in $intent) {
          $bv = $b.PSObject.Properties[$k]; $tv = $t.PSObject.Properties[$k]
          $bval = if ($bv) { $bv.Value } else { $null }; $tval = if ($tv) { $tv.Value } else { $null }
          if ("$bval" -ne "$tval") {
            if ($tv) { $t.$k = $bval } elseif ($null -ne $bval) { $t | Add-Member -NotePropertyName $k -NotePropertyValue $bval }
            $updated += "$($t.id).$k"
          }
        }
      }
      if ($missing.Count -eq 0 -and $updated.Count -eq 0) { continue }
      if (!$DryRun) {
        $list = [System.Collections.ArrayList]@(); foreach ($t in @($d.scheduledTasks)) { [void]$list.Add($t) }
        foreach ($id in $missing) { [void]$list.Add($best[$id]) }
        $d.scheduledTasks = $list.ToArray()
        $tmp = "$($f.FullName).tmp"
        [IO.File]::WriteAllText($tmp, ($d | ConvertTo-Json -Depth 25 -Compress), $utf8NoBom)
        $null = Get-Content -LiteralPath $tmp -Raw -Encoding UTF8 | ConvertFrom-Json -EA Stop
        Move-Item -LiteralPath $tmp -Destination $f.FullName -Force
      }
      $tasksAdded += $missing.Count
      $tasksIntent += $updated.Count
    }

    if ($codeTargets.Count) {
        $ledgerFile = "$statusDir\links.json"
        $ledger = @{}
        if (Test-Path -LiteralPath $ledgerFile) {
            (Get-Content -LiteralPath $ledgerFile -Raw -Encoding UTF8 | ConvertFrom-Json).PSObject.Properties |
                ForEach-Object { $ledger[$_.Name] = $_.Value }
        }
        $projRoot = "$env:USERPROFILE\.claude\projects"
        $tx = @{}
        Get-ChildItem -LiteralPath $projRoot -Recurse -File -Filter '*.jsonl' -EA SilentlyContinue |
            ForEach-Object { $tx[$_.BaseName] = $_.FullName }

        # У плані читаємо майбутню картку з джерела, навіть якщо ціль ще порожня.
        $seenCard = @{}
        $destinations = @{}
        foreach ($peer in $codeTargets) {
            foreach ($f in Get-ChildItem -LiteralPath $peer.FullName -File -Filter 'local_*.json') {
                if (!$f.LinkType -and $f.LastWriteTime -le $cut) { $destinations[$f.FullName] = $f.FullName }
            }
        }
        foreach ($p in $copies.Keys) { $destinations[$p] = $copies[$p] }
        $dirty = $false
        $plannedLinks = @{}
        foreach ($p in $destinations.Keys) {
            $name = [IO.Path]::GetFileName($p)
            $raw = [IO.File]::ReadAllText($destinations[$p])
            try { $j = $raw | ConvertFrom-Json -EA Stop } catch { continue }
            if (!$j.cwd) { continue }
            $cli = $j.cliSessionId
            if (!$cli -and $ledger[$name] -and $tx[$ledger[$name]] -and $raw -notmatch '"cliSessionId"') {
                $cli = $ledger[$name]
                $new = $raw.Insert(1, '"cliSessionId":"' + $cli + '",')
                try { $null = $new | ConvertFrom-Json -EA Stop } catch { continue }
                if (!$DryRun) { [IO.File]::WriteAllText($p, $new, $utf8NoBom) }
                $restored++
            }
            if (!$cli -or $seenCard[$name]) { continue }
            $seenCard[$name] = $cli
            if ($ledger[$name] -ne $cli) { $ledger[$name] = $cli; $dirty = $true }
            $src = $tx[$cli]
            if (!$src) { continue }
            $dir = Join-Path $projRoot (Get-ProjDir $j.cwd)
            $dst = Join-Path $dir "$cli.jsonl"
            if ($src -eq $dst -or $plannedLinks[$dst] -or (Test-Path -LiteralPath $dst)) { continue }
            if (!$DryRun) {
                if (!(Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
                try { New-Item -ItemType HardLink -Path $dst -Target $src -EA Stop | Out-Null }
                catch { Copy-Item -LiteralPath $src -Destination $dst -EA Stop }
            }
            $plannedLinks[$dst] = $true
            $linked++
        }
        if ($dirty -and !$DryRun) {
            New-Item -ItemType Directory -Path $statusDir -Force | Out-Null
            [IO.File]::WriteAllText($ledgerFile, ($ledger | ConvertTo-Json -Compress), $utf8NoBom)
        }
    }
    if (!$found) { Write-Output 'Щоб звести списки, увійдіть хоча б у два акаунти в Claude Desktop' }
} catch {
    $failed++
    Write-Error $_ -ErrorAction Continue
}

$summary = "$(Get-Date -Format s) mode=$mode planned=$planned copied=$copied tasks-added=$tasksAdded tasks-intent=$tasksIntent links=$linked restored=$restored errors=$failed"
if ($DryRun) { Write-Output "DryRun $summary" }
else {
    Write-Output $summary
    try {
        New-Item -ItemType Directory -Path $statusDir -Force | Out-Null
        Add-Content -LiteralPath "$statusDir\sync.log" -Value $summary -Encoding UTF8
    } catch { Write-Warning $_.Exception.Message; exit 1 }
}
if ($failed) { exit 1 }
exit 0
