import sys

import pytest

from conftest import write
from dotmod import hooks
from dotmod.config import DotmodError
from dotmod.link import read_state, write_state
from dotmod.module import load_module

HOOK = '''\
import os
from pathlib import Path
M = Path.home() / "marker"

def install():
    print("hi from", os.environ["DOTMOD_MODULE_DIR"], os.environ["DOTMOD_PROFILE"])
    M.write_text("on")

def uninstall():
    M.unlink()
'''


def mod(cfg, name="m", body=HOOK):
    write(cfg.modules_dir / name / "_hook.py", body)
    return load_module(cfg, name)


def test_digest_follows_the_source(cfg):
    m = mod(cfg)
    d = hooks.digest(m)
    assert d == hooks.digest(m)
    write(m.hook, HOOK + "# edit\n")
    assert hooks.digest(m) != d


def test_run_shows_output_and_passes_the_env(cfg, home, capsys):
    m = mod(cfg)
    assert hooks.run(cfg, m, "install") == ""
    out = capsys.readouterr().out
    assert f"  │ hi from {m.hook.parent} default\n" in out and "✓ m install" in out
    assert (home / "marker").read_text() == "on"


def test_run_returns_the_last_line_and_shows_only_hook_frames(cfg, capsys):
    m = mod(cfg, body="def install():\n    raise ValueError('nope')\n")
    assert hooks.run(cfg, m, "install") == "ValueError: nope"
    out = capsys.readouterr().out
    assert "✗ m install failed" in out and "<string>" not in out and "_hook.py\", line 2" in out


def test_run_exit_codes_and_a_missing_function(cfg):
    assert hooks.run(cfg, mod(cfg, body="import sys\ndef install():\n    sys.exit(0)\n"), "install") == ""
    assert hooks.run(cfg, mod(cfg, body="import sys\ndef install():\n    sys.exit(3)\n"), "install")
    m = mod(cfg, body="")
    assert hooks.run(cfg, m, "uninstall") == ""  # optional
    assert hooks.run(cfg, m, "install").endswith("defines no install()")


def test_install_records_before_running_and_the_hash_after(cfg, home):
    good, bad = mod(cfg, "good"), mod(cfg, "bad", "def install():\n    raise SystemExit('x')\n")
    assert hooks.install(cfg, [good, bad]) == {"bad": "x"}
    assert read_state(cfg)["hooks"] == {"good": hooks.digest(good), "bad": ""}


def test_uninstall_forgets_on_success_and_keeps_a_failure(cfg, home, capsys):
    m = mod(cfg)
    hooks.install(cfg, [m])
    state = read_state(cfg)
    state["hooks"]["gone"] = "x"
    write_state(cfg, state)
    assert hooks.uninstall(cfg, ["m", "gone"]) == {}
    assert "gone: hook is gone from the repo" in capsys.readouterr().out
    assert read_state(cfg)["hooks"] == {} and not (home / "marker").exists()
    write_state(cfg, {"files": {}, "hooks": {"m": "1"}})
    assert "FileNotFoundError" in hooks.uninstall(cfg, ["m"])["m"]
    assert read_state(cfg)["hooks"] == {"m": "1"}


def test_environ_restores_the_users_ld_library_path(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/bundle")
    assert hooks._environ()["LD_LIBRARY_PATH"] == "/bundle"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert "LD_LIBRARY_PATH" not in hooks._environ()
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/user")
    env = hooks._environ()
    assert env["LD_LIBRARY_PATH"] == "/user" and "LD_LIBRARY_PATH_ORIG" not in env


def test_python_when_frozen(monkeypatch, tmp_path):
    assert hooks.python() == sys.executable
    hooks.python.cache_clear()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(DotmodError, match="python >= 3.11"):
        hooks.python()
    hooks.python.cache_clear()
    write(tmp_path / "python3", f"#!/bin/sh\nexec {sys.executable} \"$@\"\n", 0o755)
    assert hooks.python() == str(tmp_path / "python3")


SH_HOOK = '''\
M=~/marker
install() { echo "hi from $DOTMOD_MODULE_DIR $DOTMOD_PROFILE"; echo on > "$M"; }
uninstall() { rm "$M"; }
'''


def sh_mod(cfg, body=SH_HOOK):
    write(cfg.modules_dir / "s" / "_hook.sh", body)
    return load_module(cfg, "s")


def test_bash_hook_runs_install_and_uninstall(cfg, home, capsys):
    m = sh_mod(cfg)
    assert hooks.run(cfg, m, "install") == ""
    out = capsys.readouterr().out
    assert f"  │ hi from {m.hook.parent} default\n" in out and "✓ s install" in out
    assert (home / "marker").read_text() == "on\n"
    assert hooks.run(cfg, m, "uninstall") == "" and not (home / "marker").exists()


def test_bash_hook_fails_on_any_failing_command(cfg, capsys):
    m = sh_mod(cfg, 'install() { echo before; false; echo after; }\n')
    assert hooks.run(cfg, m, "install") == "before"
    assert "after" not in capsys.readouterr().out
    assert hooks.run(cfg, sh_mod(cfg, 'install() { exit 3; }\n'), "install") == "install() failed"


def test_bash_hook_missing_functions(cfg):
    m = sh_mod(cfg, "x=1\n")
    assert hooks.run(cfg, m, "uninstall") == ""  # optional
    assert hooks.run(cfg, m, "install").endswith("defines no install()")


def test_bash_hook_needs_bash(cfg, monkeypatch):
    monkeypatch.setattr(hooks.shutil, "which", lambda name: None)
    with pytest.raises(DotmodError, match="needs bash"):
        hooks.run(cfg, sh_mod(cfg), "install")
