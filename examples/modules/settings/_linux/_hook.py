import os
import subprocess
from pathlib import Path

# A hook in _linux/ runs only on linux. DOTMOD_MODULE_DIR is its folder, so _data/ is one up.
# A change in _data/ runs install() again.
DATA = Path(os.environ["DOTMOD_MODULE_DIR"]).parent / "_data" / "gnome.txt"


def settings() -> list[list[str]]:
    return [line.split(maxsplit=2) for line in DATA.read_text().splitlines()
            if line and not line.startswith("#")]


def install() -> None:
    for schema, key, value in settings():
        subprocess.run(["gsettings", "set", schema, key, value], check=True)


def uninstall() -> None:
    for schema, key, _ in settings():
        subprocess.run(["gsettings", "reset", schema, key], check=False)
