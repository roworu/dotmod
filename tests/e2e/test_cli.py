import importlib.metadata
import re
import subprocess
import sys

from conftest import counting_hook

COMMANDS = ["init", "new", "enable", "disable", "plan", "apply", "status", "doctor", "remove",
            "keys", "secrets", "hook"]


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
    r = env.dm("apply", answers=[(r"\[Y/n\]", "n")])
    assert not r.ok
    assert env.tree() == {}


def test_apply_prompt_yes_applies(env):
    env.use("plain")
    env.ok("apply", answers=[(r"\[Y/n\]", "y")])
    assert env.is_link_to_repo(".config/plain/config", "plain")


def test_version_flag_prints_the_installed_version(env):
    r = env.ok("--version", profile=None)
    assert importlib.metadata.version("dotmod") in r.out


def test_apply_without_force_has_nothing_to_do_after_apply(env):
    env.module("m", {".f": "x"}, hook=counting_hook())
    env.use("m")
    env.apply()
    assert "✓ nothing to do" in env.apply().out


def test_force_relinks_files_and_reruns_hooks(env):
    env.module("m", {".f": "x"}, hook=counting_hook())
    env.use("m")
    env.apply()
    r = env.apply("--force")
    assert "1 unchanged file redone (--force)" in r.out and r.has("hook", "m install")
    assert re.search(r"^✓ m install", r.out, re.M) and "uninstall" not in r.out
    assert env.is_link_to_repo(".f", "m")
    assert (env.home / ".cache/count/calls").read_text() == "install\ninstall\n"


def test_force_rerenders_secret_files(env):
    env.use("templated")
    env.with_keys({"API_TOKEN": "tok-123", "HOST": "example.org"})
    env.apply(passphrase=True)
    app = env.home / ".config/templated/app.toml"
    before = app.stat().st_mtime_ns
    r = env.apply("--force", passphrase=True)
    assert "unchanged files redone (--force)" in r.out and app.stat().st_mtime_ns > before


def test_force_still_refuses_to_overwrite_foreign_files(env):
    env.module("m", {".f": "x"})
    env.use("m")
    env.write(env.home / ".f", "mine")
    env.fail("apply", "--yes", "--force")
    assert (env.home / ".f").read_text() == "mine"


def test_adopt_takes_over_foreign_files(env):
    env.module("m", {".f": "repo"})
    env.use("m")
    env.write(env.home / ".f", "mine")
    r = env.apply("--adopt")
    assert "moved into the repo" in r.out and env.is_link_to_repo(".f", "m")
    assert (env.repo / "modules/m/.f").read_text() == "mine"
