import subprocess

import pytest

from conftest import write
from dotmod import hooks, keys, scaffold, secrets
from dotmod.config import DotmodError, load
from dotmod.facts import Facts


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
    assert (cfg.modules_dir / "plain/module.toml").read_text() == 'description = "plain"\n'
    assert not (cfg.modules_dir / "plain/_hook.py").exists()
    script = cfg.modules_dir / "hooked/_hook.py"
    hooks.validate("hooked", script)
    assert hooks.lint(script) == []
    with pytest.raises(DotmodError, match="'plain' already exists"):
        scaffold.new(cfg, "plain", False)


@pytest.fixture
def doctored(cfg, monkeypatch, tmp_path):
    age = write(tmp_path / "bin/age", '#!/bin/sh\necho "v1.3.1"\n', 0o755)
    monkeypatch.setenv("DOTMOD_AGE", str(age))
    return cfg


def test_doctor_reports_age_tools_and_hooks(doctored, monkeypatch, capsys):
    cfg = doctored
    cfg.classic = True
    write(cfg.modules_dir / "a/module.toml", 'requires = ["sh", "surely-missing-tool"]\nlive = true\n')
    write(cfg.modules_dir / "a/_hook.py", "def install(): pass\ndef uninstall(): pass\n")
    write(cfg.modules_dir / "b/_hook.py", "def install(): pass\ndef uninstall(): pass\n")
    cfg.modules = ["a", "b"]
    checked = []
    monkeypatch.setattr(hooks, "sandbox_ok", lambda: False)
    monkeypatch.setattr(hooks, "sandbox_problem", lambda: "no bwrap")
    monkeypatch.setattr(hooks, "check", lambda c, f, e, o: checked.append(f) or True)
    scaffold.doctor(cfg, Facts(cfg, []))
    out = capsys.readouterr().out
    assert "(v1.3.1)" in out and "classic" in out and "bwrap sandbox unavailable (no bwrap)" in out
    assert "module a requires surely-missing-tool" in out and "requires sh" not in out
    assert "hook a is live" in out and checked == []
    monkeypatch.setattr(hooks, "sandbox_ok", lambda: True)
    cfg.classic = False
    scaffold.doctor(cfg, Facts(cfg, []))
    assert checked == ["b"] and "classic" not in capsys.readouterr().out
    monkeypatch.setattr(hooks, "check", lambda c, f, e, o: False)
    with pytest.raises(DotmodError, match="round-trip check failed"):
        scaffold.doctor(cfg, Facts(cfg, []))


def test_doctor_without_age(cfg, monkeypatch, tmp_path):
    monkeypatch.setenv("DOTMOD_AGE", str(tmp_path / "missing"))
    with pytest.raises(DotmodError, match="^DOTMOD_AGE=.* is not a file$"):
        scaffold.doctor(cfg, Facts(cfg, []))
    secrets.age_bin.cache_clear()
