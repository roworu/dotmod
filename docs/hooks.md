# Hooks

A hook does what a file can't: download a font, build a program. It is `modules/<name>/_hook.py`
(python) or `modules/<name>/_hook.sh` (bash), with an `install` and an optional `uninstall`
function. dotmod runs it from the repo.

=== "python"

    ```python
    from pathlib import Path

    PLUGINS = Path.home() / ".zsh" / "plugins.zsh"


    def install() -> None:
        PLUGINS.parent.mkdir(exist_ok=True)
        PLUGINS.write_text("source /usr/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh\n")


    def uninstall() -> None:
        PLUGINS.unlink(missing_ok=True)
    ```

=== "bash"

    ```bash
    PLUGINS=~/.zsh/plugins.zsh

    install() {
        mkdir -p "$(dirname "$PLUGINS")"
        echo "source /usr/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh" > "$PLUGINS"
    }

    uninstall() {
        rm -f "$PLUGINS"
    }
    ```

- `apply` runs `install()` when the hook is new, changed or failed last time. It must be safe to run
  again: there is no `uninstall()` in between.
- Put files the hook reads in `modules/<name>/_data/`: they are not linked, and a change there runs
  `install()` again. Other files in the module don't. A hook in `_<os>/` finds it at
  `$DOTMOD_MODULE_DIR/../_data`.
- `uninstall()` runs when you disable the module or run `remove`. If the module is gone from the
  repo, there is nothing to run, and dotmod only warns.
- To run a hook again (say, for a new release): `dotmod hook <name> install`. For a hook that
  fetches "latest" things, set `every_apply = true` under `[hook]` in `module.toml`: `apply` then runs
  `install()` every time, and doesn't ask first if nothing else changed.
- `_<os>/_hook.py` (or `.sh`) replaces the common hook on that os. If a folder has both, `_hook.py`
  wins.
- Environment: `DOTMOD_MODULE_DIR` (the hook's folder) and `DOTMOD_PROFILE`, for per-machine choices.
- On a terminal a hook's output is hidden unless it fails (`--verbose` shows it). For a message the
  user must see, such as a command to run by hand, append a line to the file `$DOTMOD_NOTES`:
  `apply` lists these lines last. Python: `open(os.environ["DOTMOD_NOTES"], "a").write("...\n")`,
  bash: `echo "..." >> "$DOTMOD_NOTES"`. A line that starts with 4 spaces, as in markdown, is shown
  as code: indented, in its own color, without the module name, so a command is easy to copy.
- An exception or `sys.exit(<non-zero>)` fails a python hook. A bash hook runs under `set -e`, so
  any failing command fails it. stdin is closed.
- The release binary runs python hooks with `python3` (3.11 or newer) from `PATH`, bash hooks
  with `bash` from `PATH`.
