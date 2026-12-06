"""What plan/apply/remove print: short plan, hook output set apart, problems listed last."""

import re

from conftest import hook

RAISES = """\
def install() -> None:
    helper()


def helper() -> None:
    raise RuntimeError("boom")


def uninstall() -> None:
    pass
"""

STRAY_CAUGHT = """\
from pathlib import Path

H = Path.home()


def install() -> None:
    (H / "mine").write_text("x")


def uninstall() -> None:
    (H / "mine").unlink(missing_ok=True)
    try:
        (H / "not-mine").write_text("x")
    except OSError as e:
        raise RuntimeError(str(e))
"""

SUBPROCESS = """\
import subprocess


def install() -> None:
    subprocess.run(["true"], check=True)


def uninstall() -> None:
    subprocess.run(["true"], check=True)
"""


def test_plan_shows_home_as_tilde(env):
    env.module("m", {".config/m/f": "x"})
    env.use("m")
    r = env.ok("plan")
    assert r.has("+link", "~/.config/m/f") and str(env.home) not in r.out


def test_force_counts_unchanged_files_instead_of_listing_them(env):
    env.module("m", {".a": "x", ".b": "y"}, hook=hook("h"))
    env.use("m")
    env.apply()
    env.write(env.repo / "modules/m/.c", "z")
    r = env.apply("--force")
    assert (
        r.has("+link", "~/.c")
        and not r.has("+link", "~/.a")
        and not r.has("+link", "~/.b")
    )
    assert "2 unchanged files (--force)" in r.out
    assert (
        r.has("hook", "m rerun")
        and not r.has("hook", "m install")
        and not r.has("hook", "m uninstall")
    )


def test_hook_output_is_indented_under_its_step(env):
    env.module(
        "m",
        hook=hook("h").replace(
            "def install() -> None:\n", "def install() -> None:\n    print('hello')\n"
        ),
    )
    env.use("m")
    r = env.apply()
    assert re.search(r"^install\s+m\n\s+│ hello$", r.out, re.MULTILINE), r.out


def test_failed_install_shows_only_hook_frames_and_is_summed_up_last(env):
    env.module("m", hook=RAISES, toml="live = true\n")
    env.module("ok", hook=hook("ok"))
    env.use("m", "ok")
    r = env.fail("apply", "--yes")
    assert "<string>" not in r.out and "importlib" not in r.out
    assert "in helper" in r.out
    tail = r.out[r.out.index("!!! 1 hook problem") :]
    assert "m install: RuntimeError: boom" in tail and "`dotmod apply`" in tail


def test_stray_undo_shows_no_traceback_and_skips_the_reinstall(env):
    env.module("m", hook=STRAY_CAUGHT, toml="live = true\n")
    env.use("m")
    env.apply()
    r = env.fail("apply", "--yes", "--force")
    assert "Traceback" not in r.out
    assert "m undo: stray write to ~/not-mine" in r.out
    assert "m install: skipped, its undo failed" in r.out
    assert not (env.home / "not-mine").exists()


def test_subprocess_note_is_printed_once(env):
    env.module("m", hook=SUBPROCESS, toml="live = true\n")
    env.use("m")
    env.apply()
    r = env.apply("--force")
    assert r.out.count("ran subprocesses") == 1


def test_remove_lists_problems_last(env):
    env.module("m", hook=STRAY_CAUGHT, toml="live = true\n")
    env.use("m")
    env.apply()
    r = env.fail("remove")
    assert r.out.rstrip().endswith("Fix the hook, then run `dotmod remove` again.")


def test_tool_cache_dirs_in_a_module_are_not_linked(env):
    env.module(
        "m",
        {
            ".config/m/f": "x",
            ".config/m/.ruff_cache/CACHEDIR.TAG": "x",
            ".mypy_cache/x": "x",
            ".pytest_cache/y": "y",
        },
    )
    env.use("m")
    env.apply()
    assert sorted(env.tree()) == [".config", ".config/m", ".config/m/f"]
