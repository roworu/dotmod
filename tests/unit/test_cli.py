import ctypes
import fcntl
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import write
from dotmod import cli, hooks, keys, scaffold, secrets

HOOK = '''\
from pathlib import Path
M = Path.home() / "marker"

def install():
    M.write_text("on")

def uninstall():
    M.unlink()
'''


@pytest.fixture(autouse=True)
def no_metadata(monkeypatch):
    """dotmod isn't installed in the unit test env, so its version can't be read from metadata."""
    monkeypatch.setattr(cli, "version", lambda name: "0.0.0")
    monkeypatch.setattr(hooks, "sandbox_ok", lambda: False)  # traced: fast and the same on every host


def dm(repo, *args):
    """Run the cli; returns the exit code (0, or SystemExit's code/message)."""
    sys.argv = ["dotmod", "--repo", str(repo), *args]
    try:
        cli.main()
    except SystemExit as exc:
        return exc.code
    return 0


@pytest.fixture
def repo(repo):
    """The repo with one linked file and a hook in module m, enabled in the default profile."""
    (repo / "dotmod.toml").write_text('[profiles.default]\nmodules = ["m"]\n\n[profiles.child]\nextends = "default"\n')
    write(repo / "modules/m/.mrc", "x")
    write(repo / "modules/m/_hook.py", HOOK)
    write(repo / "modules/other/.orc", "y")
    write(repo / "modules/elsewhere/module.toml", 'platforms = ["plan9"]\n')
    return repo


def test_apply_status_and_remove(repo, home, capsys):
    assert dm(repo, "enable", "elsewhere") == 0
    assert dm(repo, "plan") == 0
    out = capsys.readouterr().out
    assert "+link    ~/.mrc" in out and "skip     elsewhere: platforms ['plan9']" in out and not (home / ".mrc").exists()
    assert dm(repo, "apply", "--yes") == 0
    assert (home / ".mrc").is_symlink() and (home / "marker").read_text() == "on"
    assert ">>> Done!" in capsys.readouterr().out
    assert dm(repo, "apply", "-y") == 0
    assert ">>> Nothing to do" in capsys.readouterr().out
    assert dm(repo, "status") == 0 and capsys.readouterr().out == "clean\n"
    (home / ".mrc").unlink()
    assert dm(repo, "status") == 1 and "missing" in capsys.readouterr().out
    assert dm(repo, "remove") == 0
    assert not (home / "marker").exists() and "All modules removed!" in capsys.readouterr().out


@pytest.mark.parametrize("answer, applied", [("\n", True), ("y\n", True), ("YES\n", True), ("n\n", False), (None, False)])
def test_apply_prompts(repo, home, monkeypatch, answer, applied):
    def ask(prompt):
        if answer is None:
            raise EOFError
        return answer.strip()

    monkeypatch.setattr("builtins.input", ask)
    assert dm(repo, "apply") == (0 if applied else "aborted")
    assert (home / ".mrc").exists() == applied


def test_apply_refuses_conflicts(repo, home):
    write(home / ".mrc", "mine")
    assert dm(repo, "apply", "--yes") == "!!! refusing to overwrite files dotmod doesn't manage"


def test_apply_reports_failing_hooks_and_skips_reinstalling_a_failed_undo(repo, home, capsys):
    assert dm(repo, "apply", "--yes") == 0
    write(repo / "modules/m/_hook.py", HOOK.replace("M.unlink()", "raise RuntimeError('undo')") + "\n# v2\n")
    (hooks._dir(_cfg(repo), "m") / "_hook.py").write_text(
        (repo / "modules/m/_hook.py").read_text())
    code = dm(repo, "apply", "--yes")
    out = capsys.readouterr().out
    assert "skip     m install (its undo failed)" in out
    assert "!!! 2 hook problems:" in code and "m undo: RuntimeError: undo" in code
    assert "m install: skipped, its undo failed" in code and "Fix the hook, then run `dotmod apply` again." in code


def _cfg(repo):
    from dotmod.config import load
    return load(repo, "default")


def test_report(capsys):
    hooks.UNTRACED.add("m")
    cli.report({}, {}, [], "again")
    assert "note: m ran subprocesses" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        cli.report({}, {"h": "boom"}, [], "dotmod x")
    assert exc.value.code.splitlines()[1:] == ["!!! 1 hook problem:", "    h install: boom",
                                               "Fix the hook, then run `dotmod x` again."]


def test_enable_disable(repo, capsys):
    assert dm(repo, "enable", "other") == 0
    assert 'modules = ["m", "other"]' in (repo / "dotmod.toml").read_text()
    assert dm(repo, "disable", "other") == 0
    assert 'modules = ["m"]' in (repo / "dotmod.toml").read_text()
    assert dm(repo, "enable", "nope") == "!!! module 'nope' not found under modules/"
    assert dm(repo, "--profile", "child", "disable", "m") == 0
    assert "m stays enabled: the profile inherits it via extends" in capsys.readouterr().out


def test_new_facts_keys_doctor(repo, monkeypatch, capsys):
    assert dm(repo, "new", "fresh", "--hook") == 0 and (repo / "modules/fresh/_hook.py").exists()
    assert dm(repo, "facts", "set", "gpu", "amd") == 0 and "set fact gpu=amd" in capsys.readouterr().out
    assert dm(repo, "keys", "add-recipient") == 2
    pq = "age1pq1" + "q" * 60
    assert dm(repo, "keys", "add-recipient", pq) == 0 and (repo / "recipients.txt").read_text() == f"{pq}\n"
    assert dm(repo, "keys", "show") == 0 and f"recipient: {pq}" in capsys.readouterr().out
    called = []
    monkeypatch.setattr(scaffold, "doctor", lambda cfg, facts: called.append("doctor"))
    monkeypatch.setattr(keys, "init", lambda cfg: called.append("init"))
    monkeypatch.setattr(keys, "rekey", lambda cfg: called.append("rekey"))
    assert dm(repo, "doctor") == dm(repo, "keys", "init") == dm(repo, "keys", "rekey") == 0
    assert called == ["doctor", "init", "rekey"]


def test_init(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(scaffold, "init", got.append)
    assert dm(tmp_path, "init", str(tmp_path / "x")) == 0 and got == [tmp_path / "x"]


def test_secrets_dispatch(repo, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(secrets, "edit", lambda cfg: calls.append("edit"))
    for name in ("edit_file", "encrypt_file", "cat"):
        monkeypatch.setattr(secrets, name, lambda cfg, f, n=name: calls.append((n, f.name)))
    monkeypatch.setattr(cli, "pull", lambda cfg, f: calls.append(("pull", f.name)))
    assert dm(repo, "secrets", "edit") == 0
    for action in ("edit", "encrypt", "cat", "pull"):
        assert dm(repo, "secrets", action, "f.age") == 0
    assert calls == ["edit", ("edit_file", "f.age"), ("encrypt_file", "f.age"), ("cat", "f.age"), ("pull", "f.age")]
    assert "encrypted f.age -> f.age.age" in capsys.readouterr().out
    assert dm(repo, "secrets", "cat") == 2


def test_hook_command(repo, home, capsys):
    assert dm(repo, "hook", "m", "install") == 0 and (home / "marker").exists()
    assert dm(repo, "hook", "m", "uninstall") == 0 and not (home / "marker").exists()
    assert dm(repo, "hook", "m", "check") == 0
    write(repo / "modules/m/_hook.py", HOOK.replace("M.unlink()", "pass"))
    assert dm(repo, "hook", "m", "check") == 1
    assert dm(repo, "hook", "nope", "install") == "!!! module 'nope' not found under modules/"
    assert dm(repo, "hook", "other", "install") == "!!! module 'other' has no hook"


def test_python_m_dotmod(repo, monkeypatch):
    import runpy
    ran = []
    monkeypatch.setattr(cli, "main", lambda: ran.append(1))
    runpy.run_module("dotmod.__main__", run_name="__main__")
    assert ran == [1]


def test_keyboard_interrupt(repo, monkeypatch, capsys):
    monkeypatch.setattr(cli, "run", lambda a, p: (_ for _ in ()).throw(KeyboardInterrupt))
    assert dm(repo, "status") == 130 and "aborted" in capsys.readouterr().err


# ---- lock ---------------------------------------------------------------------------------------

def test_state_lock_waits_for_another_run(tmp_path, capsys):
    cfg = _cfg_at(tmp_path)
    cfg.state_dir.parent.mkdir(parents=True)
    fd = os.open(cfg.state_dir.parent, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    threading.Timer(0.2, os.close, [fd]).start()
    t0 = time.monotonic()
    with cli.state_lock(cfg):
        assert time.monotonic() - t0 >= 0.15
    assert "Waiting for another dotmod run" in capsys.readouterr().out
    with cli.state_lock(cfg):  # free now: no wait
        pass


def _cfg_at(tmp_path):
    from dotmod.config import Config
    return Config(root=tmp_path, modules=[], state_dir=tmp_path / "state/dotmod")


class Win:
    """Just enough of ctypes.windll for the windows-only paths."""

    def __init__(self, busy=False, admin=False):
        self.calls, self.busy, self.admin = [], busy, admin
        self.kernel32, self.shell32 = self, self

    def CreateMutexW(self, *a):
        return 7

    def WaitForSingleObject(self, h, ms):
        self.calls.append(ms)
        return 0x102 if self.busy and ms == 0 else 0

    def ReleaseMutex(self, h):
        self.calls.append("release")

    def CloseHandle(self, h):
        self.calls.append("close")

    def IsUserAnAdmin(self):
        return self.admin


@pytest.mark.parametrize("busy", [False, True])
def test_state_lock_on_windows(tmp_path, monkeypatch, capsys, busy):
    win = Win(busy)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", win, raising=False)
    with cli.state_lock(_cfg_at(tmp_path)):
        pass
    assert win.calls == [0, *([0xFFFFFFFF] if busy else []), "release", "close"]
    assert ("Waiting" in capsys.readouterr().out) == busy


def test_elevate_if_needed(monkeypatch, capsys):
    cli.elevate_if_needed()  # not windows: nothing
    monkeypatch.setattr(sys, "platform", "win32")
    cli.elevate_if_needed()  # symlinks work: nothing
    monkeypatch.setattr(Path, "symlink_to", lambda self, t: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(ctypes, "windll", Win(admin=True), raising=False)
    cli.elevate_if_needed()  # already admin: let linking report it
    monkeypatch.setattr(ctypes, "windll", Win(admin=False), raising=False)
    ran = []
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd: ran.append(cmd) or type("P", (), {"returncode": 4}))
    monkeypatch.setattr(sys, "argv", ["dotmod", "apply"])
    with pytest.raises(SystemExit) as exc:
        cli.elevate_if_needed()
    assert exc.value.code == 4 and ran[0][0] == "powershell" and '"-m" "dotmod" "apply"' in ran[0][-1]
    assert "relaunching elevated" in capsys.readouterr().out
