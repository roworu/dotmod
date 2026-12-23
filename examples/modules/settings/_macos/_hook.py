import os
import subprocess
from pathlib import Path

# A hook in _macos/ runs only on macos. DOTMOD_MODULE_DIR is its folder, so _data/ is one up.
# A change in _data/ runs install() again.
DATA = Path(os.environ["DOTMOD_MODULE_DIR"]).parent / "_data" / "macos.txt"


def settings() -> list[list[str]]:
    return [line.split() for line in DATA.read_text().splitlines() if line and not line.startswith("#")]


def install() -> None:
    for domain, key, *value in settings():
        subprocess.run(["defaults", "write", domain, key, *value], check=True)
    with open(os.environ["DOTMOD_NOTES"], "a") as f:
        f.write("log out, or run `killall Dock Finder`, to see the new settings\n")


def uninstall() -> None:
    for domain, key, *_ in settings():
        subprocess.run(["defaults", "delete", domain, key], check=False)
