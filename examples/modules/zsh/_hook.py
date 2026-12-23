import hashlib
import io
import os
import shutil
import tarfile
import urllib.request
from pathlib import Path

HOME = Path.home()
ZSH = HOME / ".zsh"
PLUGINS = ZSH / "plugins"
PATHS_FILE = ZSH / "paths.zsh"
PLUGINS_FILE = ZSH / "plugins.zsh"

# Put on PATH, in this order, but only the ones that exist when the hook runs.
PATH_DIRS = [
    HOME / ".local" / "bin",
    Path("/opt/homebrew/bin"),  # brew on apple silicon
    Path("/opt/homebrew/sbin"),
    Path("/home/linuxbrew/.linuxbrew/bin"),  # brew on linux
]

# name: (url, sha256, file to source). zsh-syntax-highlighting must be sourced last.
PLUGIN_LIST = {
    "zsh-autosuggestions": (
        "https://github.com/zsh-users/zsh-autosuggestions/archive/refs/tags/v0.7.1.tar.gz",
        "0df7affff21cd87ed298e6a3970ed08a1dd66a6efa676454ee5b091ad503badf",
        "zsh-autosuggestions.zsh",
    ),
    "zsh-syntax-highlighting": (
        "https://github.com/zsh-users/zsh-syntax-highlighting/archive/refs/tags/0.8.0.tar.gz",
        "5981c19ebaab027e356fe1ee5284f7a021b89d4405cc53dc84b476c3aee9cc32",
        "zsh-syntax-highlighting.zsh",
    ),
}


def fetch(url: str, sha256: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as resp:
        data = resp.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit(f"checksum mismatch for {url}")
    return data


def unpack(data: bytes, dest: Path) -> None:
    """Extract a github tarball without its top folder."""
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        members = []
        for member in tf.getmembers():
            member.name = member.name.partition("/")[2]
            if member.name:
                members.append(member)
        tf.extractall(dest, members=members, filter="data")


def write_paths() -> None:
    dirs = [str(d) for d in PATH_DIRS if d.is_dir()]
    PATHS_FILE.write_text(f'export PATH="{":".join(dirs)}:$PATH"\n' if dirs else "# no extra PATH entries\n")


def install_plugins() -> None:
    lines = []
    for name, (url, sha256, entry) in PLUGIN_LIST.items():
        unpack(fetch(url, sha256), PLUGINS / name)
        lines.append(f'source "$HOME/.zsh/plugins/{name}/{entry}"\n')
    PLUGINS_FILE.write_text("".join(lines))


def install() -> None:
    ZSH.mkdir(exist_ok=True)
    write_paths()
    install_plugins()
    if not os.environ.get("SHELL", "").endswith("/zsh"):
        # Hook output is hidden on a terminal. A line in $DOTMOD_NOTES is shown at the end of apply.
        with open(os.environ["DOTMOD_NOTES"], "a") as f:
            f.write("zsh is not your login shell: run `chsh -s $(command -v zsh)`\n")


def uninstall() -> None:
    PLUGINS_FILE.unlink(missing_ok=True)
    shutil.rmtree(PLUGINS, ignore_errors=True)
    PATHS_FILE.unlink(missing_ok=True)
    if ZSH.is_dir() and not any(ZSH.iterdir()):
        ZSH.rmdir()
