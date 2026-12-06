# A hook is a file named _hook.py with two plain functions.
#   install()   runs on `dotmod apply`. It makes the change.
#   uninstall() runs on `dotmod remove`, and before install() runs again after a change.
#               It must undo exactly what install() did.
# dotmod checks that uninstall() removes every path install() created.

import hashlib
import io
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

# Pin the exact release and its checksum, so the file cannot change without you knowing.
URL = "https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip"
SHA256 = "6f6376c6ed2960ea8a963cd7387ec9d76e3f629125bc33d1fdcd7eb7012f7bbf"

# Hooks may only change $HOME, so use Path.home(). Each os keeps user fonts in a different folder.
if sys.platform == "darwin":
    FONTS = Path.home() / "Library" / "Fonts"
else:
    FONTS = Path.home() / ".local" / "share" / "fonts"
# Use our own subfolder, so uninstall() can delete it without touching your other fonts.
DEST = FONTS / "JetBrainsMono"


def install() -> None:
    # Download the zip into memory. It needs `network = true` in module.toml.
    with urllib.request.urlopen(URL, timeout=60) as resp:
        data = resp.read()

    # Stop before writing anything if the file is not the one we expect.
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit(f"checksum mismatch for {URL}")

    # Make the folder (and any missing parents), then copy the .ttf files out of the zip.
    DEST.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for name in zf.namelist():
            if name.startswith("fonts/ttf/") and name.endswith(".ttf"):
                (DEST / Path(name).name).write_bytes(zf.read(name))


def uninstall() -> None:
    # Delete our folder with every font in it. Do nothing if it is already gone,
    # so uninstall() is safe to run twice.
    shutil.rmtree(DEST, ignore_errors=True)

    # On a new machine install() may also have created the folders above ours.
    # Remove each one that is now empty, from the inside out. Stop at $HOME,
    # and never remove a folder that still has files in it.
    folder = FONTS
    while folder != Path.home() and folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
        folder = folder.parent
