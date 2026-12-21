"""age keys: a passphrase-protected post-quantum identity, recipients.txt, rekeying."""

lazy import os
lazy import re
lazy import secrets as rand
lazy import subprocess
lazy import sys
lazy import tempfile
lazy from pathlib import Path

lazy from dotmod import secrets, ui
lazy from dotmod.config import Config, DotmodError

PQ_RE = re.compile(r"age1pq1[0-9a-z]+")
CLASSIC_RE = re.compile(r"age1[0-9a-z]{58}|age1[a-z0-9]+1[0-9a-z]+|ssh-(ed25519|rsa) \S+( .*)?")


def _recipients(cfg: Config) -> list[str]:
    if not cfg.recipients.exists():
        return []
    return [l.strip() for l in cfg.recipients.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")]


def _passphrase_encrypt(src: Path, dst: Path, passphrase: str) -> None:
    """`age -p` only prompts on a tty, so drive it through a pty."""
    if sys.platform == "win32":
        raise DotmodError("keys init is not supported on windows yet")
    import pty
    pid, fd = pty.fork()
    if pid == 0:
        os.execv(secrets.age_bin(), [secrets.age_bin(), "-p", "-o", str(dst), str(src)])
    buf, answered = "", 0
    while True:
        try:
            chunk = os.read(fd, 1024)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk.decode(errors="replace")
        if "passphrase" in buf.lower() and answered < 2 and buf.rstrip().endswith(":"):
            os.write(fd, f"{passphrase}\n".encode())
            buf, answered = "", answered + 1
    _, status = os.waitpid(pid, 0)
    if status:
        raise DotmodError("age failed to encrypt the identity")


def init(cfg: Config) -> None:
    """Generate a pq identity (passphrase-protected, outside the repo) and add its recipient."""
    if cfg.identity.exists():
        raise DotmodError(f"{cfg.identity} already exists - not overwriting")
    if cfg.classic:
        raise DotmodError("keys init makes a post-quantum identity, which a classic repo refuses")
    keygen = secrets.keygen_bin()
    passphrase = rand.token_urlsafe(18)
    with tempfile.TemporaryDirectory() as tmp:
        plain = Path(tmp) / "identity"
        subprocess.run([keygen, "-pq", "-o", str(plain)], check=True, capture_output=True)
        pub = subprocess.run([keygen, "-y", str(plain)], check=True, capture_output=True,
                             text=True).stdout.strip()
        cfg.identity.parent.mkdir(parents=True, exist_ok=True)
        _passphrase_encrypt(plain, cfg.identity, passphrase)
    add_recipient(cfg, pub)
    print(f"passphrase: {passphrase}")
    print("store it in your password manager: it's the only way back if this machine is lost")


def show(cfg: Config) -> None:
    """Print the identity path and the recipients."""
    print(f"identity: {cfg.identity}")
    for r in _recipients(cfg):
        print(f"recipient: {r}")


def add_recipient(cfg: Config, key: str) -> None:
    """Append a recipient to recipients.txt unless present; pq and classic never mix."""
    pq = bool(PQ_RE.fullmatch(key))
    if not pq and not CLASSIC_RE.fullmatch(key):
        raise DotmodError(f"{key[:40]!r} is not an age recipient")
    if not pq and not cfg.classic:
        raise DotmodError("classic recipient refused: this repo is post-quantum "
                 "(set `classic = true` under [secrets] to use ssh/plugin keys)")
    if pq and cfg.classic:
        raise DotmodError("post-quantum recipient refused: age can't mix it with classic ones")
    current = _recipients(cfg)
    if key not in current:
        cfg.recipients.write_text("".join(f"{r}\n" for r in [*current, key]), encoding="utf-8")


def rekey(cfg: Config) -> None:
    """Re-encrypt every .age file in the repo to the current recipients."""
    secrets.age_bin()
    if not _recipients(cfg):
        raise DotmodError("no recipients in recipients.txt")
    files = sorted(p for p in cfg.root.rglob("*.age") if ".git" not in p.relative_to(cfg.root).parts)
    if not files:
        return
    identity = secrets.identity_text(cfg)
    plain = {p: secrets.decrypt_bytes(identity, p) for p in files}  # all or nothing
    for path, data in plain.items():
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(secrets.encrypt_bytes(cfg, data))
        tmp.replace(path)
        ui.ok(f"rekeyed {path.relative_to(cfg.root)}")
