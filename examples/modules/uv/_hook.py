import os
import shutil
import subprocess
from pathlib import Path

BIN = Path.home() / ".local" / "bin"


def install() -> None:
    # every_apply in module.toml runs this on each apply, so it must be quick when there is nothing new.
    if (BIN / "uv").exists():
        subprocess.run([BIN / "uv", "self", "update"], check=True)
        return
    # UV_NO_MODIFY_PATH keeps the installer out of your shell files: zsh puts ~/.local/bin on PATH.
    script = subprocess.run(["curl", "-LsSf", "https://astral.sh/uv/install.sh"], check=True,
                            capture_output=True).stdout
    subprocess.run(["sh"], input=script, check=True, env={**os.environ, "UV_NO_MODIFY_PATH": "1"})


def uninstall() -> None:
    if (BIN / "uv").exists():
        subprocess.run([BIN / "uv", "cache", "clean"], check=False)
    for name in ("uv", "uvx"):
        (BIN / name).unlink(missing_ok=True)
    shutil.rmtree(Path.home() / ".local" / "share" / "uv", ignore_errors=True)
