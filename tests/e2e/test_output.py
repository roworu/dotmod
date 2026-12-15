"""What plan/apply/remove print: files grouped by module, hook output set apart, problems listed last."""

import re

from conftest import hook

RAISES = """\
def install() -> None:
    helper()


def helper() -> None:
    raise RuntimeError("boom")


def uninstall() -> None:
    raise RuntimeError("undo boom")
"""


def test_plan_shows_home_as_tilde_grouped_by_module(env):
    env.module("m", {".config/m/f": "x"})
    env.module("n", {".n": "x"})
    env.use("m", "n")
    r = env.ok("plan")
    assert r.has("+link", "~/.config/m/f") and str(env.home) not in r.out
    assert re.search(
        r"^Files  2 to change\n  m\n    \+ ~/.config/m/f\n  n\n    \+ ~/.n$",
        r.out,
        re.MULTILINE,
    ), r.out


def test_plan_header_names_the_profile_and_module_count(env):
    env.use("plain", "scripts")
    assert re.search(r"^dotmod · t  2 modules · ", env.ok("plan").out, re.MULTILINE)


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
    assert "2 unchanged files redone (--force)" in r.out
    assert r.has("hook", "m install")


def test_apply_reports_progress_in_short_lines(env):
    env.module(
        "m",
        {".a": "x"},
        hook=hook("h").replace(
            "def install() -> None:\n", "def install() -> None:\n    print('hello')\n"
        ),
    )
    env.use("m")
    r = env.apply()
    assert re.search(
        r"^✓ files 1 linked\n▸ m install\n  │ hello\n✓ m install  \d+\.\ds$",
        r.out,
        re.MULTILINE,
    ), r.out
    assert r.out.rstrip().endswith("✓ done")


def test_failed_install_shows_only_hook_frames_and_is_summed_up_last(env):
    env.module("m", hook=RAISES)
    env.module("ok", hook=hook("ok"))
    env.use("m", "ok")
    r = env.fail("apply", "--yes")
    assert "<string>" not in r.out and "importlib" not in r.out
    assert "in helper" in r.out and "✗ m install failed" in r.out
    tail = r.out[r.out.index("✗ 1 hook failed") :]
    assert "m install: RuntimeError: boom" in tail and "`dotmod apply`" in tail


def test_remove_lists_problems_last(env):
    env.module("m", hook=RAISES.replace("    helper()\n", "    pass\n"))
    env.use("m")
    env.apply()
    r = env.fail("remove")
    assert "m uninstall: RuntimeError: undo boom" in r.out
    assert r.out.rstrip().endswith("fix the hook, then run `dotmod remove` again")


def test_errors_are_one_line(env):
    env.use("ghost")
    r = env.fail("plan")
    assert (
        r.out.strip().splitlines()[-1]
        == "error: module 'ghost' not found under modules/"
    )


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
