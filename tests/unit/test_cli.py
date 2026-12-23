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
    write(repo / "modules/elsewhere/module.toml", '[module]\nos = ["plan9"]\n')
    return repo


def test_apply_status_and_remove(repo, home, capsys):
    toml = repo / "dotmod.toml"
    toml.write_text(toml.read_text().replace('["m"]', '["m", "elsewhere"]'))
    assert dm(repo, "plan") == 0
    out = capsys.readouterr().out
    assert "+ ~/.mrc" in out and "elsewhere skipped: only for plan9" in out and not (home / ".mrc").exists()
    assert dm(repo, "apply", "--yes") == 0
    assert (home / ".mrc").is_symlink() and (home / "marker").read_text() == "on"
    out = capsys.readouterr().out
    assert "✓ files 1 linked" in out and "✓ m install" in out and "✓ done" in out
    assert dm(repo, "apply", "-y") == 0
    assert "✓ nothing to do" in capsys.readouterr().out
    assert dm(repo, "status") == 0 and capsys.readouterr().out == "✓ clean\n"
    (home / ".mrc").unlink()
    assert dm(repo, "status") == 1 and "~/.mrc  missing" in capsys.readouterr().out
    assert dm(repo, "remove") == 0
    assert not (home / "marker").exists() and "✓ files 0 removed" in capsys.readouterr().out


@pytest.mark.parametrize("answer, applied", [("\n", True), ("y\n", True), ("YES\n", True), ("n\n", False), (None, False)])
def test_apply_prompts(repo, home, monkeypatch, answer, applied):
    def ask(prompt):
        if answer is None:
            raise EOFError
        return answer.strip()

    monkeypatch.setattr("builtins.input", ask)
    assert dm(repo, "apply") == (0 if applied else "aborted")
    assert (home / ".mrc").exists() == applied


def test_apply_refuses_conflicts_unless_adopting(repo, home):
    write(home / ".mrc", "mine")
    assert dm(repo, "apply", "--yes") == "error: refusing to overwrite files dotmod doesn't manage (see Conflicts)"
    assert dm(repo, "apply", "--yes", "--adopt") == 0
    assert (home / ".mrc").is_symlink() and (repo / "modules/m/.mrc").read_text() == "mine"


def test_apply_reports_failing_hooks_last_and_retries_them(repo, home, capsys):
    write(repo / "modules/m/_hook.py", "def install():\n    raise RuntimeError('boom')\n")
    assert dm(repo, "apply", "--yes") == 1
    out = capsys.readouterr().out
    assert (home / ".mrc").is_symlink()  # files go first
    assert out.rstrip().splitlines()[-3:] == ["✗ 1 hook failed", "    m install: RuntimeError: boom",
                                               "  fix the hook, then run `dotmod apply` again"]
    write(repo / "modules/m/_hook.py", HOOK)
    assert dm(repo, "plan") == 0 and "▸ m  install" in capsys.readouterr().out


def test_force_reruns_hooks(repo, home, capsys):
    assert dm(repo, "apply", "--yes") == 0
    (home / "marker").unlink()
    assert dm(repo, "apply", "--yes", "--force") == 0
    assert (home / "marker").exists() and "1 unchanged file redone (--force)" in capsys.readouterr().out


def test_every_apply_hook_reruns_without_asking(repo, home, monkeypatch, capsys):
    write(repo / "modules/m/module.toml", "[hook]\nevery_apply = true\n")
    assert dm(repo, "apply", "--yes") == 0
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("asked although only every_apply hooks run"))
    (home / "marker").unlink()
    capsys.readouterr()
    assert dm(repo, "apply") == 0 and (home / "marker").exists()
    out = capsys.readouterr().out
    assert "▸ m  install, every apply" in out and "nothing to do" not in out
    assert dm(repo, "plan") == 0 and "▸ m  install, every apply" in capsys.readouterr().out


def test_every_apply_still_asks_when_files_change(repo, home, monkeypatch):
    write(repo / "modules/m/module.toml", "[hook]\nevery_apply = true\n")
    assert dm(repo, "apply", "--yes") == 0
    write(repo / "modules/m/.new", "x")
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert dm(repo, "apply") == "aborted" and not (home / ".new").exists()


def test_profile_table_turns_every_apply_off(repo, home, capsys):
    write(repo / "modules/m/module.toml", "[hook]\nevery_apply = true\n[profile.child.hook]\nevery_apply = false\n")
    assert dm(repo, "--profile", "child", "apply", "--yes") == 0
    capsys.readouterr()
    assert dm(repo, "--profile", "child", "apply", "--yes") == 0 and "nothing to do" in capsys.readouterr().out


def test_new_keys_doctor(repo, monkeypatch, capsys):
    assert dm(repo, "new", "fresh", "--hook") == 0 and (repo / "modules/fresh/_hook.py").exists()
    assert dm(repo, "keys", "add-recipient") == 2
    pq = "age1pq1" + "q" * 60
    assert dm(repo, "keys", "add-recipient", pq) == 0 and (repo / "recipients.txt").read_text() == f"{pq}\n"
    assert dm(repo, "keys", "show") == 0 and f"recipient: {pq}" in capsys.readouterr().out
    called = []
    monkeypatch.setattr(scaffold, "doctor", lambda cfg: called.append("doctor"))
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


def test_hook_command(repo, home):
    assert dm(repo, "hook", "m", "install") == 0 and (home / "marker").exists()
    assert dm(repo, "hook", "m", "uninstall") == 0 and not (home / "marker").exists()
    assert dm(repo, "hook", "m", "uninstall") == 1  # marker already gone: M.unlink() raises
    assert dm(repo, "hook", "nope", "install") == "error: module 'nope' not found under modules/"
    assert dm(repo, "hook", "other", "install") == "error: module 'other' has no hook"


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
    assert "waiting for another dotmod run" in capsys.readouterr().out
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
    assert ("waiting" in capsys.readouterr().out) == busy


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
