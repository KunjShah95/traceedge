# Repo agent conventions - applies to every session working in this repo

## One session = one worktree

- The main checkout (`C:\TRACEBUILD`) is single-writer. Parallel agent work
  MUST use its own worktree:
  `git worktree add ../TRACEBUILD-wt-<slug> -b agent/<slug>`
  and that session works only there.
- Never run two editing sessions against the same tree (caused conflicting
  edits on 2026-12-15). Existing isolated WIP: `../TRACEBUILD-wt-parallel`
  on branch `agent/parallel-wip-20251215`.

## Python

- Use the system `python` on PATH. Never call `.venv/Scripts/python.exe`
  and never create launcher scripts that do (standing user rule).
- The live WriteGuard interpreter is pinned:
  `TRACEEDGE_GUARD_PYTHON` user env, plus a plugin fallback to the fixed
  system interpreter (`C:\Python313\python.exe`). Never a project
  `.venv` shim - PATH-based resolution varies per terminal.

## Git hygiene

- Check `git status` before staging. Stage explicit paths only
  (`git add <paths>`), never `git add -A`, so another session's work is
  never swallowed into your commit.
- Before any push, run the pre-push check (full test suite + gates).
- Commit messages: conventional, no attribution trailers.

## WriteGuard plugin

- Fail-closed by default. `TRACEEDGE_GUARD_FAIL_CLOSED=0` (user env) is the
  only opt-out, chosen consciously. Plugin/env changes take effect only
  after OpenCode is restarted.
