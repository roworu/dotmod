"""Encrypt/decrypt the secrets file with age; plaintext only ever lives in memory
(or in a temp file while editing)."""

import functools
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from dotmod.config import Config

PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
EDITOR = os.environ.get("VISUAL") or os.environ.get("EDITOR") or ("notepad" if sys.platform == "win32" else "nano")


def _parse(text: str) -> dict[str, str]:
    secrets = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        secrets[key.strip()] = value.strip()
    return secrets


MIN_AGE = (1, 3, 0)  # first release with -pq


@functools.cache
def age_bin() -> str:
    """Path of a post-quantum-capable age (>= MIN_AGE), or exit with install hints."""
    want = ".".join(map(str, MIN_AGE))
    bundled = Path(getattr(sys, "_MEIPASS", "")) / "bin" / ("age.exe" if sys.platform == "win32" else "age")
    # order: $DOTMOD_AGE, the copy bundled in release binaries, age on PATH
    path = os.environ.get("DOTMOD_AGE") or (str(bundled) if bundled.is_file() else shutil.which("age"))
    if path and not Path(path).is_file() and os.environ.get("DOTMOD_AGE"):
        sys.exit(f"!!! DOTMOD_AGE={path} is not a file")
    if not path:
        sys.exit(f"!!! age not found - install age >= {want} (https://github.com/FiloSottile/age)")
    out = subprocess.run([path, "--version"], capture_output=True, text=True).stdout
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", out)
    if not m or tuple(map(int, m.groups())) < MIN_AGE:
        sys.exit(f"!!! {path} is {out.strip() or 'of unknown version'}, need age >= {want} - "
                 "install a newer one (https://github.com/FiloSottile/age)")
    return path


def keygen_bin() -> str:
    """age-keygen next to the age binary, else on PATH."""
    path = shutil.which("age-keygen", path=str(Path(age_bin()).parent)) or shutil.which("age-keygen")
    if not path:
        sys.exit("!!! age-keygen not found - install age >= 1.3.0")
    return path


_identity: str | None = None


def identity_text(cfg: Config) -> str:
    """The identity in memory (unlocked once per run); a passphrase-protected one is decrypted by age on the tty."""
    global _identity
    if _identity is None:
        _identity = _load_identity(cfg)
    return _identity


def _load_identity(cfg: Config) -> str:
    if not cfg.identity.is_file():
        sys.exit(f"!!! identity {cfg.identity} not found - run `dotmod keys init`")
    if cfg.identity.read_bytes().startswith(b"age-encryption.org/"):
        p = subprocess.run([age_bin(), "-d", str(cfg.identity)], capture_output=True, text=True,
                           encoding="utf-8")
        if p.returncode:
            sys.exit("!!! could not unlock the identity (wrong passphrase?)")
        if sys.stdin.isatty():
            print(file=sys.stderr)  # age leaves cursor-control codes on the prompt line
        return p.stdout
    return cfg.identity.read_text(encoding="utf-8")


def decrypt_bytes(identity: str, path: Path) -> bytes:
    """Decrypt one age file with an in-memory identity."""
    p = subprocess.run([age_bin(), "-d", "-i", "-", str(path)], input=identity.encode(),
                       capture_output=True)
    if p.returncode:
        sys.exit(f"!!! cannot decrypt {path}: {p.stderr.decode(errors='replace').strip()}")
    return p.stdout


def decrypt(cfg: Config) -> dict[str, str]:
    """Decrypt the secrets file with the identity; {} if secrets aren't configured."""
    if cfg.secrets_file is None or not cfg.secrets_file.exists():
        return {}
    return _parse(decrypt_bytes(identity_text(cfg), cfg.secrets_file).decode("utf-8"))


def encrypt_bytes(cfg: Config, data: bytes) -> bytes:
    """Encrypt to every recipient in the recipients file."""
    p = subprocess.run([age_bin(), "-R", str(cfg.recipients)], input=data, capture_output=True)
    if p.returncode:
        sys.exit(f"!!! encryption failed: {p.stderr.decode(errors='replace').strip()}")
    return p.stdout


def encrypt_file(cfg: Config, path: Path) -> None:
    """Replace a plaintext file with <file>.age."""
    Path(f"{path}.age").write_bytes(encrypt_bytes(cfg, path.read_bytes()))
    path.unlink()


def cat(cfg: Config, path: Path) -> None:
    """Write a decrypted .age file to stdout."""
    sys.stdout.buffer.write(decrypt_bytes(identity_text(cfg), path))
    sys.stdout.buffer.flush()


def _edit_bytes(data: bytes, suffix: str) -> bytes:
    """Edit data in $VISUAL via a 0600 temp file that is always removed."""
    fd, path = tempfile.mkstemp(prefix="secrets-", suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if subprocess.run(f'{EDITOR} "{path}"', shell=True).returncode:
            sys.exit("!!! editor failed - nothing changed")
        return Path(path).read_bytes()
    finally:
        os.unlink(path)


def edit_file(cfg: Config, path: Path) -> None:
    """Edit a .age file: decrypt, edit, re-encrypt on save."""
    old = decrypt_bytes(identity_text(cfg), path)
    new = _edit_bytes(old, Path(path.stem).suffix)
    if new != old:
        path.write_bytes(encrypt_bytes(cfg, new))


def encrypt(cfg: Config, secrets: dict[str, str]) -> None:
    """Encrypt values to every recipient in the recipients file."""
    text = "".join(f"{k}={v}\n" for k, v in secrets.items())
    cfg.secrets_file.write_bytes(encrypt_bytes(cfg, text.encode("utf-8")))


def edit(cfg: Config) -> None:
    """Edit values in $VISUAL: decrypt to a temp file, re-encrypt on save."""
    if cfg.secrets_file is None:
        sys.exit("!!! no [secrets] section in dotmod.toml")
    secrets = decrypt(cfg) if cfg.secrets_file.exists() else {}
    text = "".join(f"{k}={v}\n" for k, v in secrets.items())
    secrets = _parse(_edit_bytes(text.encode("utf-8"), ".env").decode("utf-8"))
    if secrets:
        encrypt(cfg, secrets)
        print(f"encrypted -> {cfg.secrets_file}")
    else:
        print("no values left - keeping previous")
