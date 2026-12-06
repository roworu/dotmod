# AGENTS.md

This file provides guidance to AI assistants when working with code in this repository.

## What this is

`dotmod`: a stdlib-only (python >=3.11, no dependencies) dotfiles manager. A dotfiles repo holds `dotmod.toml` + `modules/<name>/`; dotmod symlinks module files into `$HOME`, renders `{{KEY}}` secret placeholders and `*.age` files from age secrets, and runs per-module `_hook.py` files (plain `install()`/`uninstall()`, sandboxed and mirror-checked). `docs/commands.md`, `docs/modules.md` and `docs/hooks.md` document the user-facing behaviour (treat them as the spec; `README.md` is only a short intro, install and quick start; the docs site has the rest). `docs/` is also a MkDocs site (`mkdocs.yml`, Material theme kept minimal: no features, system font, light/dark from the OS, deployed to GitHub Pages by `.github/workflows/docs.yml`); `examples/` is a ready dotfiles repo (one teaching module per feature; fonts and zsh hooks pinned by sha256, llama builds the latest release) that `docs/examples/` pages include with snippets and link to, replacing the planned `dotmod-example` repo.

## Commands

- Run: `python -m dotmod [--repo PATH] [--profile NAME] apply|remove|secrets edit` (needs `uv pip install .` into a venv, re-run after edits: sources are flat in `src/` and mapped to the `dotmod` package by hatch `force-include`, which has no editable mode)
- Build backend is hatchling (`pyproject.toml`). No linter is configured. E2E tests (black-box, against the installed `dotmod` CLI and a throwaway `$HOME`) live in `tests/e2e/` and encode the behaviour in `docs/`; all pass. Run them isolated with `tests/e2e/run.sh [pytest args]` (podman; extra args e.g. `-k hooks -x`). `conftest.py` documents the output/CLI wording the tests assume where the plan is silent. Fixtures: `tests/fixtures/` (see its README for what each fixture module covers; tests are meant to copy `fixtures/repo` to a tmp dir and point `$HOME` and the state dir at tmp dirs).

## Architecture

- `config.py`: `load()` finds the repo (nearest `dotmod.toml` upwards or `--repo`), resolves the profile (explicit, else hostname if a profile has that name, else `default`; `extends` is merged recursively) into `Config`. State lives outside the repo in `~/.local/state/dotmod` (`%LOCALAPPDATA%\dotmod` on windows).
- `link.py`: links/copies module files to `$HOME` mirroring the module tree. A file with a `{{KEY}}` whose key exists in the decrypted secrets becomes a rendered copy; everything else is a symlink and raises `FileExistsError` rather than replace a foreign file. Skipped: `_hook.py`, module-root `README.md`, `__pycache__`. Hooks are run by `hooks.py`.
- State: `state.json` (per managed path: kind, source, hash; plus dirs dotmod created) and `managed_hooks` (`<hook key> <hash of source + facts>`), plus `hooks/<key>/{_hook.py,meta.json}` (the source that ran, the paths `install()` touched, leftovers). `link.make_plan` diffs desired vs state without touching anything; `apply_files` rewrites state after every file. Uninstall is driven only by state, so modules disabled since are still undone. Preserve this invariant.
- `module.py` (module.toml, `_<os>/` and `[[part]]` file layering, depends/conflicts/platforms, one hook per module, the last of common, `_<os>/` and parts wins, key `<module>[/<part>]`), `facts.py` (built-in/profile/machine/`--fact`/probe facts, hook env `DOTMOD_*`), `conditions.py` (inline blocks, rendered before `{{KEY}}` placeholders).
- `hooks.py`: `execute()` runs one function sandboxed (`bwrap` with `$HOME` as overlay, upper dir read by `_scan`, `_commit` copies it over unless the real file's mtime moved past the start) or traced (audit-hook `TRACER`; used for `live = true`, no bwrap, no overlay-capable scratch dir). `install_hooks` stores source + touched set; `uninstall_hooks` runs the stored source (the repo one if a previous undo left leftovers), rejects strays, reports leftovers and leaves the hook recorded for a retry. `check` is the fresh-home round trip, `lint`/`validate` are the AST checks, `preview` feeds `plan`.
- `scaffold.py`: `init`, `new`, `doctor`. `link.drift` backs `status`.
- `keys.py`: `keys init|show|add-recipient|rekey`; the pq identity is passphrase-encrypted via `age -p` driven through a pty. `secrets.py`: `age_bin()` uses `$DOTMOD_AGE` if set, else the age bundled in release binaries (`sys._MEIPASS/bin`, built by the release workflow from `tools/age/go.mod`), else enforces age >= 1.3.0 from PATH; the identity is unlocked once in memory and fed to `age -d -i -`; shells out to `age`; plaintext only in memory (or a temp file during `secrets edit`).
- `cli.py`: `plan` prints the diff (plus lint warnings and sandbox previews of hooks); `apply` is incremental (prompt unless `--yes`, uninstall stale hooks → files → install changed hooks; hooks last so a failing one can't skip linking). `elevate_if_needed()` relaunches elevated on windows without symlink rights.

## Releases

Every user-visible change goes into `CHANGELOG.md` under the next version's `## <version>` heading (newest first, one bullet each). The release workflow publishes that section as the release notes and fails without it; bump `version` in `pyproject.toml` to match.
