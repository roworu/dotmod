# Hooks

A hook does what a file can't: download a font, build a program, write a file from what is on the
machine. dotmod runs it safely and can undo it.

## Write a hook

A hook is `modules/<name>/_hook.py` with two plain functions. `install()` makes the change.
`uninstall()` takes away exactly that.

```python
from pathlib import Path

PLUGINS = Path.home() / ".zsh" / "plugins.zsh"


def install() -> None:
    PLUGINS.parent.mkdir(exist_ok=True)
    PLUGINS.write_text("source /usr/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh\n")


def uninstall() -> None:
    PLUGINS.unlink(missing_ok=True)
    if not any(PLUGINS.parent.iterdir()):
        PLUGINS.parent.rmdir()
```

Rules:

- Touch only `$HOME` and user config. Never use `sudo`.
- The hook runs from a copy, so `__file__` is not in the module. To read files next to `_hook.py`,
  use `Path(os.environ["DOTMOD_MODULE_DIR"])`.
- The dotfiles repo is read-only. A write to a file that dotmod links into the repo (like
  `~/.gitconfig`) fails the hook: `blocked write to ~/.gitconfig: it is a link into the dotfiles repo`.
- Facts come in as `DOTMOD_<NAME>` environment variables.
- Make `uninstall()` safe to run twice (`unlink(missing_ok=True)`).
- An exception or `sys.exit(<non-zero>)` fails the hook. `sys.exit()` or `sys.exit(0)` ends it
  as a success.

`dotmod new <name> --hook` writes a template.

## One hook per module

A `_hook.py` can also sit in `_<os>/` or a part folder. Only one hook runs: the last that applies
(common, then `_<os>/`, then matching parts). So an `_<os>/_hook.py` must do the whole job.

## When a hook runs

`apply` runs a hook when it is new, or when its source or facts changed. It first runs the old
`uninstall()` (the source that was installed), then the new `install()`. `plan` shows this as
`rerun`.

To run a hook on every `apply`, for example to fetch the latest release, set
`always_run = true` in `module.toml`. `apply --force` reruns every hook once.

A disabled module's hook is undone on the next `apply`. `dotmod remove` undoes all hooks.

If two modules' hooks change the same file, the one that runs last wins. `apply` warns:
`warning: b and a both change ~/shared, the one that runs last wins`.

## Mirror check

dotmod records the paths `install()` touched and checks `uninstall()` against them:

- **leftover**: `install()` made a path that `uninstall()` left behind. dotmod reports it and retries
  on the next `apply`.
- **stray**: `uninstall()` touched a path that `install()` never did. dotmod rejects the run.

`dotmod hook <name> check` runs `install()` then `uninstall()` in an empty temporary home. The home
must be empty after. `doctor` does this for every hook. `plan` and `apply` also warn from a quick scan
of the source.

## Sandbox

On linux, a hook runs in `bwrap` (0.11.0 or newer):

- It sees your real files, but writes go to a scratch copy of `$HOME`.
- `~/.ssh`, `~/.gnupg` and dotmod's own folders are hidden. The dotfiles repo is read-only.
- There is no network, unless `network = true` in `module.toml`.

After the hook ends, dotmod checks the changes and copies them into `$HOME`. If one of those files
changed while the hook ran, it copies nothing. `plan` shows what each install would change.

## Live hooks

Some hooks change things that are not files: d-bus, `systemctl --user`, the registry, `defaults`.
These set `live = true`. They run without the sandbox. A python audit hook records their writes and
blocks strays in `uninstall()`.

The same tracing is used on macos, windows and hosts where `bwrap` can't run (`doctor` says why).
It also blocks writes into the dotfiles repo. Its limits:

- It can't see writes made by subprocesses. `apply` lists hooks that ran any. So a
  `git config --global` run by a live hook can still write a linked `~/.gitconfig` in the repo.
- It can't roll back. A stray write is blocked, but what `uninstall()` did before it stays done.

`doctor` lists live hooks as unverified.
