# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

# Tests what Test-RepoLayout.ps1 says about commits that only the reflog still knows, on small
# repositories made for it in a temporary folder (removed at the end). No network, and the git
# settings of the user are not read.
#
# Usage: Test-RepoLayout.tests.ps1 [-Script <another version of Test-RepoLayout.ps1>]
# Exit code: 0 all cases as expected, 1 otherwise.

[CmdletBinding()]
param(
    # default: Test-RepoLayout.ps1 beside this file
    [string]$Script
)

if (-not $Script) { $Script = Join-Path $PSScriptRoot 'Test-RepoLayout.ps1' }
$Script = (Resolve-Path -LiteralPath $Script).Path
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('repolayout-' + [guid]::NewGuid().ToString('N'))
$tree = Join-Path $tmp 'git'
$owner = Join-Path $tree 'github.com\octocat'
[void](New-Item -ItemType Directory -Path $owner)
$utf8 = New-Object System.Text.UTF8Encoding $false

function Invoke-TestGit([string]$Dir, [string[]]$GitArgs) {
    $out = & git -C $Dir @GitArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "git $($GitArgs -join ' '): $out" }
}
function Set-File([string]$Dir, [string]$Name, [string]$Text) {
    $f = Join-Path $Dir $Name
    [void][IO.Directory]::CreateDirectory((Split-Path $f))
    [IO.File]::WriteAllText($f, $Text, $utf8)
}
function Add-Commit([string]$Dir, [string]$Message, [string[]]$Options = @()) {
    Invoke-TestGit $Dir @('add', '-A')
    Invoke-TestGit $Dir (@('commit', '-q', '-m', $Message) + $Options)
}
function Get-Lines([int]$From, [int]$To) { (($From..$To | ForEach-Object { "line $_" }) -join "`n") + "`n" }

# name -> number of lost commits the report has to name (0: none)
$expected = [ordered]@{}
function New-Case([string]$Name, [int]$Lost, [scriptblock]$Make) {
    $expected[$Name] = $Lost
    $d = Join-Path $owner $Name
    [void](New-Item -ItemType Directory -Path $d)
    Invoke-TestGit $d @('init', '-q', '-b', 'main')
    Invoke-TestGit $d @('config', 'remote.origin.url', "https://github.com/octocat/$Name.git")
    Set-File $d 'a.txt' (Get-Lines 1 40)
    Add-Commit $d 'base'
    & $Make $d
}
# Moves the commits since the base onto a new commit on main: the old versions are in the reflog only.
function Invoke-Rebase([string]$Dir, [scriptblock]$Upstream) {
    Invoke-TestGit $Dir @('switch', '-q', 'main')
    & $Upstream $Dir
    Add-Commit $Dir 'upstream'
    Invoke-TestGit $Dir @('rebase', '-q', 'main', 'work')
}

$saved = @{}
$settings = @{
    GIT_CONFIG_GLOBAL = (Join-Path $tmp 'gitconfig'); GIT_CONFIG_NOSYSTEM = '1'
    GIT_AUTHOR_NAME = $null; GIT_AUTHOR_EMAIL = $null; GIT_COMMITTER_NAME = $null; GIT_COMMITTER_EMAIL = $null
}
$failed = 0
try {
    foreach ($n in $settings.Keys) { $saved[$n] = [Environment]::GetEnvironmentVariable($n); [Environment]::SetEnvironmentVariable($n, $settings[$n]) }
    Set-File $tmp 'gitconfig' "[user]`n`tname = Octo Cat`n`temail = octocat@example.com`n[core]`n`tautocrlf = false`n[gc]`n`tauto = 0`n"

    New-Case 'nothing-lost' 0 { param($d) Set-File $d 'b.txt' 'b'; Add-Commit $d 'kept' }

    New-Case 'lost' 1 { param($d)
        Set-File $d 'b.txt' 'b'; Add-Commit $d 'lost'
        Invoke-TestGit $d @('reset', '-q', '--hard', 'HEAD~1')
    }
    New-Case 'lost-same-paths' 1 { param($d)       # a kept commit changes the same file, but differently
        Set-File $d 'a.txt' (Get-Lines 1 41); Add-Commit $d 'lost'
        Invoke-TestGit $d @('reset', '-q', '--hard', 'HEAD~1')
        Set-File $d 'a.txt' (Get-Lines 2 40); Add-Commit $d 'kept'
    }
    New-Case 'lost-other-case' 1 { param($d)       # the kept file has the same content, but another name
        Set-File $d 'B.txt' 'b'; Add-Commit $d 'lost'
        Invoke-TestGit $d @('reset', '-q', '--hard', 'HEAD~1')
        Set-File $d 'b.txt' 'b'; Add-Commit $d 'kept'
    }
    New-Case 'lost-in-worktree' 1 { param($d)      # only the reflog of the second worktree knows it
        $w = Join-Path $tmp 'second-worktree'
        Invoke-TestGit $d @('worktree', 'add', '-q', '--detach', $w)
        Set-File $w 'b.txt' 'b'; Add-Commit $w 'lost'
        Invoke-TestGit $w @('reset', '-q', '--hard', 'HEAD~1')
    }
    New-Case 'lost-many' 101 { param($d)           # more than one call of git takes
        foreach ($k in 1..101) { Invoke-TestGit $d @('update-index', '--add', '--cacheinfo', "160000,$('{0:x40}' -f $k),sub"); Invoke-TestGit $d @('commit', '-q', '-m', "lost $k") }
        Invoke-TestGit $d @('reset', '-q', '--hard', 'HEAD~101')
    }
    New-Case 'rebased' 0 { param($d)               # the same change further down in the file
        Invoke-TestGit $d @('switch', '-q', '-c', 'work')
        Set-File $d 'a.txt' ((Get-Lines 1 40) + "end`n"); Add-Commit $d 'work'
        Invoke-Rebase $d { param($x) Set-File $x 'a.txt' ("start`n" + (Get-Lines 1 40)) }
    }
    New-Case 'rebased-rename' 0 { param($d)        # shown as a rename, and the renamed file changed upstream
        Invoke-TestGit $d @('switch', '-q', '-c', 'work')
        Invoke-TestGit $d @('mv', 'a.txt', 'c.txt')
        Set-File $d 'c.txt' ((Get-Lines 1 40) + "end`n"); Add-Commit $d 'work'
        Invoke-Rebase $d { param($x) Set-File $x 'a.txt' ("start`n" + (Get-Lines 1 40)) }
    }
    New-Case 'rebased-odd-names' 0 { param($d)     # a space, an umlaut, a folder, a binary file
        Invoke-TestGit $d @('switch', '-q', '-c', 'work')
        Set-File $d "with space\$([char]0xFC)ber.txt" 'x'; Set-File $d 'b.bin' "b$([char]0)b"; Add-Commit $d 'work'
        Invoke-Rebase $d { param($x) Set-File $x 'up.txt' 'up' }
    }
    New-Case 'rebased-and-lost' 1 { param($d)      # of two old versions one lives on
        Invoke-TestGit $d @('switch', '-q', '-c', 'work')
        Set-File $d 'b.txt' 'b'; Add-Commit $d 'work'
        Set-File $d 'c.txt' 'c'; Add-Commit $d 'lost'
        Invoke-TestGit $d @('reset', '-q', '--hard', 'HEAD~1')
        Invoke-Rebase $d { param($x) Set-File $x 'up.txt' 'up' }
    }
    New-Case 'message-amended' 0 { param($d)
        Set-File $d 'b.txt' 'b'; Add-Commit $d 'work'; Add-Commit $d 'better words' @('--amend')
    }
    New-Case 'change-amended' 1 { param($d)        # one path more: another change
        Set-File $d 'b.txt' 'b'; Add-Commit $d 'work'
        Set-File $d 'c.txt' 'c'; Add-Commit $d 'work' @('--amend')
    }
    New-Case 'empty-and-merge' 0 { param($d)       # no change of their own
        Add-Commit $d 'empty' @('--allow-empty')
        Invoke-TestGit $d @('switch', '-q', '-c', 'side')
        Set-File $d 'b.txt' 'b'; Add-Commit $d 'side'
        Invoke-TestGit $d @('switch', '-q', 'main')
        Invoke-TestGit $d @('merge', '-q', '--no-ff', '-m', 'merge', 'side')
        Invoke-TestGit $d @('reset', '-q', '--hard', 'HEAD~2')
    }
    New-Case 'of-somebody-else' 0 { param($d)
        Invoke-TestGit $d @('config', 'user.email', 'hubot@example.com')
        Set-File $d 'b.txt' 'b'; Add-Commit $d 'lost'
        Invoke-TestGit $d @('config', '--unset', 'user.email')
        Invoke-TestGit $d @('reset', '-q', '--hard', 'HEAD~1')
    }

    $report = Join-Path $tmp 'report.md'
    $shell = (Get-Process -Id $PID).Path           # the PowerShell this test runs in
    & $shell -NoProfile -ExecutionPolicy Bypass -File $Script -Root $tree -Report $report | Out-Null
    $lines = [IO.File]::ReadAllLines($report)
    foreach ($name in $expected.Keys) {
        # one table row per repository and section; the lost commits stand in 'Only on this machine'
        $row = @($lines | Where-Object { $_.StartsWith("| ``github.com\octocat\$name`` |") }) -join ' '
        $got = if ($row -match '(\d+) own commit\(s\) only in the reflog') { [int]$Matches[1] } else { 0 }
        $listed = [bool]($lines | Where-Object { $_.Contains("| ``github.com\octocat\$name`` | ") -and $_ -match '\d{4}-\d\d-\d\d' })
        $ok = $listed -and $got -eq $expected[$name]
        if (-not $ok) { $failed++ }
        Write-Host ("{0}  {1}: {2} lost commit(s) named, expected {3}" -f $(if ($ok) { 'ok    ' } else { 'FAILED' }), $name, $got, $expected[$name])
    }
}
finally {
    foreach ($n in $saved.Keys) { [Environment]::SetEnvironmentVariable($n, $saved[$n]) }
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
Write-Host "$($expected.Count) cases, $failed failed"
if ($failed) { exit 1 } else { exit 0 }
