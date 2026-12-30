# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

# Read-only check of a clone tree laid out as <Root>\<host>\<owner>\<repo>, where the
# path of every repository is derived from its origin URL (e.g. git@github.com:o/r.git
# -> <Root>\github.com\o\r). Nothing in the repositories is written: no fetch, no index
# refresh, no credential prompts. The only file written is the Markdown report.
#
# Levels:
#   error    wrong path, no origin, origin not a hosted URL, git refuses the repository,
#            remote not reachable (-Online) unless listed as archived
#   warning  work that exists only on this machine: uncommitted or untracked files, stash
#            entries, commits on no remote (branches without upstream, ahead of upstream,
#            upstream gone, detached HEAD, diverged); path differs in case only; files or
#            folders outside a repository inside a host folder; a repository of
#            -GitHubOwner that has no clone here; and for repositories of -InSyncOwner
#            everything of the next level that differs from the remote
#   info     behind the remote (pull/fetch needed), archived repositories, branches or a
#            detached HEAD whose commits are all on a remote; -Online: tags that differ from
#            origin or are not there, remote-tracking branches whose branch was deleted
#
# Usage: Test-RepoLayout.ps1 [-Root <folder>] [-Hosts github.com,gitlab.com,gist.github.com] [-Online]
#                            [-GitHubOwner <owner>[,<owner>]]
#                            [-InSyncOwner <owner>[,<owner>] [-BehindAllowed <path>[,<path>]]]
#                            [-Report <file.md> | -NoReport] [-ArchivedList <file>]
# Exit code: 0 no warnings or errors, 1 warnings, 2 errors.

[CmdletBinding()]
param(
    # Folder that holds the host folders (github.com, gitlab.com, ...).
    [string]$Root = (Get-Location).Path,
    # Host folders below $Root that are checked; every other folder is only scanned for
    # repositories that are not in a host folder yet.
    [string[]]$Hosts = @('github.com', 'gitlab.com', 'gist.github.com'),
    # Also compare every branch with its remote via git ls-remote (network, read-only).
    [switch]$Online,
    # Folders deeper than this below a host folder are reported instead of searched.
    [int]$MaxDepth = 5,
    # -Online: how many git ls-remote run at the same time.
    [int]$Parallel = 8,
    # -Online: seconds after which a git ls-remote is stopped (that remote is then
    # reported as not compared). A huge repository can take a minute on GitHub's side.
    [int]$RemoteTimeout = 30,
    # Markdown report; default <Root>\check-repos.out.md.
    [string]$Report,
    # Write no Markdown report (console only).
    [switch]$NoReport,
    # Repositories kept on purpose although their remote is gone (one path relative to
    # $Root per line, # starts a comment); default <Root>\check-repos.archived.txt.
    [string]$ArchivedList,
    # E-mail addresses of your own commits, in addition to user.email (global and of
    # each repository); used to find own commits that only the reflog still knows.
    [string[]]$MyEmails = @(),
    # GitHub users or organizations whose repositories must all be cloned here, at
    # <Root>\github.com\<owner>\<repo>; listed with gh (read-only). Private repositories
    # are included as far as gh may see them.
    [string[]]$GitHubOwner = @(),
    # Owners (the folder below the host) whose clones must equal the remote: behind it, left-over
    # branches, a detached HEAD, moved tags and stale remote-tracking branches are warnings there.
    [string[]]$InSyncOwner = @(),
    # Repositories of -InSyncOwner that may be behind (paths relative to $Root), e.g. because a
    # bot commits to them every day.
    [string[]]$BehindAllowed = @()
)

$Root = (Resolve-Path -LiteralPath $Root).Path.TrimEnd('\')
$BehindAllowed = @($BehindAllowed | ForEach-Object { $_.Replace('/', '\').Trim('\') })
if (-not $Report)   { $Report = Join-Path $Root 'check-repos.out.md' }
if ($NoReport)      { $Report = $null }
if (-not $PSBoundParameters.ContainsKey('ArchivedList')) { $ArchivedList = Join-Path $Root 'check-repos.archived.txt' }

# Never prompt for credentials or SSH passphrases; fail instead.
$env:GIT_TERMINAL_PROMPT = '0'
if (-not $env:GIT_SSH_COMMAND -and -not $env:GIT_SSH) { $env:GIT_SSH_COMMAND = 'ssh -o BatchMode=yes' }

function Invoke-Git([string]$Dir, [string[]]$GitArgs) {
    $out = & git --no-optional-locks -C $Dir @GitArgs 2>&1
    [pscustomobject]@{ Code = $LASTEXITCODE; Out = @($out | ForEach-Object { "$_" }) }
}

# Adds commit = @{ Paths; Change } to $Into for every commit of 'git log $LogArgs' that changes
# something (merges and empty commits do not). Paths: the changed paths. Change: these with modes and
# blob ids before and after. Only trees are read, no file contents.
function Add-Changes([hashtable]$Into, [string]$Dir, [string[]]$LogArgs) {
    $sha = $null
    $paths = New-Object System.Collections.Generic.List[string]
    $change = New-Object System.Collections.Generic.List[string]
    foreach ($l in @(& git --no-optional-locks -C $Dir log @LogArgs --raw --no-abbrev --no-renames '--format=%H' 2>$null) + 'end') {
        if ($l[0] -eq ':') { $change.Add($l); $paths.Add($l.Substring($l.IndexOf("`t") + 1)) }
        elseif ($l) {
            if ($paths.Count) { $Into[$sha] = @{ Paths = $paths -join "`n"; Change = $change -join "`n" } }
            $sha = $l; $paths.Clear(); $change.Clear()
        }
    }
}

# commit -> patch-id; via cmd, because a PowerShell pipe between two git calls would alter the bytes
function Get-PatchIds([string]$Dir, [string[]]$Shas) {
    $ids = @{}
    for ($k = 0; $k -lt $Shas.Count; $k += 100) {
        $part = $Shas[$k..([Math]::Min($k + 99, $Shas.Count - 1))] -join ' '
        foreach ($l in @(cmd /c "git -C `"$Dir`" log --no-walk -p --format=`"commit %H`" $part | git patch-id --stable" 2>$null)) {
            $a = $l -split ' '
            if ($a.Count -eq 2) { $ids[$a[1]] = $a[0] }
        }
    }
    return $ids
}

# 'git@host:a/b.git', 'ssh://git@host/a/b.git', 'https://host/a/b' -> 'host\a\b'; $null if not hosted.
function ConvertTo-RepoPath([string]$Url) {
    $h = $null; $p = $null
    if ($Url -match '^[A-Za-z][A-Za-z0-9+.-]*://(?:[^@/]+@)?([^/:]+)(?::\d+)?/(.+)$') { $h = $Matches[1]; $p = $Matches[2] }
    elseif ($Url -match '^(?:[^@/\\]+@)?([^:/\\]+\.[^:/\\]+):(?!//)(.+)$') { $h = $Matches[1]; $p = $Matches[2] }
    else { return $null }
    $p = $p.TrimEnd('/') -replace '\.git$', ''
    return ($h + '/' + $p) -replace '/', '\'
}

# Categories: layout, access, remote, local, archived, outdated, tracking, outside
$findings = New-Object System.Collections.Generic.List[object]
function Add-Finding([string]$Level, [string]$Category, [string]$Path, [string]$Text) {
    $findings.Add([pscustomobject]@{ Level = $Level; Category = $Category; Path = $Path; Text = $Text })
}

# 'a, b, c, ...' without the prefix
function Get-Examples([string[]]$Refs, [string]$Prefix) {
    (@($Refs | Select-Object -First 3 | ForEach-Object { $_.Substring($Prefix.Length) }) -join ', ') + $(if ($Refs.Count -gt 3) { ', ...' })
}

# --- archived list -------------------------------------------------------------------------
$archived = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
if ($ArchivedList -and (Test-Path -LiteralPath $ArchivedList)) {
    foreach ($l in Get-Content -LiteralPath $ArchivedList -Encoding UTF8) {
        $l = $l.Trim()
        if (-not $l -or $l.StartsWith('#')) { continue }
        if ([IO.Path]::IsPathRooted($l)) { $l = $l.Substring($Root.Length) }
        [void]$archived.Add($l.Replace('/', '\').Trim('\'))
    }
}

# --- discover repositories in the host folders (stop descending at the first .git) -----
$repos = New-Object System.Collections.Generic.List[string]
function Find-Repos([string]$Dir, [int]$Depth) {
    if (Test-Path -LiteralPath (Join-Path $Dir '.git')) { $repos.Add($Dir); return $true }
    $rel = $Dir.Substring($Root.Length + 1)
    if ($Depth -gt $MaxDepth) { Add-Finding 'warning' 'outside' $rel "deeper than $MaxDepth levels - not searched"; return $false }
    $found = $false
    foreach ($e in Get-ChildItem -LiteralPath $Dir -Force -ErrorAction SilentlyContinue) {
        $erel = $e.FullName.Substring($Root.Length + 1)
        if (-not $e.PSIsContainer) { Add-Finding 'warning' 'outside' $erel 'file outside a repository'; continue }
        if ($e.Attributes -band [IO.FileAttributes]::ReparsePoint) { Add-Finding 'warning' 'outside' $erel 'junction/symlink - not followed'; continue }
        if (Find-Repos $e.FullName ($Depth + 1)) { $found = $true }
    }
    if (-not $found -and $Depth -gt 0) { Add-Finding 'warning' 'outside' $rel 'folder without a repository' }
    return $found
}
$checkedHosts = @()
foreach ($h in $Hosts) {
    $hd = Join-Path $Root $h
    if (Test-Path -LiteralPath $hd) { $checkedHosts += $h; [void](Find-Repos $hd 0) }
}

# --- repositories that are not in a host folder yet ------------------------------------
function Find-OtherRepos([string]$Dir, [int]$Depth) {
    foreach ($sub in Get-ChildItem -LiteralPath $Dir -Directory -ErrorAction SilentlyContinue) {
        if ($sub.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        if (Test-Path -LiteralPath (Join-Path $sub.FullName '.git')) { $sub.FullName }
        elseif ($Depth -lt 4) { Find-OtherRepos $sub.FullName ($Depth + 1) }
    }
}
$others = @()
foreach ($top in Get-ChildItem -LiteralPath $Root -Directory -ErrorAction SilentlyContinue | Sort-Object Name) {
    if ($Hosts -contains $top.Name) { continue }
    $list = @()
    if (Test-Path -LiteralPath (Join-Path $top.FullName '.git')) { $list = @($top.FullName) }
    else { $list = @(Find-OtherRepos $top.FullName 1) }
    $others += [pscustomobject]@{ Name = $top.Name; Repos = $list }
}

# --- -Online: git ls-remote for all repositories up front, $Parallel at a time -------------
# Queried are origin and every remote a branch tracks (the same as the checks below use).
$lsResults = @{}
if ($Online) {
    $queue = New-Object System.Collections.Generic.Queue[object]
    foreach ($dir in $repos) {
        $rms = @(@('origin') + @(& git -C $dir for-each-ref --format='%(upstream:remotename)' refs/heads/ 2>$null) | Where-Object { $_ } | Sort-Object -Unique)
        foreach ($rm in $rms) { $queue.Enqueue(@($dir, $rm)) }
    }
    $running = New-Object System.Collections.Generic.List[object]
    while ($queue.Count -or $running.Count) {
        while ($queue.Count -and $running.Count -lt $Parallel) {
            $dir, $rm = $queue.Dequeue()
            # GitHub answers ls-remote for huge repositories (torvalds/linux) over HTTPS in
            # 40-110 s, over SSH in ~1.5 s: ask the same repository over SSH. If that fails
            # (no SSH key), the check below retries with the remote itself.
            $target = $rm
            $u = & git -C $dir config --get "remote.$rm.url" 2>$null
            if ($u -match '^https://github\.com/(.+)$') { $target = "git@github.com:$($Matches[1])" }
            $psi = New-Object System.Diagnostics.ProcessStartInfo 'git', "-C `"$dir`" ls-remote --heads --tags $target"
            $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
            $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
            $p = [System.Diagnostics.Process]::Start($psi)
            $running.Add([pscustomobject]@{ Key = "$dir|$rm"; P = $p; Start = Get-Date; Out = $p.StandardOutput.ReadToEndAsync(); Err = $p.StandardError.ReadToEndAsync() })
        }
        foreach ($j in @($running | Where-Object { -not $_.P.HasExited -and ((Get-Date) - $_.Start).TotalSeconds -gt $RemoteTimeout })) {
            # Stop git together with the ssh / git-remote-https it started.
            & taskkill.exe /T /F /PID $j.P.Id 2>&1 | Out-Null
            $lsResults[$j.Key] = [pscustomobject]@{ Code = -1; Out = @("no answer within $RemoteTimeout s") }
            [void]$running.Remove($j)
        }
        foreach ($j in @($running | Where-Object { $_.P.HasExited })) {
            $j.P.WaitForExit()
            $lines = @(($j.Out.Result + "`n" + $j.Err.Result) -split "`r?`n" | Where-Object { $_ })
            $lsResults[$j.Key] = [pscustomobject]@{ Code = $j.P.ExitCode; Out = $lines }
            [void]$running.Remove($j)
        }
        Start-Sleep -Milliseconds 50
    }
}

# --- check each repository --------------------------------------------------------------
$records = New-Object System.Collections.Generic.List[object]
$i = 0
foreach ($dir in $repos) {
    $i++
    $rel = $dir.Substring($Root.Length + 1)
    Write-Progress -Activity 'Checking repositories' -Status $rel -PercentComplete (100 * $i / $repos.Count)
    $rec = [pscustomobject]@{ Path = $rel; Head = ''; Last = ''; Remotes = ''; Archived = $archived.Contains($rel) }
    $records.Add($rec)
    $syncLevel = if ($InSyncOwner -contains ($rel -split '\\')[1]) { 'warning' } else { 'info' }
    $mayBeBehind = $BehindAllowed -contains $rel

    $r = Invoke-Git $dir @('rev-parse', '--git-dir')
    if ($r.Code -ne 0) { Add-Finding 'error' 'access' $rel ('git refuses the repository: ' + ($r.Out | Select-Object -First 1)); continue }

    if ($rec.Archived) { Add-Finding 'info' 'archived' $rel "archived (listed in $(Split-Path $ArchivedList -Leaf)): the remote is gone, this clone is the only copy" }

    # path vs. origin URL
    $url = (Invoke-Git $dir @('config', '--get', 'remote.origin.url')).Out | Select-Object -First 1
    if (-not $url) { Add-Finding 'error' 'layout' $rel 'no remote origin' }
    else {
        $expected = ConvertTo-RepoPath $url
        if (-not $expected) { Add-Finding 'error' 'layout' $rel "origin is not a hosted URL: $url" }
        elseif ($rel -cne $expected) {
            if ($rel -ieq $expected) { Add-Finding 'warning' 'layout' $rel "case differs from origin: $expected" }
            else { Add-Finding 'error' 'layout' $rel "wrong path, origin says: $expected" }
        }
    }

    # overview data
    $rec.Last = (Invoke-Git $dir @('log', '-1', '--format=%cs')).Out | Select-Object -First 1
    $rec.Remotes = (@((Invoke-Git $dir @('remote')).Out | Where-Object { $_ -and $_ -ne 'origin' }) | ForEach-Object {
        $u = (Invoke-Git $dir @('remote', 'get-url', $_)).Out | Select-Object -First 1
        $p = ConvertTo-RepoPath $u
        "$_ = " + $(if ($p) { $p -replace '\\', '/' } else { $u })
    }) -join ', '

    # working tree
    $st = (Invoke-Git $dir @('status', '--porcelain')).Out | Where-Object { $_ }
    $untracked = @($st | Where-Object { $_ -like '`?`? *' }).Count
    $changed = @($st).Count - $untracked
    if ($changed)   { Add-Finding 'warning' 'local' $rel "$changed changed file(s) not committed" }
    if ($untracked) { Add-Finding 'warning' 'local' $rel "$untracked untracked file(s)/folder(s)" }

    $stash = @((Invoke-Git $dir @('stash', 'list')).Out | Where-Object { $_ }).Count
    if ($stash) { Add-Finding 'warning' 'local' $rel "$stash stash entr$(if ($stash -eq 1) { 'y' } else { 'ies' })" }

    # Own commits that only the reflog still knows (left behind on a detached HEAD, or old
    # versions from rebase/amend) and whose change is in none of your commits on a branch,
    # tag or remote (compared by patch-id). A git gc deletes them after 30 days.
    $orph = @((Invoke-Git $dir @('rev-list', '--reflog', '--not', '--all')).Out | Where-Object { $_ -match '^[0-9a-f]{40}$' })
    $emails = @(@($MyEmails) + @(& git config --global user.email) + @(& git -C $dir config user.email) | Where-Object { $_ } | Sort-Object -Unique)
    if ($orph.Count -and $emails.Count) {
        $rx = ($emails | ForEach-Object { [regex]::Escape($_) }) -join '|'
        $own = @(for ($k = 0; $k -lt $orph.Count; $k += 100) {
            & git -C $dir log --no-walk --format='%H|%ae|%ce|%ct|%cs %s' @($orph[$k..([Math]::Min($k + 99, $orph.Count - 1))]) 2>$null
        }) | Where-Object { $f = $_ -split '\|', 5; $f[1] -match $rx -or $f[2] -match $rx }
        if ($own) {
            # Reading a year of diffs takes far too long in a repository with large generated files. But
            # commits with the same patch-id change the same paths, and those that also have the same blobs
            # before and after are the same change. So lists of paths and blob ids are compared first, and
            # only what they leave open is read as a diff.
            $ownShas = @($own | ForEach-Object { ($_ -split '\|')[0] })
            $lost = @{}
            for ($k = 0; $k -lt $ownShas.Count; $k += 100) {
                Add-Changes $lost $dir (@('--no-walk') + @($ownShas[$k..([Math]::Min($k + 99, $ownShas.Count - 1))]))
            }
            # your reachable commits from a year before the oldest one on (rewritten commits keep their author)
            $since = (@($own | ForEach-Object { [long](($_ -split '\|')[3]) }) | Measure-Object -Minimum).Minimum - 365 * 86400
            $kept = @{}
            Add-Changes $kept $dir (@('--all', "--since=@$since") + @($emails | ForEach-Object { "--author=$_" }))
            $keptChange = New-Object System.Collections.Hashtable ([StringComparer]::Ordinal)   # names may differ in case only
            $keptPaths = @{}
            foreach ($c in $kept.Values) { $keptChange[$c.Change] = 1; $keptPaths[$c.Paths] = 1 }
            $lostShas = @($ownShas | Where-Object { $lost.ContainsKey($_) -and -not $keptChange.ContainsKey($lost[$_].Change) })
            $open = @($lostShas | Where-Object { $keptPaths.ContainsKey($lost[$_].Paths) })
            $openPaths = @{}; foreach ($sha in $open) { $openPaths[$lost[$sha].Paths] = 1 }
            $pidOf = Get-PatchIds $dir $open
            $known = @{}
            foreach ($v in (Get-PatchIds $dir @($kept.Keys | Where-Object { $openPaths.ContainsKey($kept[$_].Paths) })).Values) { $known[$v] = 1 }
            $unique = @($own | Where-Object {
                $sha = ($_ -split '\|')[0]
                $lostShas -contains $sha -and ($open -notcontains $sha -or ($pidOf.ContainsKey($sha) -and -not $known.ContainsKey($pidOf[$sha])))
            })
            if ($unique) {
                $ex = ($unique | Select-Object -First 3 | ForEach-Object { $f = $_ -split '\|', 5; $f[0].Substring(0, 10) + ' ' + $f[4] }) -join '; '
                Add-Finding 'warning' 'local' $rel "$($unique.Count) own commit(s) only in the reflog, their change is on no branch - a git gc can delete them after 30 days (keep with: git branch rescue/<name> <commit>). E.g.: $ex"
            }
        }
    }

    # HEAD
    $sym = Invoke-Git $dir @('symbolic-ref', '-q', '--short', 'HEAD')
    if ($sym.Code -eq 0) { $rec.Head = $sym.Out | Select-Object -First 1 }
    else {
        $desc = (Invoke-Git $dir @('describe', '--tags', '--exact-match', 'HEAD'))
        $short = (Invoke-Git $dir @('rev-parse', '--short', 'HEAD')).Out | Select-Object -First 1
        $rec.Head = 'detached at ' + $(if ($desc.Code -eq 0) { 'tag ' + ($desc.Out | Select-Object -First 1) } else { $short })
        $n = [int]((Invoke-Git $dir @('rev-list', '--count', 'HEAD', '--not', '--remotes', '--branches')).Out | Select-Object -First 1)
        if ($n) { Add-Finding 'warning' 'local' $rel "$($rec.Head) with $n commit(s) on no remote or branch" }
        else    { Add-Finding $syncLevel 'tracking' $rel "$($rec.Head), the commit is on a remote" }
    }

    # branches (state of the last fetch)
    $branches = (Invoke-Git $dir @('for-each-ref', '--format=%(refname:short)|%(upstream:short)|%(upstream:track)|%(upstream:remotename)|%(upstream:remoteref)|%(objectname)', 'refs/heads/')).Out | Where-Object { $_ }
    foreach ($line in $branches) {
        $name, $up, $track, $upRemote, $upRef, $sha = $line -split '\|', 6
        if (-not $up -or $track -eq '[gone]') {
            $n = [int]((Invoke-Git $dir @('rev-list', '--count', $sha, '--not', '--remotes')).Out | Select-Object -First 1)
            $what = if ($up) { "upstream $up was deleted on the remote" } else { 'no upstream' }
            if ($n) { Add-Finding 'warning' 'local' $rel "branch ${name}: $what, $n commit(s) on no remote" }
            else    { Add-Finding $syncLevel 'tracking' $rel "branch ${name}: $what, all commits are on a remote" }
            continue
        }
        # a branch of a fork that tracks the original is expected to fall behind it
        $behindLevel = if ($upRemote -eq 'origin' -and -not $mayBeBehind) { $syncLevel } else { 'info' }
        if ($track -match 'ahead (\d+)')  { Add-Finding 'warning' 'local' $rel "branch ${name}: $($Matches[1]) commit(s) not pushed to $up" }
        if ($track -match 'behind (\d+)') { Add-Finding $behindLevel 'outdated' $rel "branch ${name}: $($Matches[1]) commit(s) behind $up" }
    }

    # remote comparison (read-only)
    if ($Online -and $url) {
        $remotes = @(@('origin') + @($branches | ForEach-Object { ($_ -split '\|')[3] }) | Where-Object { $_ } | Sort-Object -Unique)
        $lsCache = @{}
        foreach ($rm in $remotes) {
            $ls = $lsResults["$dir|$rm"]
            if (-not $ls) { $ls = Invoke-Git $dir @('ls-remote', '--heads', '--tags', $rm) }
            elseif ($ls.Code -gt 0) { $retry = Invoke-Git $dir @('ls-remote', '--heads', '--tags', $rm); if ($retry.Code -eq 0) { $ls = $retry } }
            if ($ls.Code -eq -1) { Add-Finding 'info' 'tracking' $rel "remote $rm did not answer within $RemoteTimeout s - not compared (run again or raise -RemoteTimeout)"; continue }
            if ($ls.Code -ne 0) {
                if ($rec.Archived) { continue }
                # The first specific line (e.g. "ERROR: Repository unavailable due to DMCA takedown.");
                # the generic "Could not read from remote repository" trailer says nothing.
                $msg = $ls.Out | Where-Object { $_ -match 'ERROR|not found|unavailable|denied|fatal' -and $_ -notmatch 'Could not read from remote' } | Select-Object -First 1
                if (-not $msg) { $msg = $ls.Out | Select-Object -Last 1 }
                Add-Finding 'error' 'remote' $rel "remote $rm not reachable: $msg"; continue
            }
            if ($rec.Archived -and $rm -eq 'origin') { Add-Finding 'warning' 'layout' $rel "listed as archived, but origin is reachable" }
            $map = New-Object System.Collections.Hashtable ([StringComparer]::Ordinal)   # names may differ in case only
            foreach ($l in $ls.Out) { if ($l -match '^([0-9a-f]{40})\s+(\S+)$') { $map[$Matches[2]] = $Matches[1] } }
            $lsCache[$rm] = $map
        }
        foreach ($line in $branches) {
            $name, $up, $track, $upRemote, $upRef, $sha = $line -split '\|', 6
            if (-not $up -or $track -eq '[gone]' -or -not $lsCache.ContainsKey($upRemote)) { continue }
            $remoteSha = $lsCache[$upRemote][$upRef]
            if (-not $remoteSha) {
                $n = [int]((Invoke-Git $dir @('rev-list', '--count', $sha, '--not', '--remotes')).Out | Select-Object -First 1)
                if ($n) { Add-Finding 'warning' 'local' $rel "branch ${name}: $upRef no longer exists on $upRemote, $n commit(s) on no remote" }
                else    { Add-Finding $syncLevel 'tracking' $rel "branch ${name}: $upRef no longer exists on $upRemote, all commits are on a remote" }
                continue
            }
            if ($remoteSha -eq $sha) { continue }
            $behindLevel = if ($upRemote -eq 'origin' -and -not $mayBeBehind) { $syncLevel } else { 'info' }
            $have = (Invoke-Git $dir @('cat-file', '-e', "$remoteSha^{commit}")).Code -eq 0
            if (-not $have) { Add-Finding $behindLevel 'outdated' $rel "branch ${name}: $upRemote has new commits that are not fetched yet"; continue }
            $remoteInLocal = (Invoke-Git $dir @('merge-base', '--is-ancestor', $remoteSha, $sha)).Code -eq 0
            $localInRemote = (Invoke-Git $dir @('merge-base', '--is-ancestor', $sha, $remoteSha)).Code -eq 0
            if ($remoteInLocal)     { Add-Finding 'warning' 'local' $rel "branch ${name}: ahead of $upRemote (not pushed)" }
            elseif ($localInRemote) { Add-Finding $behindLevel 'outdated' $rel "branch ${name}: behind $upRemote" }
            else                    { Add-Finding 'warning' 'local' $rel "branch ${name}: diverged from $upRemote" }
        }

        # Remote-tracking branches that are gone on the remote. They also hide lost work: commits
        # that only they still hold count as "on a remote" above. Default refspec only.
        foreach ($rm in $lsCache.Keys) {
            $spec = @((Invoke-Git $dir @('config', '--get-all', "remote.$rm.fetch")).Out | Where-Object { $_ })
            if ($spec.Count -ne 1 -or $spec[0] -ne "+refs/heads/*:refs/remotes/$rm/*") { continue }
            $pre = "refs/remotes/$rm/"
            $stale = @((Invoke-Git $dir @('for-each-ref', '--format=%(refname)', $pre)).Out | Where-Object {
                $_.StartsWith($pre) -and $_ -ne "${pre}HEAD" -and -not $lsCache[$rm].ContainsKey('refs/heads/' + $_.Substring($pre.Length)) })
            if ($stale) { Add-Finding $syncLevel 'outdated' $rel "$($stale.Count) remote-tracking branch(es) no longer on ${rm}: $(Get-Examples $stale $pre) (git fetch --prune $rm)" }
        }

        # Tags: git fetch neither moves a tag that is already here nor deletes one.
        if ($lsCache.ContainsKey('origin')) {
            $moved = @(); $extra = @()
            foreach ($l in (Invoke-Git $dir @('for-each-ref', '--format=%(objectname) %(refname)', 'refs/tags/')).Out) {
                if ($l -notmatch '^([0-9a-f]{40}) (\S+)$') { continue }
                $there = $lsCache['origin'][$Matches[2]]
                if (-not $there) { $extra += $Matches[2] } elseif ($there -ne $Matches[1]) { $moved += $Matches[2] }
            }
            if ($moved) { Add-Finding $syncLevel 'outdated' $rel "$($moved.Count) tag(s) differ from origin: $(Get-Examples $moved 'refs/tags/') (git fetch origin `"+refs/tags/<tag>:refs/tags/<tag>`")" }
            if ($extra) {
                $what = "$($extra.Count) tag(s) not on origin: $(Get-Examples $extra 'refs/tags/')"
                if ($rec.Remotes) { Add-Finding 'info' 'tracking' $rel "$what - may come from another remote" }
                else { Add-Finding $syncLevel 'tracking' $rel $what }
            }
        }
    }
}
Write-Progress -Activity 'Checking repositories' -Completed

foreach ($a in $archived) {
    if (-not ($records | Where-Object { $_.Path -ieq $a })) { Add-Finding 'warning' 'layout' $a "listed in $(Split-Path $ArchivedList -Leaf), but no repository is there" }
}

# --- -GitHubOwner: every repository of these owners has a clone here ---------------------
# Compared by path, case-insensitive (a case difference is already reported above).
$ownerRepoCount = @{}
if ($GitHubOwner) {
    $cloned = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($rec in $records) { [void]$cloned.Add($rec.Path) }
    foreach ($o in $GitHubOwner) {
        $ownerPath = "github.com\$o"
        if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { Add-Finding 'error' 'remote' $ownerPath 'gh is not installed - repositories not listed'; continue }
        # A filter without double quotes: Windows PowerShell 5.1 drops them in native arguments.
        $out = @(& gh repo list $o --limit 10000 --json nameWithOwner,isArchived --jq '.[] | [.nameWithOwner, (.isArchived | tostring)] | @tsv' 2>&1 | ForEach-Object { "$_" })
        if ($LASTEXITCODE -ne 0) { Add-Finding 'error' 'remote' $ownerPath ('gh repo list failed: ' + ($out | Select-Object -First 1)); continue }
        $lines = @($out | Where-Object { $_ -match '^\S+/\S+\t(true|false)$' })
        $ownerRepoCount[$o] = $lines.Count
        foreach ($l in $lines) {
            $full, $isArch = $l -split "`t"
            $p = 'github.com\' + ($full -replace '/', '\')
            if ($cloned.Contains($p)) { continue }
            Add-Finding 'warning' 'missing' $p "on GitHub$(if ($isArch -eq 'true') { ' (archived)' }), but not cloned here"
        }
    }
}

# --- console --------------------------------------------------------------------------------
$label  = @{ error = 'ERROR'; warning = 'WARN'; info = 'INFO' }
$colors = @{ error = 'Red'; warning = 'Yellow'; info = 'DarkGray' }
$errCount  = @($findings | Where-Object Level -eq 'error').Count
$warnCount = @($findings | Where-Object Level -eq 'warning').Count
$modeText  = if ($Online) { 'online (git ls-remote)' } else { 'offline (state of the last fetch)' }

Write-Host ''
Write-Host "Root: $Root   Hosts: $($checkedHosts -join ', ')   Mode: $modeText" -ForegroundColor Cyan
foreach ($g in $findings | Group-Object Path | Sort-Object Name) {
    Write-Host $g.Name
    foreach ($f in $g.Group) { Write-Host ("   {0,-5} {1}" -f $label[$f.Level], $f.Text) -ForegroundColor $colors[$f.Level] }
}
$clean = @($records | Where-Object { $p = $_.Path; -not ($findings | Where-Object { $_.Path -eq $p -and $_.Level -ne 'info' }) }).Count
Write-Host ''
Write-Host ("{0} repositories, {1} without warnings. Errors: {2}  Warnings: {3}" -f $records.Count, $clean, $errCount, $warnCount) -ForegroundColor $(if ($errCount) { 'Red' } elseif ($warnCount) { 'Yellow' } else { 'Green' })

# --- Markdown report ----------------------------------------------------------------------
if ($Report) {
    $E = @{
        ok      = [char]::ConvertFromUtf32(0x2705)
        warning = [char]::ConvertFromUtf32(0x26A0) + [char]0xFE0F
        error   = [char]::ConvertFromUtf32(0x274C)
        info    = [char]::ConvertFromUtf32(0x2139) + [char]0xFE0F
    }
    function Cell([string]$s) { ($s -replace '\|', '\|') }
    function Rule([object[]]$items, [string]$level, [string]$okText) {
        $n = @($items | Select-Object -ExpandProperty Path -Unique).Count
        if ($n) { "$($E[$level]) $n repositor$(if ($n -eq 1) { 'y' } else { 'ies' })" } else { "$($E.ok) $okText" }
    }
    $worst = { param($p) $l = @($findings | Where-Object Path -eq $p | Select-Object -ExpandProperty Level)
        if ($l -contains 'error') { 'error' } elseif ($l -contains 'warning') { 'warning' } elseif ($l -contains 'info') { 'info' } else { 'ok' } }

    $script = Split-Path -Leaf $PSCommandPath
    $md = New-Object System.Collections.Generic.List[string]
    $md.Add('# OpenSource repository check'); $md.Add('')
    $md.Add("Generated $(Get-Date -Format 'yyyy-MM-dd HH:mm') on $env:COMPUTERNAME by ``$script`` (read-only check)."); $md.Add('')
    $md.Add('```')
    $md.Add("Path:      $Root")
    $md.Add("Hosts:     $($checkedHosts -join ', ')  (path = host\owner\repo from the origin URL)")
    $md.Add("Archived:  $($archived.Count) listed in $(Split-Path $ArchivedList -Leaf)")
    $md.Add("Mode:      $(if ($Online) { 'ONLINE - every branch compared with its remote (git ls-remote)' } else { 'OFFLINE - compared with the state of the last fetch' })")
    $md.Add('           nothing in the repositories is changed (no fetch, no index refresh)')
    $md.Add('```'); $md.Add('')
    $result = if ($errCount) { "$($E.error) errors" } elseif ($warnCount) { "$($E.warning) warnings" } else { "$($E.ok) ok" }
    $md.Add("**Result: $result** - $($records.Count) repositories, $clean without warnings, $errCount error(s), $warnCount warning(s)"); $md.Add('')

    $fLayout   = @($findings | Where-Object { $_.Category -eq 'layout' })
    $fAccess   = @($findings | Where-Object { $_.Category -eq 'access' })
    $fRemote   = @($findings | Where-Object { $_.Category -eq 'remote' })
    $fLocal    = @($findings | Where-Object { $_.Category -in 'local', 'archived' })
    $fOutdated = @($findings | Where-Object { $_.Category -eq 'outdated' })
    $fOutside  = @($findings | Where-Object { $_.Category -eq 'outside' })
    $fNotes    = @($findings | Where-Object { $_.Category -eq 'tracking' })
    $fMissing  = @($findings | Where-Object { $_.Category -eq 'missing' })
    $notInHost = @($others | ForEach-Object { $_.Repos }).Count

    $md.Add('## Checks'); $md.Add('')
    $md.Add('| Check | Result |'); $md.Add('|---|---|')
    $md.Add("| Path matches the origin URL | $(Rule $fLayout 'error' 'ok') |")
    $md.Add("| Git can open the repository | $(Rule $fAccess 'error' 'ok') |")
    $md.Add("| Remote reachable | $(if ($Online) { Rule $fRemote 'error' 'ok' } else { 'not checked (offline)' }) |")
    $md.Add("| Nothing exists only on this machine | $(Rule $fLocal 'warning' 'ok') |")
    $md.Add("| Up to date with the remote | $(if ($fOutdated) { Rule $fOutdated $(if ($fOutdated | Where-Object Level -eq 'warning') { 'warning' } else { 'info' }) '' } else { "$($E.ok) ok$(if (-not $Online) { ' (as of the last fetch)' })" }) |")
    $noteWarn = @($fNotes | Where-Object Level -eq 'warning')
    if ($InSyncOwner) { $md.Add("| No left-over branches or tags in the clones of $(Cell ($InSyncOwner -join ', ')) | $(Rule $noteWarn 'warning' 'ok') |") }
    $md.Add("| Host folders hold only repositories | $(if ($fOutside) { "$($E.warning) $($fOutside.Count) item(s)" } else { "$($E.ok) ok" }) |")
    $md.Add("| Repositories outside the host folders | $(if ($notInHost) { "$($E.info) $notInHost not migrated yet" } else { "$($E.ok) none" }) |")
    foreach ($o in $GitHubOwner) {
        $n = @($fMissing | Where-Object { $_.Path -like "github.com\$o\*" }).Count
        $res = if (-not $ownerRepoCount.ContainsKey($o)) { "$($E.error) not listed (see Problems)" }
               elseif ($n) { "$($E.warning) $n of $($ownerRepoCount[$o]) not cloned" }
               else { "$($E.ok) all $($ownerRepoCount[$o]) cloned" }
        $md.Add("| Every GitHub repository of ``$(Cell $o)`` is cloned | $res |")
    }
    $md.Add('')

    function Add-Section([string]$title, [string]$intro, [object[]]$items) {
        $md.Add("## $title"); $md.Add('')
        if ($intro) { $md.Add($intro); $md.Add('') }
        if (-not $items) { $md.Add('none'); $md.Add(''); return }
        $md.Add('| Repository | Details |'); $md.Add('|---|---|')
        foreach ($g in $items | Group-Object Path | Sort-Object Name) {
            $md.Add("| ``$(Cell $g.Name)`` | $(($g.Group | ForEach-Object { "$($E[$_.Level]) $(Cell $_.Text)" }) -join '<br>') |")
        }
        $md.Add('')
    }
    Add-Section 'Problems' '' @($fLayout + $fAccess + $fRemote | Where-Object Level -eq 'error')
    Add-Section 'Only on this machine' ("Work that would be lost with this machine$(if (-not $Online) { ' (commits compared with the state of the last fetch)' }).") $fLocal
    Add-Section 'Behind the remote' 'Nothing is lost; a fetch/pull brings them up to date.' $fOutdated
    if ($GitHubOwner) { Add-Section 'On GitHub, not cloned here' "Clone with ``git clone git@github.com:<owner>/<repo>.git $Root\github.com\<owner>\<repo>``." $fMissing }
    Add-Section 'Host folders: not a repository' '' $fOutside
    Add-Section 'Notes' '' @($fNotes + @($fLayout | Where-Object Level -ne 'error'))

    $md.Add('## Repositories outside the host folders'); $md.Add('')
    if (-not $others) { $md.Add('none') }
    else {
        $md.Add('| Folder | Repositories |'); $md.Add('|---|---|')
        foreach ($o in $others) { $md.Add("| ``$(Cell $o.Name)`` | $(if ($o.Repos) { "$($E.info) $(@($o.Repos).Count)" } else { 'none (project folder)' }) |") }
        foreach ($o in $others | Where-Object { $_.Repos }) {
            $md.Add(''); $md.Add("<details>"); $md.Add("<summary><b>$($o.Name)</b>: $(@($o.Repos).Count) repositories</summary>"); $md.Add('')
            foreach ($rp in $o.Repos) {
                $u = (Invoke-Git $rp @('config', '--get', 'remote.origin.url')).Out | Select-Object -First 1
                $t = if ($u) { ConvertTo-RepoPath $u } else { $null }
                $bt = '`'
                if ($t)     { $target = "belongs to $bt$t$bt" }
                elseif ($u) { $target = "origin $u" }
                else        { $target = 'no remote' }
                $md.Add("- $bt$(Cell $rp.Substring($Root.Length + 1))$bt -> $target")
            }
            $md.Add(''); $md.Add('</details>')
        }
    }
    $md.Add('')

    $md.Add('## All repositories in the host folders'); $md.Add('')
    $md.Add('| | Repository | Branch | Last commit | Other remotes |'); $md.Add('|---|---|---|---|---|')
    foreach ($rec in $records | Sort-Object Path) {
        $md.Add("| $($E[(& $worst $rec.Path)]) | ``$(Cell $rec.Path)`` | $(Cell $rec.Head) | $($rec.Last) | $(Cell $rec.Remotes) |")
    }
    $md.Add('')

    [IO.File]::WriteAllText($Report, ($md -join "`n") + "`n", (New-Object System.Text.UTF8Encoding $false))
    Write-Host "Report: $Report" -ForegroundColor Cyan
}

if ($errCount) { exit 2 } elseif ($warnCount) { exit 1 } else { exit 0 }
