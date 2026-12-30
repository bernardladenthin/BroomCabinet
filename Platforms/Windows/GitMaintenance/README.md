<!--
SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>

SPDX-License-Identifier: Apache-2.0
-->

# Git maintenance

Housekeeping for a folder full of git clones, flat (`<root>\<repo>`) or nested
(`<root>\<host>\<owner>\<repo>`). Repositories are found by descending until the
first folder with a `.git` (directory or worktree file); the search never enters a
repository, never follows junctions or symlinks, skips hidden folders and stops
after `-MaxDepth` levels (default 4). For every repository, `Update-GitRepos.ps1`:

1. `git fetch --all --prune`, then `git pull --ff-only` (skipped when the
   current branch has no upstream); if a feature branch is checked out, the
   local default branch is fast-forwarded to its upstream as well
2. deletes local branches that are already merged into the remote default
   branch (`origin/HEAD`) with `git branch -d`
3. lists local branches whose upstream is gone (deleted on the remote) -- it
   never deletes them
4. runs `git gc` -- pack only: for every git call of the script (also the
   automatic `gc --auto` of fetch/pull) reflog expiry and pruning are set to
   `never`, so commits that only the reflog still knows (rewritten by
   rebase/amend, or work left on a detached HEAD) are never deleted

A failing repository does not stop the run; the ones with errors, and every
branch whose upstream is gone, are listed at the end.

With `-SyncForks` it first fast-forwards your forks on GitHub to the repository they
were forked from, so the pull already brings the new commits, see [Forks](#forks).

| File | Purpose |
|------|---------|
| `Update-GitRepos.ps1` | The script (Windows PowerShell 5.1 or PowerShell 7). |
| `run_UpdateGitRepos.bat` | Double-click launcher; bypasses the execution policy for this one file. |
| `Test-RepoLayout.ps1` | Read-only check of a `<host>\<owner>\<repo>` tree, see below. |
| `Test-RepoLayout.tests.ps1` | Tests of what it says about commits only the reflog knows, on small repositories made in a temporary folder. |
| `TODO.md` | What the script does not do yet. |

## Usage

```bat
run_UpdateGitRepos.bat                       all repos of the clone tree (<root>\github.com\<owner>\BroomCabinet -> <root>, e.g. X:\git)
run_UpdateGitRepos.bat -WhatIf               dry run: show what would happen
run_UpdateGitRepos.bat -SyncForks            also bring your GitHub forks up to date
run_UpdateGitRepos.bat -SyncForks -WhatIf    show which forks are behind, change nothing
run_UpdateGitRepos.bat -Root D:\src          a different folder
run_UpdateGitRepos.bat -Root D:\src -MaxDepth 1   only repositories directly below D:\src
```

Or directly from PowerShell, in the folder that holds the clones:

```powershell
powershell -ExecutionPolicy Bypass -File <path>\Update-GitRepos.ps1 -WhatIf
```

`-Root` defaults to the current directory when the `.ps1` is called directly.

The launcher waits for a key at the end only when it was double-clicked
(Explorer closes the window otherwise). Started from a prompt, a script or an
agent it returns at once; automation can still call the `.ps1` directly.

## Details worth knowing

* **Pull is fast-forward only.** A branch that diverged from its upstream is not
  merged or rebased — the pull fails, is reported, and you sort it out by hand.
  The same applies to the default branch when it is updated in the background.
* **"Merged" means merged into `origin/HEAD`**, not into the checked-out
  branch, so the cleanup is correct even while a feature branch is checked out.
  Without `origin/HEAD` it falls back to `HEAD`; set it with
  `git remote set-head origin --auto`.
* **Never deleted:** `main`, `master`, `develop`, the default branch, the
  current branch and branches checked out in another worktree.
* **`-d`, not `-D`.** Git itself refuses to delete a branch it does not
  consider merged, so nothing unmerged is lost. Squash- or rebase-merged PR
  branches are therefore *not* removed (their commits are not in the default
  branch) — delete those manually with `git branch -D` once you are sure.
* **"Upstream gone" is a hint, not a verdict.** After `fetch --prune`, a branch
  whose remote branch was deleted shows as `[gone]`; usually its PR was squash-
  or rebase-merged, but a remote branch can also be deleted unmerged. The run
  names each one (and says so when it is the checked-out branch, whose pull is
  then skipped); check the PR before deleting it with `git branch -D`.

## Forks

`-SyncForks` is opt-in because it changes repositories on GitHub. It needs the
GitHub CLI (`gh auth login`); no `upstream` remote is needed, GitHub knows the
original. For every clone whose `origin` is a fork on github.com you can push to:

* Only the **default branch** is moved, to the head of the original's default
  branch (the names may differ). Other branches, such as PR branches, stay.
* **Fast-forward only**, enforced by GitHub (`force=false`). A fork with commits
  of its own on the default branch is not touched; if it is also behind the
  original, it is listed at the end.
* Clones of other people's repositories, wikis and archived forks are skipped. Forks
  without a local clone are not seen; `Test-RepoLayout.ps1 -GitHubOwner <you>`
  reports them.

## Layout check

`Test-RepoLayout.ps1` checks a tree in which the path of every repository is
derived from its `origin` URL (`git@github.com:owner/repo.git` ->
`<root>\github.com\owner\repo`), and reports everything that would get lost or
out of sync when working on several machines. Nothing in the repositories is
written: no fetch, no index refresh, and it never prompts for credentials.

```powershell
Test-RepoLayout.ps1 -Root X:\git            # offline: state of the last fetch
Test-RepoLayout.ps1 -Root X:\git -Online    # also compare with the remote (git ls-remote)
Test-RepoLayout.ps1 -Root X:\git -NoReport  # console only
Test-RepoLayout.ps1 -Root X:\git -GitHubOwner octocat   # also: is every repository of octocat cloned?
Test-RepoLayout.ps1 -Root X:\git -Online -InSyncOwner octocat   # clones of octocat must equal the remote
```

The result is printed and written as Markdown to `<root>\check-repos.out.md`
(`-Report <file>` for another place): checks table, *Problems*, *Only on this
machine*, *Behind the remote*, *On GitHub, not cloned here* (with
`-GitHubOwner`), *Host folders: not a repository*, *Notes*,
*Repositories outside the host folders* (with the path each one belongs to)
and an overview of all repositories (branch, last commit, other remotes).

* **error** -- wrong path for the `origin` URL, no `origin`, origin is not a
  hosted URL, git refuses the repository (e.g. dubious ownership), remote not
  reachable.
* **warning** -- work that exists only on this machine: uncommitted or
  untracked files, stash entries, commits on no remote (branch without
  upstream, ahead of it, upstream gone, detached HEAD, diverged), own commits
  that only the reflog still knows and whose change (patch-id) is in none of
  your commits on a branch, tag or remote -- a `git gc` deletes those after
  30 days; path differs in case only; files or folders in a host folder
  outside any repository; a repository of `-GitHubOwner` without a clone.

  "Own" means author or committer is `user.email` (global or of the
  repository) or one of `-MyEmails`. Other people's commits in the reflog are
  ignored: they get there when an upstream state was checked out that upstream
  later rewrote (qemu staging, for example), and they are not your work.

  The patch-id needs the diff of a commit, and the diffs of a year can take
  longer than everything else together when large generated files are tracked.
  So paths and blob ids are compared first; only a commit that changes exactly
  the same paths as one of yours, with other contents before or after, is read
  as a diff.
* **info** -- behind the remote, archived repositories, branches or a detached
  HEAD whose commits are all on a remote. With `-Online` also tags that point
  elsewhere than on `origin` (a moved tag; `git fetch` does not move it here) or
  are not there, and remote-tracking branches whose branch was deleted.

`-InSyncOwner` takes the owners (the folder below the host) whose clones have to
equal the remote. For them everything under **info** that differs from the remote
is a **warning**. Still only info: a branch that tracks another remote than
`origin` and is behind it, tags not on `origin` in a clone with further remotes (a
fork has the tags of the original), and being behind for the repositories of
`-BehindAllowed` (paths relative to the root, for example one a bot commits to
every day).

Repositories whose remote is gone on purpose (deleted, taken down) go into
`<root>\check-repos.archived.txt`, one path relative to the root per line, `#`
for comments (`-ArchivedList <file>` for another file). They are reported as
archived instead of "remote not reachable", and still appear under *Only on
this machine*, since the clone is the only copy.

With `-Online` the `git ls-remote` calls run up front, `-Parallel` (default 8)
at a time; each one is an SSH handshake of about 1.5 s. Remotes with an
`https://github.com/...` URL are asked over SSH (`git@github.com:...`) instead:
for huge repositories such as torvalds/linux GitHub answers over HTTPS only
after 40-110 s, over SSH in about 1.5 s. If SSH fails (no key), the remote
itself is asked. A call that takes longer than `-RemoteTimeout` (default 30 s)
is stopped and that remote is listed under *Notes* as not compared.

`-GitHubOwner` takes one or more GitHub users or organizations and lists their
repositories with `gh repo list` (read-only; needs `gh`, logged in to see
private repositories). Every one of them, forks and archived ones included, is
expected at `<root>\github.com\<owner>\<repo>`; the missing ones are listed
under *On GitHub, not cloned here*, and the checks table gets one line per
owner. Wikis and gists are not listed.

Only the host folders given by `-Hosts` (default `github.com`, `gitlab.com`,
`gist.github.com`)
below `-Root` are checked in full. Exit code: 0 no warnings or errors,
1 warnings, 2 errors.
