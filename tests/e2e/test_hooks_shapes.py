"""Shapes hooks take in real repos: facts, parts, helpers, modes, symlinks, bulk files, odd output and exits."""

import os
import subprocess
import time

import pytest

from conftest import SANDBOX_MODES, counting_hook, hook, ld_hook
from test_hooks import marker

LIVE = "live = true\n"


def probe_hook(install_body: str, uninstall_body: str = "pass", *, name: str = "probe", imports: str = "") -> str:
    """A hook whose install() runs install_body in ~/.cache/<name>/ and whose uninstall() runs uninstall_body,
    then both clean up ~/.cache/<name>. Bodies can use D (the dir) and Path."""
    return f'''\
import os
import sys
from pathlib import Path
{imports}

D = Path.home() / ".cache" / "{name}"


def install() -> None:
    D.mkdir(parents=True, exist_ok=True)
{indent(install_body)}


def uninstall() -> None:
{indent(uninstall_body)}
    for p in sorted(D.rglob("*"), reverse=True) if D.is_dir() else []:
        p.unlink() if p.is_symlink() or p.is_file() else p.rmdir()
    for d in (D, D.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''


def indent(body: str) -> str:
    return "\n".join("    " + line for line in body.strip("\n").splitlines())


# ---- facts decide what a hook does ---------------------------------------------------------------

FACT_HOOK = probe_hook('(D / "gpu").write_text(os.environ.get("DOTMOD_GPU", "unset"))')


def test_hook_gets_profile_facts_and_a_changed_fact_reruns_it(env):
    env.module("m", hook=FACT_HOOK, toml=LIVE)
    env.use("m", extra='facts = { gpu = "cuda" }\n')
    env.apply()
    assert (env.home / ".cache/probe/gpu").read_text() == "cuda"
    assert not env.ok("plan").plan()
    env.apply("--fact", "gpu=metal")
    assert (env.home / ".cache/probe/gpu").read_text() == "metal"
    env.apply("--fact", "gpu=metal")
    assert not env.ok("plan", "--fact", "gpu=metal").plan()


def test_unrelated_fact_changes_do_not_rerun_a_hook(env):
    env.module("m", hook=counting_hook(), toml=LIVE)
    env.use("m", extra='facts = { gpu = "cuda" }\n')
    env.apply()
    env.apply("--fact", "something-else=1")
    assert (env.home / ".cache/count/calls").read_text() == "install\n"


def test_part_hook_switch_undoes_the_old_hook_with_its_stored_source(env):
    env.module("m", {"_cuda/.keep": ""}, hook=hook("common"),
               toml='live = true\n[[part]]\ndir = "_cuda"\nwhen = { gpu = "cuda" }\n')
    env.write(env.repo / "modules/m/_cuda/_hook.py", hook("cuda"))
    env.use("m")
    env.apply("--fact", "gpu=cuda")
    assert marker(env, "cuda").exists() and not marker(env, "common").exists()
    env.apply("--fact", "gpu=none")
    assert marker(env, "common").exists() and not marker(env, "cuda").exists()
    env.ok("remove")
    assert env.tree() == {}


# ---- source edits ---------------------------------------------------------------------------------

def test_a_comment_only_edit_still_reruns_the_hook(env):
    env.module("m", hook=hook("h"), toml=LIVE)
    env.use("m")
    env.apply()
    env.write(env.repo / "modules/m/_hook.py", hook("h") + "\n# tweak\n")
    assert env.ok("plan").has("hook", "m")


def test_hook_output_deleted_by_hand_does_not_break_remove_when_uninstall_is_idempotent(env):
    env.module("m", hook=hook("h"), toml=LIVE)
    env.use("m")
    env.apply()
    marker(env).unlink()
    env.ok("remove")
    assert env.tree() == {}


def test_module_names_with_dots_dashes_and_capitals_keep_working(env):
    env.module("My-App.v2", {".f": "x"}, hook=hook("odd"), toml=LIVE)
    env.use("My-App.v2")
    env.apply()
    assert marker(env, "odd").exists()
    env.module("My-App.v2", hook=hook("odd2"))
    env.apply()
    assert marker(env, "odd2").exists() and not marker(env, "odd").exists()
    env.ok("remove")
    assert env.tree() == {}


# ---- helpers next to the hook ---------------------------------------------------------------------

@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_hook_imports_a_helper_module_from_its_module_dir(env, toml):
    src = probe_hook('(D / "out").write_text(helper.VALUE)', imports='sys.path.insert(0, os.environ["DOTMOD_MODULE_DIR"])\nimport _helper as helper')
    env.module("m", {"_helper.py": 'VALUE = "from-helper"\n'}, hook=src, toml=toml)
    env.use("m")
    env.apply()
    assert (env.home / ".cache/probe/out").read_text() == "from-helper"
    assert not (env.home / "_helper.py").exists()
    env.ok("remove")
    assert env.tree() == {}


def test_hook_importing_a_helper_that_is_not_there_fails_naming_the_module(env):
    env.module("m", hook=probe_hook("import _missing_helper"), toml=LIVE)
    env.use("m")
    r = env.fail("apply", "--yes")
    assert "_missing_helper" in r.out and "hook install failed: m" in r.out


# ---- what a hook writes: modes, symlinks, many files -------------------------------------------------

@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_file_modes_set_by_a_hook_survive(env, toml):
    body = '''
os.umask(0o077)
(D / "private").write_text("k")
(D / "script").write_text("#!/bin/sh\\n")
(D / "script").chmod(0o755)
'''
    env.module("m", hook=probe_hook(body), toml=toml)
    env.use("m")
    env.apply()
    d = env.home / ".cache/probe"
    assert (d / "private").stat().st_mode & 0o777 == 0o600
    assert (d / "script").stat().st_mode & 0o777 == 0o755


@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_symlinks_made_by_a_hook_are_kept_and_removed_again(env, toml):
    env.write(env.home / "real", "x")
    body = '(D / "to-real").symlink_to(Path.home() / "real")\n(D / "dangling").symlink_to("/nonexistent/target")'
    env.module("m", hook=probe_hook(body), toml=toml)
    env.use("m")
    env.apply()
    d = env.home / ".cache/probe"
    assert (d / "to-real").resolve() == env.home / "real" and (d / "dangling").is_symlink()
    env.ok("remove")
    assert env.tree() == {"real": "file"}


@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_hook_writing_hundreds_of_files_commits_and_removes_them_all(env, toml):
    body = 'for i in range(300):\n    (D / f"f{i}.ttf").write_bytes(b"x" * 100)'
    env.module("m", hook=probe_hook(body), toml=toml)
    env.use("m")
    env.apply()
    assert len(list((env.home / ".cache/probe").iterdir())) == 300
    env.ok("remove")
    assert env.tree() == {}


# ---- output and exits -----------------------------------------------------------------------------

@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_unicode_ansi_stderr_and_a_megabyte_of_output_all_get_through(env, toml):
    body = '''
print("héllo ✓ \\x1b[31mred\\x1b[0m")
print("to stderr", file=sys.stderr)
print("x" * 1_000_000)
print("last line")
'''
    env.module("m", hook=probe_hook(body), toml=toml)
    env.use("m")
    r = env.apply(timeout=60)
    assert r.ok and "héllo ✓" in r.out and "to stderr" in r.out and "last line" in r.out


def test_a_hook_asking_for_input_gets_eof_and_fails_instead_of_hanging(env):
    env.module("m", hook=probe_hook('input("continue? ")'), toml=LIVE)
    env.use("m")
    r = env.fail("apply", "--yes", timeout=30)
    assert "hook install failed: m" in r.out


@pytest.mark.parametrize("code", [
    "sys.exit(2)", 'sys.exit("bad config")',
    # open: a clean exit inside install() is treated as a failure today; decide whether that is intended,
    # then either make it succeed or document it in docs/hooks.md and drop this marker
    pytest.param("raise SystemExit(0)", marks=pytest.mark.xfail(
        reason="UNSPECIFIED: a clean sys.exit(0) in install() counts as a failed hook", strict=False)),
])
def test_exit_calls_inside_a_hook(env, code):
    env.module("m", hook=probe_hook(code), toml=LIVE)
    env.use("m")
    r = env.dm("apply", "--yes")
    if "(0)" in code:
        assert r.ok
    else:
        assert not r.ok and "hook install failed: m" in r.out


def test_hook_with_a_syntax_error_is_reported_before_anything_runs(env):
    env.module("m", {".f": "x"}, hook="def install(:\n    pass\n", toml=LIVE)
    env.module("ok", hook=hook("ok"))
    env.use("m", "ok")
    r = env.fail("apply", "--yes")
    assert "m" in r.out and ("syntax" in r.out.lower() or "SyntaxError" in r.out)


def test_hook_with_the_wrong_signature_is_an_error_not_a_crash_of_dotmod(env):
    env.module("m", hook="def install(x):\n    pass\n\n\ndef uninstall():\n    pass\n", toml=LIVE)
    env.use("m")
    r = env.fail("apply", "--yes")
    assert "Traceback" not in r.out.split("hook install failed")[0].split("Running m hook")[0]
    assert "m" in r.out


def test_a_daemon_started_by_a_hook_does_not_hang_apply(env):
    body = ('import subprocess\n'
            'subprocess.Popen(["sleep", "31337"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,\n'
            '                 stderr=subprocess.DEVNULL, start_new_session=True)')
    env.module("m", hook=probe_hook(body), toml=LIVE)
    env.use("m")
    start = time.monotonic()
    try:
        assert env.apply(timeout=30).ok
        assert time.monotonic() - start < 20
    finally:
        subprocess.run(["pkill", "-f", "sleep 31337"], check=False)


# ---- two hooks, one file --------------------------------------------------------------------------

# open: each hook is checked on its own, nothing compares the touched sets of different hooks.
# a warning in apply would need to collect them across hooks first
@pytest.mark.xfail(reason="GAP: two modules' hooks writing the same path go unnoticed, the last one wins silently", strict=False)
def test_two_hooks_writing_the_same_path_are_reported(env):
    for name, value in (("a", "from-a"), ("b", "from-b")):
        env.module(name, hook=probe_hook(f'(Path.home() / "shared").write_text("{value}")',
                                         '(Path.home() / "shared").unlink(missing_ok=True)', name=name), toml=LIVE)
    env.use("a", "b")
    r = env.dm("apply", "--yes")
    assert (not r.ok) or "shared" in r.out


# ---- a hook split in parts whose uninstall collects errors (carries on, raises at the end) ---------

PARTS_HOOK = '''\
from pathlib import Path

H = Path.home()
BLOCK = H / ".config" / "block-policies"


def css(install: bool) -> None:
    f = H / ".cache" / "parts" / "css"
    if install:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("css")
    else:
        f.unlink(missing_ok=True)


def userjs(install: bool) -> None:
    f = H / ".cache" / "parts" / "user.js"
    if install:
        f.write_text("js")
    else:
        f.unlink(missing_ok=True)


def policies(install: bool) -> None:
    if not install and BLOCK.exists():
        raise RuntimeError("flatpak exited 1")


PARTS = [css, userjs, policies]


def install() -> None:
    for part in PARTS:
        part(True)


def uninstall() -> None:
    errors = []
    for part in reversed(PARTS):
        try:
            part(False)
        except Exception as exc:
            errors.append(f"{part.__name__}: {exc}")
    if errors:
        raise RuntimeError("; ".join(errors))
    for d in (H / ".cache" / "parts", H / ".cache"):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''


@pytest.mark.parametrize("toml, undone", [
    pytest.param("", False, id="sandboxed-rolls-back", marks=pytest.mark.usefixtures("bwrap")),
    pytest.param("live = true\n", True, id="live-keeps-what-ran"),
])
def test_failing_part_in_uninstall_is_reported_and_retried(env, toml, undone):
    env.module("m", hook=PARTS_HOOK, toml=toml)
    env.use("m")
    env.apply()
    env.write(env.home / ".config/block-policies", "")
    r = env.fail("remove")
    assert "policies: flatpak exited 1" in r.out and "hook undo failed: m" in r.out
    parts = env.home / ".cache/parts"
    # a sandbox commits nothing from a failed hook, tracing can't roll back what already ran
    assert (parts / "css").exists() == (not undone) and (parts / "user.js").exists() == (not undone)
    (env.home / ".config/block-policies").unlink()
    env.ok("remove")
    assert env.tree() == {".config": "dir"}


# ---- theme files linked by the module are read by its hook (firefox: css copied into a profile) ----

THEME_HOOK = '''\
import shutil
from pathlib import Path

H = Path.home()
SRC = H / ".local" / "share" / "theme" / "tst.css"


def profile() -> Path:
    """the profile named in profiles.ini, flatpak path first (it moves between installs)"""
    for root in (H / ".var/app/org.mozilla.firefox/config/mozilla/firefox", H / ".mozilla/firefox"):
        ini = root / "profiles.ini"
        if ini.is_file():
            line = next(l for l in ini.read_text().splitlines() if l.startswith("Path="))
            return root / line[5:]
    raise RuntimeError("no firefox profile found - start firefox once, then rerun")


def install() -> None:
    chrome = profile() / "chrome"
    chrome.mkdir(exist_ok=True)
    shutil.copy(SRC, chrome / "tst.css")


def uninstall() -> None:
    assert SRC.read_text(), "linked theme must still be there when the hook is undone"
    chrome = profile() / "chrome"
    (chrome / "tst.css").unlink(missing_ok=True)
    if chrome.is_dir():
        chrome.rmdir()
'''


def firefox_profile(env, root: str = ".var/app/org.mozilla.firefox/config/mozilla/firefox") -> None:
    env.write(env.home / root / "profiles.ini", "[Profile0]\nName=default\nPath=abc.default\n")
    (env.home / root / "abc.default").mkdir()


@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_hook_copies_a_file_the_same_module_just_linked_into_a_profile_found_at_runtime(env, toml):
    firefox_profile(env)
    env.module("ff", {".local/share/theme/tst.css": "tree {}\n"}, hook=THEME_HOOK, toml=toml)
    env.use("ff")
    env.apply()
    copy = env.home / ".var/app/org.mozilla.firefox/config/mozilla/firefox/abc.default/chrome/tst.css"
    assert copy.read_text() == "tree {}\n" and not copy.is_symlink()
    env.ok("remove")
    assert not copy.exists() and not (env.home / ".local/share/theme").exists()


def test_hook_without_a_profile_fails_apply_but_the_links_stay_and_a_later_apply_succeeds(env):
    env.module("ff", {".local/share/theme/tst.css": "tree {}\n"}, hook=THEME_HOOK, toml="live = true\n")
    env.use("ff")
    r = env.fail("apply", "--yes")
    assert "no firefox profile found" in r.out
    assert env.is_link_to_repo(".local/share/theme/tst.css", "ff")
    firefox_profile(env, ".mozilla/firefox")
    r = env.apply()
    assert (env.home / ".mozilla/firefox/abc.default/chrome/tst.css").exists(), r.out


# ---- hooks that only print what the user has to do (sudo cp ...) ------------------------------------

def test_hook_that_prints_a_manual_step_still_succeeds_and_is_not_rerun(env):
    src = ld_hook("None").replace("OUT.write_text(str(None))", 'OUT.write_text("x")\n    print("!!! policies changed - install them with: sudo cp a b")')
    env.module("m", hook=src, toml="live = true\n")
    env.use("m")
    assert "sudo cp a b" in env.apply().out
    r = env.ok("plan")
    assert not [a for a, _ in r.plan() if a == "hook"]
