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

A hook runs from a copy (a sandboxed one even more so), so `__file__` is not the module. To read files
next to `_hook.py`, use `Path(os.environ["DOTMOD_MODULE_DIR"])`: the module's directory in the repo
(read-only in the sandbox).

Hooks layer like files: a module runs one hook, the last that applies (common, then `_<os>/`, then
matching part dirs). An `_<os>/_hook.py` replaces the common one on that os; it doesn't run in
addition, so it must do the whole job.

`uninstall()` takes away exactly what `install()` put in place, only `$HOME` and user config, never `sudo`.
A hook re-runs only when its source or facts change, and undo uses the source that was installed.
dotmod checks that the two mirror each other:

- **leftover**: `install()` created a path `uninstall()` didn't remove (reported, kept in state, retried by the next `apply`).
- **stray**: `uninstall()` touched a path `install()` never did (the whole run is rejected).

How: on linux each run is in `bwrap` with `$HOME` as a rootless overlay. Hooks see the real files,
writes land in a scratch dir, `~/.ssh`, `~/.gnupg` and dotmod's own dirs are hidden, there's no
network unless `network = true`. dotmod inspects the changes and only then commits them; it aborts
if a file changed meanwhile. `plan` previews what each install would change. Hooks that touch
non-file state (d-bus, `systemctl --user`, registry, `defaults`) set `live = true`, run unsandboxed
under a python audit hook (records writes, blocks strays in `uninstall()`; subprocess writes aren't
visible) and `doctor` lists them as unverified. The same tracing is the fallback on macos, windows
and hosts without user namespaces. Tracing can't roll back: a stray write is blocked, but what
`uninstall()` did before it stays done. So make `uninstall()` idempotent (`unlink(missing_ok=True)`),
or the retry after a rejected stray fails on the half-done state.

`dotmod hook <mod> check` (and `doctor`) runs install then uninstall over an empty temporary home and
requires it to be empty again; `plan` and `apply` also warn from a static scan of the source.
