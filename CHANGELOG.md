# changelog

## 0.4.1

- a `$DOTMOD_NOTES` line that starts with 4 spaces is shown as code: indented, in its own color, without the module name

## 0.4.0

- breaking: `module.toml` keys moved into tables: `description` and `platforms` (now `os`) go under `[module]`, `exclude` under `[files]`, `requires` (now `tools`) under `[deps]`; old top-level keys are refused. `[os.<os>]` overrides become `[os.<os>.<table>]`
- an unknown table or key in `module.toml` is an error that names it, before anything changes; an uninstall is never skipped because of one
- `[os.<os>.<table>]` and `[profile.<name>.<table>]` override one os or profile; lists add to the base list
- `[module] profiles` skips a module in other profiles
- `[hook] every_apply = true` runs the module's `install()` on every `apply`, for hooks that fetch the latest release; `apply` doesn't ask first when these hooks are all it would do
- `[deps] modules` names modules that must be enabled too; their hooks run first
- `[deps] tools` also warns in `apply` before the hook runs

## 0.3.1

- `--version` prints to stdout again, so `$(dotmod --version)` works

## 0.3.0

- removed: `dotmod enable` and `dotmod disable`. Edit the `modules` list in `dotmod.toml` instead
- `dotmod.local.toml` (not committed) replaces the profile's module list on one machine, e.g. `modules = ["ssh"]`; `init` adds it to `.gitignore`
- installing with pip or uv needs python >= 3.15; the release binaries bring their own, and still run python hooks with `python3` 3.11 or newer
- faster start: modules are imported only when used, and the version is looked up only for `--version`
- a hook reruns when a file in its module's `_data/` is added, changed or removed; modules without `_data/` keep their hash, so their hooks don't rerun after the update

## 0.2.2

- on a terminal a running hook shows one status line instead of its full output; the output is shown if the hook fails, or always with the new `-v`/`--verbose` flag
- hooks can append lines to the file `$DOTMOD_NOTES`; they are listed under `Notes` at the end of `apply`, `remove` and `hook`

## 0.2.1

- hooks can be bash: `_hook.sh` with `install` and an optional `uninstall` function, run with `bash` under `set -e`
- the docs and the example hooks show each hook in python and bash

## 0.2.0

- simpler and sturdier: dotmod no longer tracks what hooks write. No bwrap sandbox, no tracing, no leftover or stray checks, no stored hook sources, no `hook check`; `doctor` no longer runs hooks
- hooks run as plain python from the repo (`__file__` works), get `DOTMOD_MODULE_DIR` and `DOTMOD_PROFILE`, and must be safe to rerun: a changed hook reruns `install()` without an `uninstall()` first; `uninstall()` is optional
- a symlink into the repo's `modules/` (or at the source `state.json` recorded, for a moved repo) is dotmod's even without state, and a lost state is rebuilt by the next `apply`
- `apply --adopt` takes over files in the way: a file is moved into the module and linked, a copy's target is kept as `.bak`
- `plan` and `apply` output: files grouped by module under `Files`, `Hooks` and `Conflicts` sections, one `✓`/`✗` line per step with hook output indented, colors on a terminal (`NO_COLOR` turns them off); errors print `error: <reason>`
- removed: facts (`dotmod facts`, `--fact`, probes, profile `facts`), `{{if}}` condition blocks, `[[part]]` folders, and the `module.toml` keys `root`, `depends`, `conflicts`, `live`, `network` and `always_run`. Use `_<os>/` folders, profiles and `DOTMOD_PROFILE` in hooks instead
- empty dirs left by removed files are pruned up to `$HOME`; state from older versions is read and upgraded, and every hook runs `install()` once after the upgrade

## 0.1.10

- a `[[part]]` folder whose name has no `_` is no longer linked as common files when its `when` doesn't match
- live and traced hooks can use `shutil.rmtree` and `tempfile.TemporaryDirectory`: their removals are no longer taken for writes into the dotfiles repo, and removing a dir `install()` never touched is rejected before any file in it goes
- the hook template from `dotmod new --hook` no longer trips dotmod's own lint warning
- a stored `uninstall()` blocked for writing into the dotfiles repo is retried with the repo's `_hook.py`, so a fixed hook gets unstuck

## 0.1.9

- `doctor` says why the bwrap sandbox is unavailable (e.g. bwrap missing or older than 0.11.0)
- the `apply` prompt defaults to yes: `[Y/n]`, Enter applies
- `apply`, `remove` and `hook` take a lock, so a second run waits instead of breaking the state
- `sys.exit(0)` in a live or traced hook counts as success, not as a failure
- `apply` warns when two modules' hooks change the same file
- a hook can't write into the dotfiles repo, e.g. through a linked `~/.gitconfig`: the write is blocked and the hook fails

## 0.1.8

- `always_run = true` in `module.toml` reruns the module's hook on every `apply`, even if nothing changed

## 0.1.7

- `plan` and `apply` group changes under `files (N)`, `hooks (N)` and `conflicts (N)` headers, with a blank line before the prompt
- Ctrl+C prints `aborted` and exits 130 instead of a Python traceback

## 0.1.6

- `plan` and `apply` show paths under `$HOME` as `~/...` and a changed hook as one `rerun` line
- `apply --force` counts unchanged files on one line instead of listing each one
- a hook's output is indented under its `install`/`undo` step
- hook problems are listed last with their reason (`fonts undo: stray write to ...`), including hooks skipped because their undo failed
- a failing hook's traceback shows only the hook's frames; a rejected stray write shows none
- the note about hooks that ran subprocesses is printed once at the end
- colors on a tty: red for problems, yellow for warnings (off with `NO_COLOR`)
- tool caches (`.ruff_cache`, `.mypy_cache`, `.pytest_cache`) in modules are no longer linked

## 0.1.5

- `dotmod --version` prints the version
- `dotmod apply --force` relinks and rerenders every managed file and reruns every hook

## 0.1.4

- release binaries find a working system `python3` for hooks again: the version check (and the `bwrap` probe) now run with the user's `LD_LIBRARY_PATH`, not the bundle's

## 0.1.3

- hooks run with the `LD_LIBRARY_PATH` the user started dotmod with, not the release binary's bundle, so system binaries they call start
- a damaged `state.json` or a malformed `facts.toml` is a clean error naming the file instead of a traceback
- `plan` flags a file in `$HOME` where a parent directory is needed, and `apply` refuses a file/directory clash between two modules before changing anything
- symlinks into the repo that dotmod made earlier are adopted when the state file is gone, instead of counting as foreign
- `disable` says when the module stays because the profile inherits it

## 0.1.2

- release binaries can run hooks again: hook code runs with a `python3` (>= 3.11) from `PATH` instead of dotmod itself, with a clear error if there is none
- a failed `live = true` hook (or any hook run without the sandbox) is undone and retried on the next `apply` instead of counting as installed
- a failing hook `install()` no longer stops the hooks after it: `apply` runs them all, lists the failed ones and exits 1
- a stored `uninstall()` rejected as a stray write falls back to the repo's current `_hook.py` (same checks), so fixing the hook is enough
- `secrets edit` leaves `secrets.env.age` untouched when nothing changed and keeps comments and blank lines when it does save
- hooks get `DOTMOD_MODULE_DIR` (the module's directory in the repo), since `__file__` points to a copy when sandboxed
- the release workflow runs the e2e tests against the built binary (linux: all, macos: hooks) before publishing

## 0.1.1

- a module now runs one hook: an `_<os>/` or part `_hook.py` replaces the common one instead of running in addition
- docs: hook layering, missing pages

## 0.1.0

- first release
