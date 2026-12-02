from pathlib import Path

PATHS = Path.home() / ".zsh_paths"
PLUGINS = Path.home() / ".zsh" / "plugins.zsh"


def paths(install: bool) -> None:
    if install:
        PATHS.write_text('export PATH="$HOME/.local/bin:$PATH"\n')
    else:
        PATHS.unlink(missing_ok=True)


def plugins(install: bool) -> None:
    if install:
        PLUGINS.parent.mkdir(exist_ok=True)
        PLUGINS.write_text("# no plugins found\n")
    else:
        PLUGINS.unlink(missing_ok=True)
        if PLUGINS.parent.is_dir() and not any(PLUGINS.parent.iterdir()):
            PLUGINS.parent.rmdir()


PARTS = [paths, plugins]


def install() -> None:
    for part in PARTS:
        part(True)


def uninstall() -> None:
    for part in reversed(PARTS):
        part(False)
