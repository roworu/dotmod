# hooks

A hook is `modules/<name>/_hook.py` (or `_<os>/_hook.py`, or in a part dir) with two plain functions:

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

A hook runs from a copy, sandboxed or not, so `__file__` is not in the module. To read files
next to `_hook.py`, use `Path(os.environ["DOTMOD_MODULE_DIR"])`. It is the module's directory in the
repo, read-only in the sandbox.

Hooks layer like files, but a module runs only one hook: the last that applies (common, then `_<os>/`,
then matching part dirs). An `_<os>/_hook.py` replaces the common one on that os instead of running
after it, so it must do the whole job.

`uninstall()` takes away exactly what `install()` put in place. Hooks touch only `$HOME` and user
config, never `sudo`. A hook re-runs only when its source or facts change, and undo uses the source
that was installed. With `always_run = true` in `module.toml`, it is undone and re-run on every
`apply`, e.g. to fetch the latest release. dotmod checks that the two functions mirror each other:

- `leftover`: `install()` created a path that `uninstall()` didn't remove. dotmod reports it, keeps it in state and retries it on the next `apply`.
- `stray`: `uninstall()` touched a path that `install()` never did. dotmod rejects the whole run.

On linux, each run is in `bwrap` with `$HOME` as a rootless overlay. Hooks see the real files, and
writes land in a scratch dir. `~/.ssh`, `~/.gnupg` and dotmod's own dirs are hidden. There is no
network unless `network = true`. dotmod inspects the changes and only then commits them. It aborts
if a file changed meanwhile. `plan` previews what each install would change.

Hooks that touch non-file state (d-bus, `systemctl --user`, registry, `defaults`) set `live = true`.
They run unsandboxed under a python audit hook, which records writes and blocks strays in
`uninstall()`. It can't see writes made by subprocesses. `doctor` lists these hooks as unverified.
The same tracing is the fallback on macos, windows and hosts without user namespaces.

Tracing can't roll back. A stray write is blocked, but what `uninstall()` did before it stays done.
Make `uninstall()` idempotent (`unlink(missing_ok=True)`). Otherwise the retry after a rejected stray
fails on the half-done state.

`dotmod hook <mod> check` and `doctor` run install, then uninstall, over an empty temporary home. The
home must be empty again afterwards. `plan` and `apply` also warn, based on a static scan of the source.
