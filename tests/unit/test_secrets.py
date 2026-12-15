import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import write
from dotmod import secrets
from dotmod.config import DotmodError

needs_age = pytest.mark.skipif(not (shutil.which("age") and shutil.which("age-keygen")), reason="needs age")


def fake_bin(path: Path, script: str) -> Path:
    """An executable shell script."""
    return write(path, "#!/bin/sh\n" + script, 0o755)


@pytest.fixture
def keyed(cfg):
    """cfg with a plain (unprotected) pq identity and its recipient."""
    cfg.identity.parent.mkdir(parents=True)
    subprocess.run(["age-keygen", "-pq", "-o", str(cfg.identity)], check=True, capture_output=True)
    pub = subprocess.run(["age-keygen", "-y", str(cfg.identity)], check=True, capture_output=True, text=True)
    cfg.recipients.write_text(pub.stdout)
    cfg.secrets_file = cfg.root / "secrets.env.age"
    return cfg


def test_parse():
    assert secrets._parse("# c\n\nA = 1\nB=x=y\n  C=  \n") == {"A": "1", "B": "x=y", "C": ""}


def test_placeholder_re():
    assert secrets.PLACEHOLDER_RE.findall("{{A}} {{ b_1 }} {{1x}} {{a-b}}") == ["A", "b_1"]


# ---- finding age ------------------------------------------------------------------------------

def test_age_bin_from_env(monkeypatch, tmp_path):
    age = fake_bin(tmp_path / "age", 'echo "v1.3.0"\n')
    monkeypatch.setenv("DOTMOD_AGE", str(age))
    assert secrets.age_bin() == str(age)


def test_age_bin_env_must_be_a_file(monkeypatch, tmp_path):
    monkeypatch.setenv("DOTMOD_AGE", str(tmp_path / "nope"))
    with pytest.raises(DotmodError, match="is not a file"):
        secrets.age_bin()


@pytest.mark.parametrize("version, ok", [("v1.2.9", False), ("weird", False), ("", False), ("1.10.0", True)])
def test_age_bin_version_check(monkeypatch, tmp_path, version, ok):
    monkeypatch.setenv("DOTMOD_AGE", str(fake_bin(tmp_path / "age", f'echo "{version}"\n')))
    if ok:
        assert secrets.age_bin()
    else:
        with pytest.raises(DotmodError, match="need age >= 1.3.0"):
            secrets.age_bin()


def test_age_bin_bundled_then_path(monkeypatch, tmp_path):
    bundled = fake_bin(tmp_path / "bundle/bin/age", 'echo "v1.3.1"\n')
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    assert secrets.age_bin() == str(bundled)
    secrets.age_bin.cache_clear()
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "none"))
    monkeypatch.setattr(shutil, "which", lambda name, path=None: None)
    with pytest.raises(DotmodError, match="age not found"):
        secrets.age_bin()


def test_keygen_bin(monkeypatch, tmp_path):
    age = fake_bin(tmp_path / "bin/age", 'echo "v1.3.1"\n')
    keygen = fake_bin(tmp_path / "bin/age-keygen", "")
    monkeypatch.setenv("DOTMOD_AGE", str(age))
    assert secrets.keygen_bin() == str(keygen)
    keygen.unlink()
    monkeypatch.setattr(shutil, "which", lambda name, path=None: None)
    with pytest.raises(DotmodError, match="age-keygen not found"):
        secrets.keygen_bin()


# ---- identity ---------------------------------------------------------------------------------

def test_identity_missing(cfg):
    with pytest.raises(DotmodError, match="run `dotmod keys init`"):
        secrets.identity_text(cfg)


def test_identity_plain_is_read_once(cfg):
    write(cfg.identity, "KEY")
    assert secrets.identity_text(cfg) == "KEY"
    cfg.identity.write_text("OTHER")
    assert secrets.identity_text(cfg) == "KEY"


def test_identity_protected_is_unlocked_by_age(cfg, monkeypatch, tmp_path, capsys):
    write(cfg.identity, "age-encryption.org/v1\n...")
    age = fake_bin(tmp_path / "age", 'if [ "$1" = --version ]; then echo v1.3.1; else echo UNLOCKED; fi\n')
    monkeypatch.setenv("DOTMOD_AGE", str(age))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    assert secrets._load_identity(cfg) == "UNLOCKED\n" and capsys.readouterr().err == ""
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    assert secrets.identity_text(cfg) == "UNLOCKED\n"
    assert capsys.readouterr().err == "\n"


def test_identity_protected_wrong_passphrase(cfg, monkeypatch, tmp_path):
    write(cfg.identity, "age-encryption.org/v1\n...")
    age = fake_bin(tmp_path / "age", '[ "$1" = --version ] && echo v1.3.1 && exit 0; exit 1\n')
    monkeypatch.setenv("DOTMOD_AGE", str(age))
    with pytest.raises(DotmodError, match="wrong passphrase"):
        secrets.identity_text(cfg)


# ---- encrypt / decrypt with real age -----------------------------------------------------------

@needs_age
def test_round_trip(keyed, tmp_path, capsys):
    assert secrets.decrypt(keyed) == {}
    keyed.secrets_file.write_bytes(secrets.encrypt_bytes(keyed, b"A=1\nB=2\n"))
    assert secrets.decrypt(keyed) == {"A": "1", "B": "2"}
    plain = write(tmp_path / "f.txt", "hello")
    secrets.encrypt_file(keyed, plain)
    assert not plain.exists()
    secrets.cat(keyed, tmp_path / "f.txt.age")
    assert capsys.readouterr().out == "hello"


def test_decrypt_without_a_secrets_file(cfg):
    assert secrets.decrypt(cfg) == {}


@needs_age
def test_decrypt_and_encrypt_failures(keyed, tmp_path):
    bad = write(tmp_path / "bad.age", "not age")
    with pytest.raises(DotmodError, match="cannot decrypt"):
        secrets.decrypt_bytes(secrets.identity_text(keyed), bad)
    keyed.recipients.write_text("garbage\n")
    with pytest.raises(DotmodError, match="encryption failed"):
        secrets.encrypt_bytes(keyed, b"x")


# ---- editing ----------------------------------------------------------------------------------

def editor(monkeypatch, tmp_path, script: str) -> None:
    monkeypatch.setattr(secrets, "EDITOR", str(fake_bin(tmp_path / "editor", script)))


@needs_age
def test_edit_creates_updates_and_keeps(keyed, monkeypatch, tmp_path, capsys):
    editor(monkeypatch, tmp_path, 'printf "A=1\\n" > "$1"\n')
    secrets.edit(keyed)
    assert secrets.decrypt(keyed) == {"A": "1"} and "encrypted ->" in capsys.readouterr().out
    before = keyed.secrets_file.read_bytes()
    secrets.edit(keyed)  # same content: the file isn't rewritten
    assert keyed.secrets_file.read_bytes() == before and "no changes" in capsys.readouterr().out
    editor(monkeypatch, tmp_path, 'printf "# empty\\n" > "$1"\n')
    secrets.edit(keyed)
    assert "no values left" in capsys.readouterr().out and secrets.decrypt(keyed) == {"A": "1"}


def test_edit_needs_a_secrets_section(cfg):
    with pytest.raises(DotmodError, match=r"no \[secrets\] section"):
        secrets.edit(cfg)


def test_failed_editor_changes_nothing_and_removes_the_temp_file(monkeypatch, tmp_path):
    seen = tmp_path / "seen"
    editor(monkeypatch, tmp_path, f'echo "$1" > {seen}; exit 3\n')
    with pytest.raises(DotmodError, match="editor failed"):
        secrets._edit_bytes(b"x", ".env")
    assert not Path(seen.read_text().strip()).exists()


@needs_age
def test_edit_file(keyed, monkeypatch, tmp_path):
    f = tmp_path / "conf.toml.age"
    f.write_bytes(secrets.encrypt_bytes(keyed, b"a = 1\n"))
    editor(monkeypatch, tmp_path, 'case "$1" in *.toml) echo "b = 2" > "$1";; *) exit 1;; esac\n')
    secrets.edit_file(keyed, f)
    assert secrets.decrypt_bytes(secrets.identity_text(keyed), f) == b"b = 2\n"
    before = f.read_bytes()
    editor(monkeypatch, tmp_path, "true\n")
    secrets.edit_file(keyed, f)
    assert f.read_bytes() == before
