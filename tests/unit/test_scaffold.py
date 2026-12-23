import subprocess

import pytest

from conftest import write
from dotmod import keys, scaffold, secrets
from dotmod.config import DotmodError, load


def test_init_scaffolds_a_repo_and_wires_git(tmp_path, monkeypatch, capsys):
    made = []
    monkeypatch.setattr(keys, "init", lambda cfg: made.append(cfg.identity))
    root = tmp_path / "dots"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    scaffold.init(root)
    assert (root / "modules/example/.config/example/config").read_text() == "# managed by dotmod\n"
    assert load(root, "default").modules == ["example"]
    assert (root / ".gitattributes").read_text() == "*.age diff=age\n"
    assert subprocess.run(["git", "-C", str(root), "config", "diff.age.textconv"], capture_output=True,
                          text=True).stdout.strip() == "dotmod secrets cat"
    assert len(made) == 1 and "initialized" in capsys.readouterr().out
    with pytest.raises(DotmodError, match="already has a dotmod.toml"):
        scaffold.init(root)


def test_init_keeps_an_existing_identity_and_skips_git(tmp_path, home, monkeypatch):
    write(home / ".local/share/dotmod/identity.age", "x")
    monkeypatch.setattr(keys, "init", lambda cfg: pytest.fail("must not make a second identity"))
    scaffold.init(tmp_path / "dots")
    assert not (tmp_path / "dots/.gitattributes").exists()


def test_new(cfg):
    scaffold.new(cfg, "plain", False)
    scaffold.new(cfg, "hooked", True)
    assert (cfg.modules_dir / "plain/module.toml").read_text() == '[module]\ndescription = "plain"\n'
    assert not (cfg.modules_dir / "plain/_hook.py").exists()
    script = cfg.modules_dir / "hooked/_hook.py"
    assert "def install() -> None:" in script.read_text()
    with pytest.raises(DotmodError, match="'plain' already exists"):
        scaffold.new(cfg, "plain", False)


@pytest.fixture
def doctored(cfg, monkeypatch, tmp_path):
    age = write(tmp_path / "bin/age", '#!/bin/sh\necho "v1.3.1"\n', 0o755)
    monkeypatch.setenv("DOTMOD_AGE", str(age))
    return cfg


def test_doctor_reports_age_python_and_tools(doctored, monkeypatch, capsys):
    cfg = doctored
    cfg.classic = True
    write(cfg.modules_dir / "a/module.toml", '[deps]\ntools = ["sh", "surely-missing-tool"]\n')
    write(cfg.modules_dir / "a/_hook.py", "def install(): pass\n")
    write(cfg.modules_dir / "b/module.toml", '[module]\nos = ["plan9"]\n')
    cfg.modules = ["a", "b"]
    scaffold.doctor(cfg)
    out = capsys.readouterr().out
    assert "✓ age v1.3.1" in out and "classic" in out and "profile default: 1 module" in out
    assert "b skipped: only for plan9" in out and "python for hooks" in out
    assert "! a requires surely-missing-tool, not found" in out and "requires sh" not in out


def test_doctor_without_age(cfg, monkeypatch, tmp_path):
    monkeypatch.setenv("DOTMOD_AGE", str(tmp_path / "missing"))
    with pytest.raises(DotmodError, match="^DOTMOD_AGE=.* is not a file$"):
        scaffold.doctor(cfg)
    secrets.age_bin.cache_clear()
