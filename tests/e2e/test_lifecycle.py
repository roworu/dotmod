"""What happens when things go wrong around dotmod: interruptions, lost or damaged state, a moved repo,
two runs at once, and the stripped-down environments of cron jobs and ssh sessions."""

import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from conftest import PASS_RE, hook
from test_hooks import marker


def no_crash(r) -> None:
    assert "Traceback" not in r.out, r.out


def state_json(env):
    return next(p for p in env.state_files() if p.name == "state.json")


# ---- interruptions ---------------------------------------------------------------------------------

KILLER = '''\
import os
import signal
from pathlib import Path

D = Path.home() / ".cache" / "{name}"


def install() -> None:
    D.mkdir(parents=True, exist_ok=True)
    (D / "marker").write_text("half")
    os.kill(os.getppid(), signal.SIGKILL)


def uninstall() -> None:
    (D / "marker").unlink(missing_ok=True)
    for d in (D, D.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''


def test_dotmod_killed_during_a_hook_leaves_state_that_the_next_apply_repairs(env):
    env.module("m", {".f": "x"}, hook=KILLER.format(name="h"), toml="live = true\n")
    env.use("m")
    r = env.dm("apply", "--yes")
    assert not r.ok
    assert env.is_link_to_repo(".f", "m")  # files came first and stay recorded
    no_crash(env.dm("status"))
    env.write(env.repo / "modules/m/_hook.py", hook("h"))
    env.apply()
    assert marker(env).read_text() == "on\n"
    env.ok("remove")
    assert env.tree() == {}


def test_killed_second_hook_leaves_the_first_recorded_and_only_the_second_pending(env):
    env.module("a", hook=hook("a"), toml="live = true\n")
    env.module("b", hook=KILLER.format(name="b"), toml="live = true\n")
    env.use("a", "b")
    env.dm("apply", "--yes")
    r = env.ok("plan")
    assert r.has("hook", "b install") and not r.has("hook", "a install")


def test_killed_during_remove_is_finished_by_running_remove_again(env):
    src = '''\
import os
import signal
from pathlib import Path

D = Path.home() / ".cache" / "kr"
KILL = Path.home() / ".cache" / "kill-me"


def install() -> None:
    D.mkdir(parents=True, exist_ok=True)
    (D / "marker").write_text("on")


def uninstall() -> None:
    (D / "marker").unlink(missing_ok=True)
    if KILL.exists():
        os.kill(os.getppid(), signal.SIGKILL)
    for d in (D, D.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''
    env.module("m", {".f": "x"}, hook=src, toml="live = true\n")
    env.use("m")
    env.apply()
    env.write(env.home / ".cache/kill-me", "")
    env.dm("remove")
    (env.home / ".cache/kill-me").unlink()
    env.ok("remove")
    assert env.tree() == {}


def test_ctrl_c_at_the_passphrase_prompt_changes_nothing(env):
    env.with_keys({"TOKEN": "s3cret"})
    env.module("m", {".config/app/conf": "t={{TOKEN}}\n"})
    env.use("m", "plain")
    r = env.dm("apply", "--yes", answers=[(PASS_RE, "\x03")])
    assert not r.ok
    assert env.tree() == {} and not env.everything_on_disk(b"s3cret")


# ---- state ------------------------------------------------------------------------------------------

def test_state_deleted_after_apply_never_costs_the_users_files(env):
    env.use("plain", "scripts")
    env.apply()
    shutil.rmtree(env.state)
    env.state.mkdir()
    r = env.dm("apply", "--yes")
    no_crash(r)
    assert env.is_link_to_repo(".config/plain/config", "plain")


def test_state_deleted_after_apply_is_recovered_by_the_next_apply(env):
    env.use("plain", "scripts")
    env.apply()
    shutil.rmtree(env.state)
    env.state.mkdir()
    env.apply()
    env.ok("remove")
    assert set(env.tree().values()) <= {"dir"}  # dirs dotmod can no longer know it made stay


@pytest.mark.parametrize("damage", ["truncated", "empty", "not-json", "wrong-shape"])
def test_a_damaged_state_file_is_a_clean_error_that_names_it(env, damage):
    env.use("plain")
    env.apply()
    path = state_json(env)
    original = path.read_text()
    path.write_text({"truncated": original[: len(original) // 2], "empty": "", "not-json": "<<<",
                     "wrong-shape": json.dumps(["a", "list"])}[damage])
    r = env.dm("plan")
    no_crash(r)
    assert not r.ok and "state" in r.out.lower()
    assert env.is_link_to_repo(".config/plain/config", "plain")


# ---- a moved repo -----------------------------------------------------------------------------------

def test_after_moving_the_repo_status_reports_it_and_remove_still_cleans_up(env):
    env.use("plain", "hooked")
    env.apply()
    new = env.root / "moved-repo"
    shutil.move(env.repo, new)
    r = env.dm("status", repo=new, cwd=new)
    assert not r.ok and "broken" in r.out
    env.ok("remove", repo=new, cwd=new)
    assert env.tree() == {}


def test_after_moving_the_repo_apply_from_the_new_place_repoints_the_links(env):
    env.use("plain")
    env.apply()
    new = env.root / "moved-repo"
    shutil.move(env.repo, new)
    env.apply(repo=new, cwd=new)
    assert (env.home / ".config/plain/config").resolve() == new / "modules/plain/.config/plain/config"


def test_running_from_inside_a_symlink_to_the_repo_finds_the_repo(env):
    os.symlink(env.repo, env.root / "dots")
    env.use("plain")
    env.apply(cwd=env.root / "dots/modules/plain")
    assert env.is_link_to_repo(".config/plain/config", "plain")


# ---- two runs at once ---------------------------------------------------------------------------------

# open: nothing serializes runs, so two applies read/write state.json at once. needs a lock that survives
# a killed process (flock, not a lock file) and works on windows too
@pytest.mark.xfail(reason="GAP: no lock, two concurrent applies race on state.json (traceback in one of them)", strict=False)
def test_two_applies_at_once_leave_consistent_state(env):
    slow = hook("slow").replace("def install() -> None:", "def install() -> None:\n    __import__('time').sleep(2)")
    env.module("m", {".f": "x"}, hook=slow, toml="live = true\n")
    env.use("m", "plain")
    cmd = [env.exe, "--profile", "t", "--repo", str(env.repo), "apply", "--yes"]
    procs = [subprocess.Popen(cmd, env=env.vars, cwd=env.repo, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in range(2)]
    outs = [p.communicate(timeout=60)[0] for p in procs]
    assert all("Traceback" not in o for o in outs), outs
    assert not env.ok("plan").plan()
    assert env.dm("status").ok
    env.ok("remove")
    assert env.tree() == {}


# ---- stripped-down environments (cron, systemd user units, ssh commands) -------------------------------

def test_a_cron_like_environment_without_xdg_variables_or_a_locale(env):
    for var in ("XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "LANG", "USER", "LOGNAME", "TMPDIR"):
        env.vars.pop(var, None)
    env.use("plain", "scripts")
    env.apply()
    assert (env.home / ".local/state/dotmod").is_dir()
    env.ok("remove")
    assert not (env.home / ".local/state/dotmod/state.json").exists()


@pytest.mark.parametrize("live", [True, pytest.param(False, marks=pytest.mark.usefixtures("bwrap"))], ids=["live", "sandboxed"])
def test_the_c_locale_does_not_break_unicode_names_or_hook_output(env, live):
    env.module("m", {".config/m/ünï-✓": "x"},
               hook=hook("h") + '\nprint("done ✓ ünï")\n', toml="live = true\n" if live else None)
    env.use("m")
    r = env.apply(env={"LANG": "C", "LC_ALL": "C", "PYTHONIOENCODING": ""})
    no_crash(r)
    assert r.ok and (env.home / ".config/m/ünï-✓").is_symlink()
    env.ok("remove", env={"LANG": "C", "LC_ALL": "C"})
    assert env.tree() == {}


def test_a_missing_tmpdir_does_not_stop_sandboxed_hooks(env, bwrap):
    env.module("m", hook=hook("h"))
    env.use("m")
    env.apply(env={"TMPDIR": "/nonexistent/tmp"})
    assert marker(env).exists()


def test_a_minimal_path_is_enough_for_plain_files(env):
    env.vars["PATH"] = "/usr/bin:/bin"
    env.use("plain", "scripts")
    env.apply()
    assert env.is_link_to_repo(".config/plain/config", "plain")
    env.ok("remove")
    assert env.tree() == {}
