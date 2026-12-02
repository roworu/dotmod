import importlib.metadata
import subprocess
import sys

COMMANDS = ["init", "new", "enable", "disable", "plan", "apply", "status", "doctor", "remove",
            "keys", "secrets", "hook", "facts"]


def test_help_lists_every_command(env):
    out = env.ok("--help", profile=None).out
    for c in COMMANDS:
        assert c in out


def test_no_command_is_a_usage_error(env):
    assert env.fail(profile=None).code != 0


def test_unknown_command_fails(env):
    assert env.fail("frobnicate", profile=None).code != 0


def test_python_dash_m_is_the_same_cli(env):
    p = subprocess.run([sys.executable, "-m", "dotmod", "--help"], env=env.vars, capture_output=True, text=True)
    assert p.returncode == 0 and "apply" in p.stdout


def test_no_runtime_python_dependencies():
    assert not importlib.metadata.requires("dotmod")


def test_apply_without_yes_and_no_tty_aborts_without_changes(env):
    env.use("plain")
    r = env.dm("apply")
    assert not r.ok
    assert env.tree() == {}


def test_apply_prompt_no_aborts(env):
    env.use("plain")
    r = env.dm("apply", answers=[(r"\[y/N\]", "n")])
    assert not r.ok
    assert env.tree() == {}


def test_apply_prompt_yes_applies(env):
    env.use("plain")
    env.ok("apply", answers=[(r"\[y/N\]", "y")])
    assert env.is_link_to_repo(".config/plain/config", "plain")
