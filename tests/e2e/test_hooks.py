import shutil
import sys

from conftest import counting_hook, hook

BAD = hook("h").replace(
    '(DIR / "marker").write_text',
    'raise RuntimeError("boom")\n    (DIR / "marker").write_text',
    1,
)


def marker(env, name="h"):
    return env.home / ".cache" / name / "marker"


def test_plain_install_and_uninstall_functions_run_on_apply_and_remove(env):
    env.module("m", hook=hook("h"))
    env.use("m")
    env.apply()
    assert marker(env).read_text() == "on\n"
    env.ok("remove")
    assert env.tree() == {}


def test_fixture_hooks_round_trip(env):
    env.use("hooked", "zsh", "fonts")
    env.apply()
    assert (env.home / ".cache/hooked/marker").exists() and (
        env.home / ".zsh/plugins.zsh"
    ).exists()
    assert (env.home / ".zsh_paths").exists() and (
        env.home / ".local/share/fonts/Fake.ttf"
    ).exists()
    env.ok("remove")
    assert env.tree() == {}


def test_hook_output_is_shown_indented(env):
    env.module("m", hook=hook("h") + '\nprint("hello from hook")\n')
    env.use("m")
    out = env.apply().out
    assert "│ hello from hook" in out and "✓ m install" in out


def test_hook_is_not_rerun_when_nothing_changed(env):
    env.module("m", hook=counting_hook())
    env.use("m")
    env.apply()
    env.apply()
    assert (env.home / ".cache/count/calls").read_text() == "install\n"


def test_changed_hook_reruns_install_without_uninstall(env):
    env.module("m", hook=counting_hook())
    env.use("m")
    env.apply()
    env.write(env.repo / "modules/m/_hook.py", counting_hook() + "# v2\n")
    assert env.ok("plan").has("hook", "m install")
    env.apply()
    assert (env.home / ".cache/count/calls").read_text() == "install\ninstall\n"


def test_removed_hook_is_forgotten_with_a_warning(env):
    env.module("m", {".f": "x"}, hook=hook("h"))
    env.use("m")
    env.apply()
    (env.repo / "modules/m/_hook.py").unlink()
    assert env.ok("plan").has("hook", "m uninstall")
    r = env.apply()
    assert "hook is gone from the repo" in r.out
    assert env.ok("plan").plan() == []


def test_remove_without_the_module_in_the_repo_still_removes_the_links(env):
    env.module("m", {".f": "x"}, hook=hook("h"))
    env.use("m")
    env.apply()
    shutil.rmtree(env.repo / "modules/m")
    env.toml("[profiles.empty]\nmodules = []")
    r = env.ok("remove", profile="empty")
    assert "hook is gone" in r.out and not (env.home / ".f").is_symlink()


def test_disabling_a_module_runs_its_uninstall(env):
    env.module("m", hook=hook("h"))
    env.use("m", "plain")
    env.apply()
    env.use("plain", name="without")
    env.apply()
    assert not (env.home / ".cache/h").exists()


def test_failing_install_fails_apply_but_links_stay_and_remove_still_undoes(env):
    env.module("m", {".f": "x"}, hook=BAD)
    env.use("plain", "m")
    r = env.fail("apply", "--yes")
    assert "boom" in r.out and "m install: RuntimeError: boom" in r.out
    assert env.is_link_to_repo(".f", "m") and env.is_link_to_repo(
        ".config/plain/config", "plain"
    )
    env.ok("remove")
    assert env.tree() == {}


def test_a_failed_hook_is_retried_until_fixed(env):
    env.module("m", hook=BAD)
    env.use("m")
    env.fail("apply", "--yes")
    assert "boom" in env.fail("apply", "--yes").out
    env.write(env.repo / "modules/m/_hook.py", hook("h"))
    env.apply()
    assert marker(env).exists()


def test_a_failing_hook_does_not_block_the_hooks_after_it(env):
    env.module("a", hook=BAD)
    env.module("b", hook=hook("b"))
    env.use("a", "b")
    r = env.fail("apply", "--yes")
    assert "boom" in r.out and "a install:" in r.out
    assert marker(env, "b").exists()


def test_a_hook_without_uninstall_is_fine_but_install_is_required(env):
    env.module("m", hook="def install() -> None:\n    pass\n")
    env.use("m")
    env.apply()
    env.ok("remove")
    env.write(env.repo / "modules/m/_hook.py", "x = 1\n")
    assert "defines no install()" in env.fail("apply", "--yes").out


def test_failure_shows_only_the_hook_frames(env):
    env.module("m", hook=BAD)
    env.use("m")
    out = env.fail("apply", "--yes").out
    assert "_hook.py" in out and "<string>" not in out and "importlib" not in out


def test_exit_calls_inside_a_hook(env):
    env.module("ok", hook="import sys\ndef install():\n    sys.exit()\n")
    env.module("bad", hook="import sys\ndef install():\n    sys.exit('nope')\n")
    env.use("ok", "bad")
    out = env.fail("apply", "--yes").out
    assert "bad install: nope" in out and "ok install:" not in out


def test_a_hook_asking_for_input_gets_eof_instead_of_hanging(env):
    env.module("m", hook="def install():\n    input('name? ')\n")
    env.use("m")
    assert "EOFError" in env.fail("apply", "--yes", timeout=30).out


def test_hook_by_hand(env):
    env.module("m", hook=hook("h"))
    env.use("m")
    env.ok("hook", "m", "install")
    assert (
        marker(env).exists() and env.ok("plan").plan() == []
    )  # recorded like apply does
    env.ok("hook", "m", "uninstall")
    assert not (env.home / ".cache/h").exists()


def test_hook_command_rejects_unknown_module_and_action(env):
    env.use("plain")
    env.fail("hook", "ghost", "install")
    env.module("m", hook=hook())
    env.fail("hook", "m", "check")


def test_hook_runs_from_the_repo_and_can_read_files_next_to_itself(env):
    src = (
        hook("h")
        .replace("from pathlib import Path", "import os\nfrom pathlib import Path", 1)
        .replace(
            '"on\\n"',
            '(Path(os.environ["DOTMOD_MODULE_DIR"]) / "data.txt").read_text() + Path(__file__).name',
            1,
        )
    )
    env.module("m", {"data.txt": "from-module\n"}, hook=src)
    env.use("m")
    env.apply()
    assert marker(env).read_text() == "from-module\n_hook.py"


def test_hook_gets_the_profile(env):
    src = hook("h").replace('"on\\n"', '__import__("os").environ["DOTMOD_PROFILE"]', 1)
    env.module("m", hook=src)
    env.use("m", name="work")
    env.apply()
    assert marker(env).read_text() == "work"


def test_an_os_hook_replaces_the_common_hook(env):
    here = "macos" if sys.platform == "darwin" else "linux"
    env.module(
        "m",
        {"_linux/_hook.py": hook("linux"), "_macos/_hook.py": hook("macos")},
        hook=hook("common"),
    )
    env.use("m")
    env.apply()
    assert marker(env, here).exists() and not (env.home / ".cache/common").exists()


def frozen_dotmod(env) -> None:
    """Make env drive dotmod as a pyinstaller build: sys.executable is dotmod itself, not python."""
    frozen = env.bin / "dotmod-frozen"
    frozen.write_text(
        f"#!{sys.executable}\nimport sys\nsys.frozen = True\nsys.executable = __file__\n"
        "from dotmod.cli import main\nmain()\n"
    )
    frozen.chmod(0o755)
    env.exe = str(frozen)


def test_frozen_dotmod_refuses_a_python_older_than_3_11(env):
    for name in (
        "python3",
        "python",
    ):  # like stock macos python 3.9 or the windows store stub
        (env.bin / name).write_text("#!/bin/sh\nexit 1\n")
        (env.bin / name).chmod(0o755)
    frozen_dotmod(env)
    env.module("m", hook=hook("h"))
    env.use("m")
    r = env.fail("apply", "--yes")
    assert "python >= 3.11" in r.out and not marker(env).exists()


def test_hooks_run_when_dotmod_is_a_frozen_binary(env):
    frozen_dotmod(env)
    env.module("m", hook=hook("h"))
    env.use("m")
    env.apply()
    assert marker(env).read_text() == "on\n"
    env.ok("remove")
    assert env.tree() == {}


SH_HOOK = '''\
DIR=~/.cache/sh
install() { mkdir -p "$DIR"; echo "$DOTMOD_PROFILE" > "$DIR/marker"; echo "hello from bash"; }
uninstall() { rm -rf "$DIR"; rmdir ~/.cache 2>/dev/null || true; }
'''


def test_bash_hook_runs_on_apply_and_remove(env):
    env.module("m", {"_hook.sh": SH_HOOK, ".x": "x"})
    env.use("m")
    out = env.apply().out
    assert "│ hello from bash" in out and "✓ m install" in out
    assert marker(env, "sh").read_text() == "t\n" and not (env.home / "_hook.sh").exists()
    env.ok("remove")
    assert env.tree() == {}


def test_changed_bash_hook_reruns_and_a_failing_command_fails_it(env):
    env.module("m", {"_hook.sh": SH_HOOK})
    env.use("m")
    env.apply()
    assert env.ok("plan").plan() == []
    env.write(env.repo / "modules/m/_hook.sh", 'install() { false; echo after; }\n')
    out = env.fail("apply", "--yes").out
    assert "m install" in out and "after" not in out


def test_python_hook_wins_over_bash_in_the_same_folder(env):
    env.module("m", {"_hook.sh": SH_HOOK}, hook=hook("h"))
    env.use("m")
    env.apply()
    assert marker(env).exists() and not marker(env, "sh").exists()
