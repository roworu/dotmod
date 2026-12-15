import shutil
import subprocess
import sys

import pytest

from conftest import write
from dotmod import keys, secrets
from dotmod.config import DotmodError

needs_age = pytest.mark.skipif(not (shutil.which("age") and shutil.which("age-keygen")), reason="needs age")

PQ = "age1pq1" + "q" * 60
CLASSIC = "age1" + "q" * 58
SSH = "ssh-ed25519 AAAAC3Nza user@host"


def test_recipients(cfg):
    assert keys._recipients(cfg) == []
    cfg.recipients.write_text(f"# comment\n\n {PQ} \n")
    assert keys._recipients(cfg) == [PQ]


def test_add_recipient_pq(cfg):
    keys.add_recipient(cfg, PQ)
    keys.add_recipient(cfg, PQ)
    assert cfg.recipients.read_text() == f"{PQ}\n"
    with pytest.raises(DotmodError, match="classic recipient refused"):
        keys.add_recipient(cfg, CLASSIC)
    with pytest.raises(DotmodError, match="is not an age recipient"):
        keys.add_recipient(cfg, "hello")


def test_add_recipient_classic(cfg):
    cfg.classic = True
    keys.add_recipient(cfg, CLASSIC)
    keys.add_recipient(cfg, SSH)
    assert keys._recipients(cfg) == [CLASSIC, SSH]
    with pytest.raises(DotmodError, match="post-quantum recipient refused"):
        keys.add_recipient(cfg, PQ)


def test_show(cfg, capsys):
    cfg.recipients.write_text(f"{PQ}\n")
    keys.show(cfg)
    assert capsys.readouterr().out == f"identity: {cfg.identity}\nrecipient: {PQ}\n"


def test_init_refuses_existing_identity_and_classic_repos(cfg):
    write(cfg.identity, "x")
    with pytest.raises(DotmodError, match="already exists"):
        keys.init(cfg)
    cfg.identity.unlink()
    cfg.classic = True
    with pytest.raises(DotmodError, match="classic repo refuses"):
        keys.init(cfg)


def test_passphrase_encrypt_on_windows(cfg, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(DotmodError, match="not supported on windows"):
        keys._passphrase_encrypt(tmp_path / "a", tmp_path / "b", "pw")


def test_passphrase_encrypt_failure(monkeypatch, tmp_path):
    age = write(tmp_path / "age", "#!/bin/sh\n[ \"$1\" = --version ] && echo v1.3.1; exit 1\n", 0o755)
    monkeypatch.setenv("DOTMOD_AGE", str(age))
    with pytest.raises(DotmodError, match="failed to encrypt the identity"):
        keys._passphrase_encrypt(tmp_path / "a", tmp_path / "b", "pw")


@needs_age
def test_init_makes_a_protected_identity_that_unlocks(cfg, capsys):
    keys.init(cfg)
    out = capsys.readouterr().out
    passphrase = out.split("passphrase: ")[1].split()[0]
    assert cfg.identity.read_bytes().startswith(b"age-encryption.org/")
    [pub] = keys._recipients(cfg)
    assert keys.PQ_RE.fullmatch(pub)
    # the passphrase really unlocks it: decrypt with age through a pty like a user would
    plain = cfg.identity.parent / "plain"
    assert _decrypt_with_passphrase(cfg.identity, plain, passphrase)
    assert subprocess.run(["age-keygen", "-y", str(plain)], capture_output=True,
                                          text=True).stdout.strip() == pub


def _decrypt_with_passphrase(src, dst, passphrase) -> bool:
    import os
    import pty
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("age", ["age", "-d", "-o", str(dst), str(src)])
    buf = ""
    while True:
        try:
            chunk = os.read(fd, 1024)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk.decode(errors="replace")
        if buf.rstrip().endswith(":"):
            os.write(fd, f"{passphrase}\n".encode())
            buf = ""
    return os.waitpid(pid, 0)[1] == 0


@needs_age
def test_rekey(cfg, capsys):
    with pytest.raises(DotmodError, match="no recipients"):
        keys.rekey(cfg)
    cfg.identity.parent.mkdir(parents=True)
    subprocess.run(["age-keygen", "-pq", "-o", str(cfg.identity)], check=True, capture_output=True)
    pub = subprocess.run(["age-keygen", "-y", str(cfg.identity)], capture_output=True, text=True).stdout.strip()
    keys.add_recipient(cfg, pub)
    keys.rekey(cfg)  # nothing to rekey
    a = cfg.root / "modules/m/.a.age"
    a.parent.mkdir(parents=True)
    a.write_bytes(secrets.encrypt_bytes(cfg, b"secret"))
    write(cfg.root / ".git/x.age", "ignored")
    before = a.read_bytes()
    keys.rekey(cfg)
    assert a.read_bytes() != before
    assert secrets.decrypt_bytes(secrets.identity_text(cfg), a) == b"secret"
    assert capsys.readouterr().out == "✓ rekeyed modules/m/.a.age\n"
