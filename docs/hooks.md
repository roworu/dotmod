# Hooks

A hook does what a file can't: download a font, build a program. It is `modules/<name>/_hook.py`
with an `install()` and an optional `uninstall()`. dotmod runs it with plain python, from the repo.

```python
from pathlib import Path

PLUGINS = Path.home() / ".zsh" / "plugins.zsh"


def install() -> None:
    PLUGINS.parent.mkdir(exist_ok=True)
    PLUGINS.write_text("source /usr/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh\n")


def uninstall() -> None:
    PLUGINS.unlink(missing_ok=True)
```

- `apply` runs `install()` when the hook is new, changed or failed last time. It must be safe to run
  again: there is no `uninstall()` in between.
- `uninstall()` runs when you disable the module or run `remove`. If the module is gone from the
  repo, there is nothing to run, and dotmod only warns.
- To run a hook again (say, for a new release): `dotmod hook <name> install`.
- `_<os>/_hook.py` replaces the common hook on that os.
- Environment: `DOTMOD_MODULE_DIR` (the hook's folder) and `DOTMOD_PROFILE`, for per-machine choices.
- An exception or `sys.exit(<non-zero>)` fails the hook. stdin is closed.
- The release binary runs hooks with `python3` (3.11 or newer) from `PATH`.
