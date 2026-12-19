# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

# Housekeeping for every git repository below a folder (flat, or nested such as
# host\owner\repo):
#   1. git fetch --all --prune, then git pull --ff-only (if the branch has an upstream)
#   2. delete local branches already merged into the default branch (git branch -d)
#   3. list local branches whose upstream is gone (deleted on the remote); never deletes them
#   4. git gc, pack only: no reflog expiry, no pruning of unreachable objects
# With -SyncForks, before step 1: fast-forward the default branch of your GitHub forks to
# the repository they were forked from (needs the GitHub CLI, gh).
# Usage: Update-GitRepos.ps1 [-Root <folder>] [-MaxDepth <n>] [-SyncForks] [-WhatIf]
# Exit code: 0 = all repositories done, 1 = at least one had an error (or the run was not possible).

[CmdletBinding(SupportsShouldProcess)]
param(
    # Folder below which repositories are searched.
    [string]$Root = (Get-Location).Path,
    # How many folder levels below -Root are searched (host\owner\repo is 3).
    [int]$MaxDepth = 4,
    # Also fast-forward your GitHub forks to their original. Changes the forks on GitHub.
    [switch]$SyncForks
)

# Never delete these, even when merged.
$protected = @('main', 'master', 'develop')

# gc packs only, it never deletes: no reflog expiry, no pruning of unreachable
# objects or worktrees. Set for every git call of this script (also the automatic
# "gc --auto" that fetch and pull may start), so commits that only the reflog still
# knows - rewritten by rebase/amend, or work left behind on a detached HEAD - survive.
$safeGc = [ordered]@{
    'gc.reflogExpire'            = 'never'
    'gc.reflogExpireUnreachable' = 'never'
    'gc.pruneExpire'             = 'never'
    'gc.worktreePruneExpire'     = 'never'
}
# Set through .NET, not Set-Item: under -WhatIf Set-Item only reports and sets nothing,
# and a GIT_CONFIG_COUNT without its keys makes every git call fail.
$n = 0
foreach ($k in $safeGc.Keys) {
    [Environment]::SetEnvironmentVariable("GIT_CONFIG_KEY_$n", $k, 'Process')
    [Environment]::SetEnvironmentVariable("GIT_CONFIG_VALUE_$n", $safeGc[$k], 'Process')
    $n++
}
[Environment]::SetEnvironmentVariable('GIT_CONFIG_COUNT', "$n", 'Process')

# Descend until the first folder that contains a .git (a directory, or a file for
# worktrees); never into a repository (submodules, nested clones), never through
# junctions or symlinks, and like before not into hidden folders.
function Find-GitRepos([string]$Dir, [int]$Depth) {
    foreach ($sub in Get-ChildItem -LiteralPath $Dir -Directory -ErrorAction SilentlyContinue) {
        if ($sub.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        if (Test-Path -LiteralPath (Join-Path $sub.FullName '.git')) { $sub }
        elseif ($Depth -lt $MaxDepth) { Find-GitRepos $sub.FullName ($Depth + 1) }
    }
}

# One GET request to the GitHub API; a failed one (server errors happen) is tried once more.
# The caller checks $LASTEXITCODE.
function Get-GitHub([string]$Path, [string]$Jq) {
    $out = gh api $Path --jq $Jq 2>$null
    if ($LASTEXITCODE -ne 0) { Start-Sleep -Seconds 2; $out = gh api $Path --jq $Jq 2>$null }
    $out
}

# Fast-forward the default branch of a fork on GitHub to its original. Returns $false on an
# error; a repository that is no fork, or not yours to push to, is skipped silently.
function Sync-Fork([string]$Dir, [string]$RepoName) {
    $url = git -C $Dir config --get remote.origin.url
    if ($url -notmatch '^(?:git@github\.com:|ssh://git@github\.com/|https://github\.com/)([^/]+)/([^/]+?)(?:\.git)?/?$') { return $true }
    $owner = $Matches[1]
    $fork  = "$owner/$($Matches[2])"
    if ($fork -like '*.wiki') { return $true }   # a wiki is no repository for the API

    $info = Get-GitHub "repos/$fork" '[.fork and .permissions.push and (.archived | not), .default_branch, .parent.full_name, .parent.default_branch] | @tsv'
    if ($LASTEXITCODE -ne 0) { Write-Warning "GitHub did not answer for $fork"; return $false }
    $isFork, $branch, $parent, $parentBranch = $info -split "`t"
    if ($isFork -ne 'true') { return $true }
    if (-not $parent) { Write-Warning "$fork is a fork, but its original is gone"; return $true }

    # base_commit is the head of the original, the commit the fork is moved to.
    $cmp = Get-GitHub "repos/$parent/compare/$parentBranch...${owner}:${branch}?per_page=1" '[.ahead_by, .behind_by, .base_commit.sha] | @tsv'
    if ($LASTEXITCODE -ne 0) { Write-Warning "$fork could not be compared with $parent"; return $false }
    $ahead, $behind, $sha = $cmp -split "`t"

    if ([int]$ahead -gt 0) {
        Write-Host "fork has $ahead own commit(s) on $branch, $behind behind $parent - not synced" -ForegroundColor DarkGray
        if ([int]$behind -gt 0) { $script:diverged += "${RepoName}: $branch $ahead ahead, $behind behind $parent" }
        return $true
    }
    if ([int]$behind -eq 0) { return $true }
    if (-not $PSCmdlet.ShouldProcess("$fork ($branch) on GitHub", "fast-forward $behind commit(s) to $parent")) { return $true }

    # force=false: GitHub itself refuses anything but a fast-forward. "gh repo sync" is not
    # used because it needs the same branch name on both sides.
    gh api --method PATCH "repos/$fork/git/refs/heads/$branch" -f "sha=$sha" -F force=false --silent
    if ($LASTEXITCODE -ne 0) { Write-Warning "$fork could not be fast-forwarded to $parent"; return $false }
    Write-Host "fork synced: $branch +$behind from $parent" -ForegroundColor Green
    return $true
}

if ($SyncForks) {
    if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { throw '-SyncForks needs the GitHub CLI (gh), which was not found.' }
    gh auth status --hostname github.com *> $null
    if ($LASTEXITCODE -ne 0) { throw '-SyncForks: gh is not logged in to github.com (gh auth login).' }
}

$Root   = (Resolve-Path -LiteralPath $Root -ErrorAction Stop).Path
$failed = @()
$gone   = @()
$diverged = @()
$repos  = @(Find-GitRepos $Root 1)
if (-not $repos) { Write-Host "No git repositories found below $Root"; return }

foreach ($repo in $repos) {
    $dir = $repo.FullName
    # Path relative to -Root, e.g. hashcat\hashcat; unique, unlike the folder name.
    $repoName = $dir.Substring($Root.Length).TrimStart('\')
    Write-Host ''
    Write-Host "=== $repoName ===" -ForegroundColor Cyan
    $ok = $true

    # Remote default branch, e.g. origin/main; 'HEAD' if origin/HEAD is not set.
    $base = git -C $dir symbolic-ref --short refs/remotes/origin/HEAD 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $base) { $base = 'HEAD' }
    $default = $base -replace '^origin/', ''
    $keep = $protected + $default

    # --- 0. sync the fork on GitHub (-SyncForks) ----------------------------
    # First, so that the pull below already brings the new commits.
    if ($SyncForks -and -not (Sync-Fork $dir $repoName)) { $ok = $false }

    # --- 1. fetch + pull ---------------------------------------------------
    if ($PSCmdlet.ShouldProcess($repoName, 'git fetch + pull')) {
        git -C $dir fetch --all --prune
        if ($LASTEXITCODE -ne 0) { $ok = $false }

        git -C $dir rev-parse --abbrev-ref '@{u}' 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            git -C $dir pull --ff-only
            if ($LASTEXITCODE -ne 0) { $ok = $false; Write-Warning 'pull failed (diverged or conflicting local changes?)' }
        } else {
            # @{u} also fails when the upstream is configured but was deleted on the remote.
            $current = git -C $dir branch --show-current
            if ($current -and (git -C $dir config "branch.$current.merge")) {
                Write-Host "upstream of $current is gone - pull skipped" -ForegroundColor Yellow
            } else {
                Write-Host 'current branch has no upstream - pull skipped' -ForegroundColor DarkGray
            }
        }

        # The pull only moves the checked-out branch. If a feature branch is checked
        # out, fast-forward the local default branch to its upstream as well.
        $worktree = git -C $dir for-each-ref --format='%(worktreepath)' "refs/heads/$default"
        $upstream = git -C $dir rev-parse --abbrev-ref "$default@{u}" 2>$null
        if ($default -ne 'HEAD' -and -not $worktree -and $upstream -and $LASTEXITCODE -eq 0) {
            # Fetching from the local repository into a branch refuses non-fast-forward updates.
            git -C $dir fetch --quiet . "refs/remotes/${upstream}:refs/heads/$default"
            if ($LASTEXITCODE -ne 0) { $ok = $false; Write-Warning "$default could not be fast-forwarded to $upstream (diverged?)" }
        }
    }

    # --- 2. delete merged local branches -----------------------------------
    # "Merged" means merged into the remote default branch (origin/HEAD), so this
    # also works while a feature branch is checked out.

    # worktreepath is non-empty for the current branch and any other checked-out worktree.
    $merged = git -C $dir for-each-ref --merged $base --format='%(refname:short)|%(worktreepath)' refs/heads/
    foreach ($line in $merged) {
        $name, $worktree = $line -split '\|', 2
        if ($worktree -or $keep -contains $name) { continue }
        if ($PSCmdlet.ShouldProcess("${repoName}: $name", 'git branch -d')) {
            git -C $dir branch -d $name
            if ($LASTEXITCODE -ne 0) { $ok = $false }
        }
    }

    # --- 3. report branches whose upstream is gone --------------------------
    # Typically a PR branch the remote deleted after a squash or rebase merge: its commits
    # are not in the default branch, so step 2 keeps it. Listed only; deciding is manual.
    $tracks = git -C $dir for-each-ref --format='%(refname:short)|%(upstream:track)' refs/heads/
    foreach ($line in $tracks) {
        $name, $track = $line -split '\|', 2
        if ($track -ne '[gone]') { continue }
        Write-Host "upstream gone: $name" -ForegroundColor Yellow
        $gone += "${repoName}: $name"
    }

    # --- 4. gc -------------------------------------------------------------
    # Pack only, never delete: commits that only the reflog still knows (rewritten by
    # rebase/amend, or work left behind on a detached HEAD) would otherwise be expired
    # after 30 days and pruned for good.
    if ($PSCmdlet.ShouldProcess($repoName, 'git gc (pack only)')) {
        git -C $dir -c gc.reflogExpire=never -c gc.reflogExpireUnreachable=never -c gc.pruneExpire=never -c gc.worktreePruneExpire=never gc --quiet
        if ($LASTEXITCODE -ne 0) { $ok = $false }
    }

    if (-not $ok) { $failed += $repoName }
}

Write-Host ''
Write-Host "Done: $($repos.Count) repositories." -ForegroundColor Green
if ($failed) { Write-Host "With errors: $($failed -join ', ')" -ForegroundColor Yellow }
if ($diverged) {
    Write-Host 'Forks with own commits that are behind their original (not synced - rebase or merge by hand):' -ForegroundColor Yellow
    $diverged | ForEach-Object { Write-Host "  $_" }
}
if ($gone) {
    Write-Host 'Upstream gone (not deleted - check the merge, then git branch -D):' -ForegroundColor Yellow
    $gone | ForEach-Object { Write-Host "  $_" }
}
if ($failed) { exit 1 }
