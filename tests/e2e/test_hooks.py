import sys
import shutil
import socket
import threading
import time
from pathlib import Path

from conftest import counting_hook, hook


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
    assert (env.home / ".cache/hooked/marker").exists() and (env.home / ".zsh/plugins.zsh").exists()
    assert (env.home / ".zsh_paths").exists() and (env.home / ".local/share/fonts/Fake.ttf").exists()
    env.ok("remove")
    assert env.tree() == {}


def test_hook_output_is_shown(env):
    env.module("m", hook=hook("h") + '\nprint("hello from hook")\n')
    env.use("m")
    assert "hello from hook" in env.apply().out


def test_hook_is_not_rerun_when_nothing_changed(env):
    env.module("m", hook=counting_hook())
    env.use("m")
    env.apply()
    env.apply()
    assert (env.home / ".cache/count/calls").read_text() == "install\n"


def test_changed_hook_undoes_the_old_source_then_installs_the_new(env):
    env.module("m", hook=hook("v1"))
    env.use("m")
    env.apply()
    env.write(env.repo / "modules/m/_hook.py", hook("v2"))
    assert any(a == "hook" for a, _ in env.ok("plan").plan())
    env.apply()
    assert marker(env, "v2").exists() and not (env.home / ".cache/v1").exists()


def test_removed_hook_is_undone_from_its_stored_source(env):
    env.module("m", {".f": "x"}, hook=hook("h"))
    env.use("m")
    env.apply()
    (env.repo / "modules/m/_hook.py").unlink()
    env.apply()
    assert not (env.home / ".cache/h").exists()


def test_remove_works_without_the_module_in_the_repo(env):
    env.module("m", hook=hook("h"))
    env.use("m")
    env.apply()
    shutil.rmtree(env.repo / "modules/m")
    env.toml('[profiles.empty]\nmodules = []')
    env.ok("remove", profile="empty")
    assert env.tree() == {}


def test_disabling_a_module_runs_its_uninstall(env):
    env.module("m", hook=hook("h"))
    env.use("m", "plain")
    env.apply()
    env.ok("disable", "m")
    env.apply()
    assert not (env.home / ".cache/h").exists()


def test_uninstall_runs_parts_in_reverse(env):
    src = '''\
from pathlib import Path

D = Path.home() / ".cache" / "order"


def install() -> None:
    D.mkdir(parents=True, exist_ok=True)
    (D / "a").write_text("")
    (D / "b").write_text("")


def uninstall() -> None:
    (D / "b").unlink()
    (D / "a").unlink()
    D.rmdir()
    D.parent.rmdir()
'''
    env.module("m", hook=src)
    env.use("m")
    env.apply()
    env.ok("remove")
    assert env.tree() == {}


def test_failing_install_fails_apply_but_links_stay_and_remove_still_undoes(env):
    bad = hook("h").replace('(DIR / "marker").write_text', 'raise RuntimeError("boom")\n    (DIR / "marker").write_text', 1)
    env.module("m", {".f": "x"}, hook=bad)
    env.use("plain", "m")
    r = env.fail("apply", "--yes")
    assert "boom" in r.out and "m" in r.out
    assert env.is_link_to_repo(".f", "m") and env.is_link_to_repo(".config/plain/config", "plain")
    env.ok("remove")
    assert env.tree() == {}


def test_a_fixed_hook_is_rerun_after_a_failure(env):
    bad = hook("h").replace('(DIR / "marker").write_text', 'raise RuntimeError("boom")\n    (DIR / "marker").write_text', 1)
    env.module("m", hook=bad)
    env.use("m")
    env.fail("apply", "--yes")
    env.write(env.repo / "modules/m/_hook.py", hook("h"))
    env.apply()
    assert marker(env).exists()


def test_a_hook_missing_install_or_uninstall_is_an_error(env):
    env.module("m", hook="def install() -> None:\n    pass\n")
    env.use("m")
    r = env.fail("apply", "--yes")
    assert "m" in r.out and "uninstall" in r.out


def test_hook_by_hand(env):
    env.module("m", hook=hook("h"))
    env.use("m")
    env.ok("hook", "m", "install")
    assert marker(env).exists()
    env.ok("hook", "m", "uninstall")
    assert not (env.home / ".cache/h").exists()


def test_hook_command_rejects_unknown_module_and_action(env):
    env.use("plain")
    env.fail("hook", "ghost", "install")
    env.module("m", hook=hook())
    env.fail("hook", "m", "frobnicate")


# ---- hook check: round trip on a fresh home -----------------------------------------------

def test_check_passes_a_clean_hook_and_lists_what_happened(env, bwrap):
    env.module("m", hook=hook("h"))
    r = env.ok("hook", "m", "check")
    assert any("install" in l and "created" in l and "marker" in l for l in r.out.splitlines())
    assert any("uninstall" in l and "removed" in l and "marker" in l for l in r.out.splitlines())


def test_check_never_touches_the_real_home(env, bwrap):
    env.module("m", hook=hook("h"))
    env.write(env.home / "keep", "x")
    before = env.tree()
    env.ok("hook", "m", "check")
    assert env.tree() == before


LEFTOVER = '''\
from pathlib import Path

P = Path.home() / ".zsh" / "plugins.zsh"


def install() -> None:
    P.parent.mkdir(exist_ok=True)
    P.write_text("x\\n")


def uninstall() -> None:
    P.unlink(missing_ok=True)
'''


def test_check_reports_a_leftover_directory(env, bwrap):
    env.module("m", hook=LEFTOVER)
    r = env.fail("hook", "m", "check")
    assert "leftover" in r.out and ".zsh" in r.out


def test_check_requires_uninstall_to_reset_to_defaults(env, bwrap):
    src = hook("h").replace('    (DIR / "marker").unlink(missing_ok=True)\n',
                            '    (DIR / "marker").write_text("changed\\n")\n')
    env.module("m", hook=src)
    assert "leftover" in env.fail("hook", "m", "check").out


def test_check_sees_subprocess_writes(env, bwrap):
    src = '''\
import subprocess


def install() -> None:
    subprocess.run(["sh", "-c", "echo x > $HOME/.from-subprocess"], check=True)


def uninstall() -> None:
    pass
'''
    env.module("m", hook=src)
    r = env.fail("hook", "m", "check")
    assert "leftover" in r.out and ".from-subprocess" in r.out


# ---- mirror check on real runs ---------------------------------------------------------------

def test_leftover_after_a_real_uninstall_is_reported_and_retried(env, bwrap):
    env.module("m", hook=LEFTOVER)
    env.use("m")
    env.apply()
    r = env.fail("remove")
    assert "leftover" in r.out and ".zsh" in r.out
    env.write(env.repo / "modules/m/_hook.py", LEFTOVER.replace('P.unlink(missing_ok=True)',
                                                              'P.unlink(missing_ok=True)\n    P.parent.rmdir()'))
    env.apply()  # state kept the leftover, so the next run retries it
    env.ok("remove")
    assert env.tree() == {}


STRAY = '''\
from pathlib import Path

M = Path.home() / ".cache" / "stray" / "marker"


def install() -> None:
    M.parent.mkdir(parents=True, exist_ok=True)
    M.write_text("x\\n")


def uninstall() -> None:
    M.unlink(missing_ok=True)
    (Path.home() / ".zshrc.local").unlink()
    M.parent.rmdir()
    M.parent.parent.rmdir()
'''


def test_uninstall_touching_a_user_file_is_rejected_whole(env, bwrap):
    env.module("m", hook=STRAY)
    env.use("m")
    env.apply()
    env.write(env.home / ".zshrc.local", "mine\n")
    r = env.fail("remove")
    assert "stray" in r.out and ".zshrc.local" in r.out
    assert (env.home / ".zshrc.local").read_text() == "mine\n"
    assert marker(env, "stray").exists(), "the rejected run is not committed"


def test_a_rejected_stored_undo_falls_back_to_the_fixed_repo_source(env, bwrap):
    env.module("m", hook=STRAY)
    env.use("m")
    env.apply()
    env.write(env.home / ".zshrc.local", "mine\n")
    env.fail("remove")
    env.write(env.repo / "modules/m/_hook.py", STRAY.replace('    (Path.home() / ".zshrc.local").unlink()\n', ""))
    env.ok("remove")
    assert (env.home / ".zshrc.local").read_text() == "mine\n"
    assert not marker(env, "stray").exists()



REWRITE = '''\
from pathlib import Path

SETTINGS = Path.home() / ".app/settings.json"


def install() -> None:
    SETTINGS.write_bytes(SETTINGS.read_bytes())


def uninstall() -> None:
    SETTINGS.write_bytes(SETTINGS.read_bytes())
'''


def test_a_stored_undo_blocked_for_a_repo_write_falls_back_to_the_fixed_repo_source(env):
    # the stored uninstall() writes back through a linked file, so without the fallback
    # every later apply fails on it, even with a fixed _hook.py in the repo
    env.module("app", {".app/settings.json": "{}\n"}, hook=hook("h"), toml="live = true\n")
    env.use("app")
    env.ok("apply", "--yes")
    next(env.state.rglob("_hook.py")).write_text(REWRITE)  # as if the installed source had been the bad one
    env.write(env.repo / "modules/app/_hook.py", hook("h") + "# fixed\n")
    env.ok("apply", "--yes")
    assert (env.repo / "modules/app/.app/settings.json").read_text() == "{}\n"

def test_static_lint_warns_in_plan_and_check_without_failing(env):
    env.module("m", hook=LEFTOVER)
    env.use("m")
    r = env.ok("plan")
    assert ".zsh" in r.out and "warn" in r.out.lower()
    assert env.tree() == {}


# ---- sandbox ---------------------------------------------------------------------------------

def run_probe(env, body: str, *, toml: str | None = None) -> str:
    """Install a hook that writes the result of `body` (an expression string) to ~/.cache/probe/out."""
    src = f'''\
from pathlib import Path
import socket

OUT = Path.home() / ".cache" / "probe" / "out"


def install() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = str({body})
    except Exception as exc:
        result = "error: " + type(exc).__name__
    OUT.write_text(result)


def uninstall() -> None:
    OUT.unlink(missing_ok=True)
    for d in (OUT.parent, OUT.parent.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''
    env.module("probe", hook=src, toml=toml)
    env.use("probe")
    env.apply()
    return (env.home / ".cache/probe/out").read_text()


def test_hook_sees_the_real_home(env, bwrap):
    env.write(env.home / "existing", "hello")
    assert run_probe(env, '(Path.home() / "existing").read_text()') == "hello"


def test_hook_cannot_read_ssh_gnupg_or_the_identity(env, bwrap):
    env.with_keys()
    for d in (".ssh/id", ".gnupg/key"):
        env.write(env.home / d, "secret")
    out = run_probe(env, '[(Path.home() / p).exists() for p in (".ssh/id", ".gnupg/key", ".local/share/dotmod/identity.age")]')
    assert out == "[False, False, False]"


def test_hook_has_no_network_unless_asked(env, bwrap):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    port = srv.getsockname()[1]
    probe = f'socket.create_connection(("127.0.0.1", {port}), timeout=3).close() or "connected"'
    try:
        assert run_probe(env, probe) in ("error: OSError", "error: ConnectionRefusedError")
        env.ok("remove")
        env.repo.joinpath("modules/probe/module.toml").write_text("network = true\n")
        env.apply()
        assert (env.home / ".cache/probe/out").read_text() == "connected"
    finally:
        srv.close()


def test_hook_cannot_write_outside_home(env, bwrap):
    src = 'from pathlib import Path\n\n\ndef install() -> None:\n    Path("/usr/local/e2e-probe").write_text("x")\n\n\ndef uninstall() -> None:\n    pass\n'
    env.module("m", hook=src)
    env.use("m")
    env.fail("apply", "--yes")
    assert not Path("/usr/local/e2e-probe").exists()


def test_commit_applies_creates_edits_and_deletions(env, bwrap):
    env.write(env.home / "edit-me", "old\n")
    env.write(env.home / "delete-me", "bye\n")
    src = '''\
from pathlib import Path

H = Path.home()


def install() -> None:
    (H / "created").write_text("new\\n")
    (H / "edit-me").write_text("edited\\n")
    (H / "delete-me").unlink()


def uninstall() -> None:
    (H / "created").unlink(missing_ok=True)
'''
    env.module("m", hook=src)
    env.use("m")
    env.apply()
    assert (env.home / "created").read_text() == "new\n" and (env.home / "edit-me").read_text() == "edited\n"
    assert not (env.home / "delete-me").exists()


def test_plan_previews_what_a_hook_would_change_without_changing_it(env, bwrap):
    env.module("m", hook=hook("h"))
    env.use("m")
    r = env.ok("plan")
    assert ".cache/h/marker" in r.out
    assert not (env.home / ".cache").exists()


def test_commit_aborts_when_an_input_changed_during_the_hook(env, bwrap):
    src = '''\
import time
from pathlib import Path

F = Path.home() / "shared"


def install() -> None:
    text = F.read_text()
    time.sleep(4)
    F.write_text(text + "hook\\n")


def uninstall() -> None:
    pass
'''
    env.write(env.home / "shared", "base\n")
    env.module("m", hook=src)
    env.use("m")
    threading.Timer(1.5, lambda: (env.home / "shared").write_text("changed meanwhile\n")).start()
    r = env.fail("apply", "--yes")
    assert "re-run" in r.out.lower() or "changed" in r.out.lower()
    assert (env.home / "shared").read_text() == "changed meanwhile\n"
    time.sleep(0.2)


# ---- live hooks and the tracing fallback ------------------------------------------------------

def test_live_hook_runs_unsandboxed_and_doctor_calls_it_unverified(env):
    env.write(env.home / ".ssh/id", "visible")
    out = run_probe(env, '(Path.home() / ".ssh/id").exists()', toml="live = true\n")
    assert out == "True"
    d = env.ok("doctor").out
    assert "probe" in d and ("unverified" in d.lower() or "live" in d.lower())


def test_tracing_blocks_a_stray_write_during_uninstall(env):
    src = '''\
from pathlib import Path

H = Path.home()


def install() -> None:
    (H / "mine").write_text("x")


def uninstall() -> None:
    (H / "mine").unlink()
    (H / "not-mine").write_text("x")
'''
    env.module("m", hook=src, toml="live = true\n")
    env.use("m")
    env.apply()
    r = env.fail("remove")
    assert "stray" in r.out and "not-mine" in r.out
    assert not (env.home / "not-mine").exists()


def test_tracing_reports_leftovers(env):
    env.module("m", hook=LEFTOVER, toml="live = true\n")
    env.use("m")
    env.apply()
    assert "leftover" in env.fail("remove").out


def test_tracing_notes_that_subprocess_writes_are_unchecked(env):
    src = '''\
import subprocess


def install() -> None:
    subprocess.run(["sh", "-c", "true"], check=True)


def uninstall() -> None:
    pass
'''
    env.module("m", hook=src, toml="live = true\n")
    env.use("m")
    r = env.apply()
    assert "subprocess" in r.out.lower() or "hook check" in r.out


def frozen_dotmod(env) -> None:
    """Make env drive dotmod as a pyinstaller build: sys.executable is dotmod itself, not python."""
    frozen = env.bin / "dotmod-frozen"
    frozen.write_text(f"#!{sys.executable}\nimport sys\nsys.frozen = True\nsys.executable = __file__\n"
                      "from dotmod.cli import main\nmain()\n")
    frozen.chmod(0o755)
    env.exe = str(frozen)


def test_frozen_dotmod_refuses_a_python_older_than_3_11(env):
    for name in ("python3", "python"):  # like stock macos python 3.9 or the windows store stub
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


def test_a_failed_live_hook_is_retried(env):
    bad = hook("h").replace('(DIR / "marker").write_text', 'raise RuntimeError("boom")\n    (DIR / "marker").write_text', 1)
    env.module("m", hook=bad, toml="live = true\n")
    env.use("m")
    env.fail("apply", "--yes")
    r = env.fail("apply", "--yes")
    assert "boom" in r.out
    env.write(env.repo / "modules/m/_hook.py", hook("h"))
    env.apply()
    assert marker(env).exists()


def test_a_failing_hook_does_not_block_the_hooks_after_it(env):
    bad = hook("a").replace('(DIR / "marker").write_text', 'raise RuntimeError("boom")\n    (DIR / "marker").write_text', 1)
    env.module("a", hook=bad)
    env.module("b", hook=hook("b"))
    env.use("a", "b")
    r = env.fail("apply", "--yes")
    assert "boom" in r.out and "a install:" in r.out
    assert marker(env, "b").exists()


def test_hook_can_read_files_next_to_itself_via_module_dir(env):
    src = hook("h").replace("from pathlib import Path", "import os\nfrom pathlib import Path", 1).replace(
        '"on\\n"', '(Path(os.environ["DOTMOD_MODULE_DIR"]) / "data.txt").read_text()', 1)
    env.module("m", {"data.txt": "from-module\n"}, hook=src)
    env.use("m")
    env.apply()
    assert marker(env).read_text() == "from-module\n"
    env.ok("remove")
    assert env.tree() == {}
