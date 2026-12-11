import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from conftest import write
from dotmod import hooks, link
from dotmod.config import DotmodError
from dotmod.hooks import Entry, Outcome, execute, install_hooks, uninstall_hooks
from dotmod.module import Module

needs_sandbox = pytest.mark.skipif(not hooks._probe()[0], reason="needs a working bwrap overlay")
LIVE = {"live": True}


def hook(cfg, body: str, name: str = "m") -> Path:
    """Write modules/<name>/_hook.py from a dedented body."""
    return write(cfg.modules_dir / name / "_hook.py", textwrap.dedent(body))


MARK = '''
from pathlib import Path
M = Path.home() / ".cache/m/marker"

def install():
    M.parent.mkdir(parents=True, exist_ok=True)
    M.write_text("on")

def uninstall():
    M.unlink()
    M.parent.rmdir()
    M.parent.parent.rmdir()
'''


# ---- options and static checks ----------------------------------------------------------------

def test_options(tmp_path):
    assert hooks.options(Module("m", tmp_path, {"live": 1, "network": 0})) == {
        "live": True, "network": False, "always_run": False}


def test_validate(tmp_path):
    ok = write(tmp_path / "a.py", "from x import install\nimport os.path as uninstall\n")
    hooks.validate("a", ok)
    hooks.validate("b", write(tmp_path / "b.py", "install = uninstall = None\nasync def f(): pass\n"))
    with pytest.raises(DotmodError, match=r"defines no uninstall\(\)"):
        hooks.validate("c", write(tmp_path / "c.py", "def install(): pass\n"))
    with pytest.raises(DotmodError, match="invalid syntax|was never closed"):
        hooks.validate("d", write(tmp_path / "d.py", "def (\n"))


def test_lint(tmp_path):
    src = '''
    from pathlib import Path
    BASE = Path.home() / ".config"
    A = BASE / "a"
    LOOP = LOOP
    def install():
        A.write_text("x")
        (BASE / "b").mkdir()
        Path("~/c").expanduser().touch()
        A.parent.joinpath("x").write_text("y")
        (A.parent / "d").write_text("y")
        Path("rel").parent.mkdir()
        LOOP.touch()
        Path(1, 2).touch()
        f(A).write_text("y")
    def uninstall():
        A.unlink()
    '''
    out = hooks.lint(write(tmp_path / "h.py", textwrap.dedent(src)))
    assert out == ["install() writes ~/.config/b but uninstall() never mentions it",
                   "install() writes ~/c but uninstall() never mentions it",
                   "install() writes ~/.config/d but uninstall() never mentions it"]
    assert hooks.lint(write(tmp_path / "i.py", "def install(): pass\n")) == []


def test_warn_lint(tmp_path, capsys):
    hooks.warn_lint("m", write(tmp_path / "h.py", 'from pathlib import Path\ndef install():\n'
                                                   '    Path("~/x").write_text("")\ndef uninstall(): pass\n'))
    assert "warning: m: install() writes ~/x" in capsys.readouterr().out


# ---- sandbox probing --------------------------------------------------------------------------

class Proc:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def test_overlay_works_errors(monkeypatch, tmp_path):
    assert hooks._overlay_works(str(tmp_path / "missing")).endswith("No such file or directory")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: Proc(1, err="bwrap: Unknown option --overlay")
                        if "--overlay" in cmd else Proc(0, out="bubblewrap 0.8.0"))
    assert hooks._overlay_works(str(tmp_path)) == "bubblewrap 0.8.0 has no --overlay, needs bubblewrap >= 0.11.0"
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: Proc(1, err="first\nbwrap: denied\n"))
    assert hooks._overlay_works(str(tmp_path)) == f"{tmp_path}: bwrap: denied"
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: Proc(5))
    assert hooks._overlay_works(str(tmp_path)) == f"{tmp_path}: exit code 5"


def test_probe(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert hooks._probe() == (None, "bwrap is linux only, this is darwin")
    hooks._probe.cache_clear()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(shutil, "which", lambda n: None)
    assert hooks.sandbox_problem() == "bwrap not found in PATH" and not hooks.sandbox_ok()
    hooks._probe.cache_clear()
    monkeypatch.setattr(shutil, "which", lambda n: "/bin/bwrap")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/x")
    monkeypatch.setattr(hooks, "_overlay_works", lambda b: "same" if b != "/dev/shm" else "shm")
    assert hooks._probe() == (None, "same; shm")
    hooks._probe.cache_clear()
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    monkeypatch.setattr(hooks, "_overlay_works", lambda b: "" if b == "/dev/shm" else "no")
    assert hooks.scratch_base() == "/dev/shm" and hooks.sandbox_problem() == ""


# ---- process helpers --------------------------------------------------------------------------

def test_run_prefixes_output_and_returns_the_last_line(capsys, tmp_path):
    rc, tail = hooks._run(["sh", "-c", "echo one; echo; echo two >&2; exit 3"], dict(os.environ), tmp_path)
    assert (rc, tail) == (3, "two")
    assert capsys.readouterr().out == f"{hooks.OUT_PREFIX}one\n{hooks.OUT_PREFIX}\n{hooks.OUT_PREFIX}two\n"


def test_environ_restores_the_users_ld_library_path(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/bundle")
    assert hooks._environ()["LD_LIBRARY_PATH"] == "/bundle"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert "LD_LIBRARY_PATH" not in hooks._environ()
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/user")
    env = hooks._environ()
    assert env["LD_LIBRARY_PATH"] == "/user" and "LD_LIBRARY_PATH_ORIG" not in env


def test_python_when_frozen(monkeypatch, tmp_path):
    assert hooks._python() == sys.executable
    hooks._python.cache_clear()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    old = write(tmp_path / "bin/python3", "#!/bin/sh\nexit 1\n", 0o755)
    write(tmp_path / "bin/python", f"#!/bin/sh\nexec {sys.executable} \"$@\"\n", 0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert hooks._python() == str(tmp_path / "bin/python")
    hooks._python.cache_clear()
    old.unlink()
    (tmp_path / "bin/python").unlink()
    with pytest.raises(DotmodError, match="python >= 3.11 on PATH"):
        hooks._python()


def test_hook_env_and_hidden_dirs(cfg, home):
    assert hooks._hook_env(cfg, "m/_p", {"A": "1"}) == {"A": "1", "DOTMOD_MODULE_DIR": str(cfg.modules_dir / "m/_p")}
    (home / ".ssh").mkdir()
    cfg.state_dir.mkdir(parents=True)
    assert hooks._hidden(cfg, home) == [str(home / ".ssh"), str(cfg.state_dir)]


def test_repo_write_message(cfg, home):
    target = home / ".gitconfig"
    target.symlink_to(cfg.root / "x")
    assert hooks._repo_write(f"OSError: [Errno 30] Read-only file system: '{target}'", cfg.root) == \
        "blocked write to ~/.gitconfig: it is a link into the dotfiles repo"
    assert hooks._repo_write("OSError: [Errno 30] Read-only file system: '/usr/x'", cfg.root) == ""
    assert hooks._repo_write("boom", cfg.root) == ""


# ---- traced runs ------------------------------------------------------------------------------

def traced(cfg, body, action="install", allowed=None):
    return execute(cfg, hook(cfg, body), action, {}, LIVE, allowed)


def test_trace_records_every_kind_of_write(cfg, home):
    write(home / "old", "x")
    write(home / "gone", "x")
    write(home / "mode", "x")
    out = traced(cfg, '''
    import os
    from pathlib import Path
    H = Path.home()
    def install():
        (H / "d").mkdir()
        (H / "d/f").write_text("x")
        (H / "old").write_text("y")
        (H / "old").rename(H / "new")
        (H / "gone").unlink()
        (H / "ln").symlink_to("/x")
        os.link(H / "new", H / "hard")
        os.chmod(H / "mode", 0o600)
        os.truncate(H / "mode", 0)
        open("/dev/null", "w").close()  # outside $HOME: not recorded
        open(H / "new").close()  # a read: not recorded
        d = os.open(H / "d", os.O_RDONLY)
        os.mkdir("sub", dir_fd=d)
        os.rmdir("sub", dir_fd=d)
        os.close(d)
    def uninstall(): pass
    ''')
    assert out.rc == 0 and not out.strays and not out.sub
    assert [(Path(c["path"]).name, c["op"], c["dir"]) for c in out.changes] == [
        ("d", "created", True), ("f", "created", False), ("old", "changed", False), ("old", "removed", False),
        ("new", "created", False), ("gone", "removed", False), ("ln", "created", False),
        ("hard", "created", False), ("mode", "changed", False), ("mode", "changed", False),
        ("sub", "created", True), ("sub", "removed", False)]


def test_trace_rejects_strays_on_uninstall(cfg, home):
    write(home / "user", "keep")
    out = traced(cfg, '''
    from pathlib import Path
    def install(): pass
    def uninstall():
        try:
            (Path.home() / "user").unlink()
        except PermissionError:
            pass
    ''', "uninstall", [])
    assert out.rc == 0 and out.strays == [str(home / "user")] and (home / "user").exists()


def test_trace_blocks_writes_into_the_repo(cfg, home, capsys):
    (home / ".gitconfig").symlink_to(write(cfg.root / "git", "x"))
    out = traced(cfg, '''
    from pathlib import Path
    def install():
        try:
            (Path.home() / ".gitconfig").write_text("y")
        except PermissionError:
            pass  # caught, still a failure
    def uninstall(): pass
    ''')
    assert out.rc == 1 and out.tail == "blocked write to ~/.gitconfig: it is a link into the dotfiles repo"
    assert (cfg.root / "git").read_text() == "x"


@pytest.mark.parametrize("call, rc, shown", [
    ("sys.exit(0)", 0, False), ("sys.exit()", 0, False), ("sys.exit(2)", 1, True),
    ("raise ValueError('boom')", 1, True), ("subprocess.run(['true'])", 0, False)])
def test_trace_exit_codes_and_subprocesses(cfg, capsys, call, rc, shown):
    out = traced(cfg, f'''
    import subprocess, sys
    def install():
        {call}
    def uninstall(): pass
    ''')
    assert out.rc == rc and out.sub == call.startswith("subprocess")
    assert ("Traceback" in capsys.readouterr().out) == shown


def test_trace_hides_errors_from_stray_writes_in_exit(cfg, home, capsys):
    out = traced(cfg, '''
    import sys
    from pathlib import Path
    def install(): pass
    def uninstall():
        try:
            (Path.home() / "x").write_text("")
        except PermissionError:
            sys.exit(1)
    ''', "uninstall", [])
    assert out.rc == 1 and out.strays and "Traceback" not in capsys.readouterr().out


# ---- sandboxed runs ---------------------------------------------------------------------------

@needs_sandbox
def test_sandbox_commits_creates_changes_removals_links_and_dir_replacements(cfg, home):
    write(home / "changed", "old")
    write(home / "removed", "x")
    write(home / "tree/a", "x")
    write(home / "was-file", "x")
    write(home / "kept/old", "x")
    (home / "was-link").symlink_to("/x")
    out = execute(cfg, hook(cfg, '''
    import os, shutil
    from pathlib import Path
    H = Path.home()
    def install():
        (H / "new/sub").mkdir(parents=True)
        (H / "new/sub/f").write_text("x")
        os.chmod(H / "new/sub/f", 0o640)
        (H / "changed").write_text("new")
        (H / "removed").unlink()
        (H / "link").symlink_to("/target")
        shutil.rmtree(H / "tree")
        (H / "tree").mkdir()
        (H / "tree/b").write_text("y")
        (H / "was-file").unlink()
        (H / "was-file").mkdir()
        (H / "was-link").unlink()
        (H / "was-link").mkdir()
        (H / "kept/new").write_text("x")  # kept/ itself isn't a change
    def uninstall(): pass
    '''), "install", {}, {}, None)
    assert out.rc == 0
    ops = {Path(c["path"]).relative_to(home).as_posix(): c["op"] for c in out.changes}
    assert ops == {"new": "created", "new/sub": "created", "new/sub/f": "created", "changed": "changed",
                   "removed": "removed", "link": "created", "tree": "replaced", "tree/b": "created",
                   "was-file": "replaced", "was-link": "replaced", "kept/new": "created"}
    assert (home / "new/sub/f").stat().st_mode & 0o777 == 0o640
    assert (home / "changed").read_text() == "new" and not (home / "removed").exists()
    assert os.readlink(home / "link") == "/target"
    assert sorted(p.name for p in (home / "tree").iterdir()) == ["b"]
    assert (home / "was-file").is_dir() and (home / "was-link").is_dir() and not (home / "was-link").is_symlink()


@needs_sandbox
def test_sandbox_strays_and_previews_are_not_committed(cfg, home):
    script = hook(cfg, MARK)
    assert execute(cfg, script, "install", {}, {}, None, commit=False).changes
    assert not (home / ".cache").exists()
    write(home / ".cache/m/marker", "on")
    out = execute(cfg, script, "uninstall", {}, {}, [])
    assert out.strays == [str(home / ".cache")]  # one whiteout for the whole removed tree
    assert (home / ".cache/m/marker").exists()


@needs_sandbox
def test_sandbox_failure_names_a_repo_link(cfg, home):
    (home / ".gitconfig").symlink_to(write(cfg.root / "git", "x"))
    out = execute(cfg, hook(cfg, '''
    from pathlib import Path
    def install(): (Path.home() / ".gitconfig").write_text("y")
    def uninstall(): pass
    '''), "install", {}, {}, None)
    assert out.rc and out.tail == "blocked write to ~/.gitconfig: it is a link into the dotfiles repo"


def test_commit_refuses_files_changed_meanwhile(home, tmp_path):
    upper = tmp_path / "up"
    write(home / "f", "x")
    with pytest.raises(DotmodError, match="~/f changed while the hook ran"):
        hooks._commit(upper, home, [Entry("f", "file", "changed")], 0)
    with pytest.raises(DotmodError, match="~/f changed"):
        hooks._commit(upper, home, [Entry("f", "file", "created")], 0)


def test_rm(tmp_path):
    tmp_path = tmp_path / "rm"
    write(tmp_path / "d/f")
    (tmp_path / "l").symlink_to(tmp_path / "d")
    write(tmp_path / "f")
    for name in ("l", "d", "f", "missing"):
        hooks._rm(tmp_path / name)
    assert list(tmp_path.iterdir()) == []


# ---- install / uninstall bookkeeping ----------------------------------------------------------

def test_install_and_uninstall_round_trip_traced(cfg, home, capsys):
    hook(cfg, MARK)
    assert install_hooks(cfg, {}, ["m"], {"m": LIVE}) == {}
    meta = hooks._meta(cfg, "m")
    assert meta["live"] and {Path(t["path"]).name for t in meta["touched"]} == {".cache", "m", "marker"}
    assert link._hooks_state(cfg)["m"] == link._hook_digest(cfg, "m", {})
    assert (hooks._dir(cfg, "m") / "_hook.py").read_text() == (cfg.modules_dir / "m/_hook.py").read_text()
    assert uninstall_hooks(cfg, {}) == {}
    assert not (home / ".cache/m").exists() and not cfg.hooks_file.exists()
    assert not (cfg.state_dir / "hooks").exists()


@needs_sandbox
def test_install_and_uninstall_round_trip_sandboxed(cfg, home):
    hook(cfg, MARK)
    hook(cfg, 'from pathlib import Path\ndef install(): (Path.home() / "n").write_text("")\n'
              'def uninstall(): (Path.home() / "n").unlink()\n', "n")
    assert install_hooks(cfg, {}, ["m", "n"], {}) == {}
    assert (home / ".cache/m/marker").exists() and not hooks._meta(cfg, "m")["live"]
    assert uninstall_hooks(cfg, {}, ["m"]) == {}  # n is still recorded: its state dir stays
    assert (cfg.state_dir / "hooks").is_dir() and list(link._hooks_state(cfg)) == ["n"]


def test_a_failed_traced_install_stays_recorded_for_undo_and_retry(cfg, capsys):
    hook(cfg, MARK.replace('M.write_text("on")', 'M.write_text("on"); raise RuntimeError("boom")'))
    hook(cfg, MARK.replace("cache/m", "cache/n"), "n")
    failed = install_hooks(cfg, {}, ["m", "n"], {"m": LIVE, "n": LIVE})
    assert list(failed) == ["m"] and "boom" in failed["m"]
    assert link._hooks_state(cfg)["m"] == "" and link._hooks_state(cfg)["n"]
    assert hooks._meta(cfg, "m")["touched"]
    assert "failed, see the end" in capsys.readouterr().out


def test_install_records_subprocess_hooks_as_untraced(cfg):
    hook(cfg, 'import subprocess\ndef install(): subprocess.run(["true"])\ndef uninstall(): subprocess.run(["true"])\n')
    install_hooks(cfg, {}, ["m"], {"m": LIVE})
    assert hooks.UNTRACED == {"m"}
    hooks.UNTRACED.clear()
    uninstall_hooks(cfg, {})
    assert hooks.UNTRACED == {"m"}


def test_install_validates_first(cfg):
    hook(cfg, "def install(): pass\n")
    assert "defines no uninstall()" in install_hooks(cfg, {}, ["m"], {})["m"]


def test_warn_shared(cfg, home, capsys):
    for name in ("a", "b"):
        hook(cfg, '''
        from pathlib import Path
        def install(): (Path.home() / "shared").write_text("NAME")
        def uninstall(): pass
        '''.replace("NAME", name), name)
    install_hooks(cfg, {}, ["a", "b"], {"a": LIVE, "b": LIVE})
    assert "warning: b and a both change ~/shared, the one that runs last wins" in capsys.readouterr().out


def test_leftovers(tmp_path):
    write(tmp_path / "d/known")
    write(tmp_path / "e/foreign")
    write(tmp_path / "f")
    t = lambda p, op="created", d=False: {"path": str(tmp_path / p), "op": op, "dir": d}  # noqa: E731
    rec = {"touched": [t("d", d=True), t("d/known"), t("e", d=True), t("f", "changed"), t("gone")]}
    assert hooks._leftovers(rec) == [str(tmp_path / "d"), str(tmp_path / "d/known")]


def test_uninstall_reports_leftovers_and_retries_with_the_repo_source(cfg, home, capsys):
    hook(cfg, MARK)
    install_hooks(cfg, {}, ["m"], {"m": LIVE})
    hook(cfg, MARK.replace("M.unlink()\n    M.parent.rmdir()\n    M.parent.parent.rmdir()", "pass"))
    (hooks._dir(cfg, "m") / "_hook.py").write_text((cfg.modules_dir / "m/_hook.py").read_text())
    failed = uninstall_hooks(cfg, {})
    assert failed["m"][0].startswith("leftover ~/.cache")
    assert hooks._meta(cfg, "m")["leftover"] and "m" in link._hooks_state(cfg)
    hook(cfg, MARK)  # fixed in the repo: used because the stored one left things behind
    assert uninstall_hooks(cfg, {}) == {}
    assert not (home / ".cache/m").exists()


def test_uninstall_falls_back_to_the_repo_source_on_a_stray(cfg, home, capsys):
    hook(cfg, MARK)
    install_hooks(cfg, {}, ["m"], {"m": LIVE})
    write(home / "user", "keep")
    (hooks._dir(cfg, "m") / "_hook.py").write_text(MARK.replace("M.unlink()", '(Path.home() / "user").unlink(); M.unlink()'))
    assert uninstall_hooks(cfg, {}) == {}
    assert "retrying with the repo's _hook.py" in capsys.readouterr().out and (home / "user").exists()


def test_uninstall_reports_strays_and_failures(cfg, home):
    hook(cfg, MARK)
    install_hooks(cfg, {}, ["m"], {"m": LIVE})
    write(home / "user", "keep")
    bad = MARK.replace("M.unlink()", '(Path.home() / "user").unlink(); M.unlink()')
    hook(cfg, bad)
    (hooks._dir(cfg, "m") / "_hook.py").write_text(bad)
    assert uninstall_hooks(cfg, {})["m"] == ["stray write to ~/user (install() never touched it)"]
    hook(cfg, MARK.replace("M.unlink()", "raise RuntimeError('nope')"))
    (hooks._dir(cfg, "m") / "_hook.py").unlink()
    (hooks._dir(cfg, "m") / "meta.json").unlink()  # no record: the repo source runs, unchecked
    assert "nope" in uninstall_hooks(cfg, {})["m"][0]


def test_uninstall_without_any_source_forgets_the_hook(cfg, capsys):
    link._write_hooks(cfg, {"gone": "x", "other": "y"})
    assert uninstall_hooks(cfg, {}, ["gone"]) == {}
    assert link._hooks_state(cfg) == {"other": "y"}
    assert "no source for gone found" in capsys.readouterr().out


def test_uninstall_reports_os_errors(cfg, monkeypatch):
    hook(cfg, MARK)
    link._write_hooks(cfg, {"m": "x"})

    def boom(*a, **kw):
        raise OSError("disk on fire")

    monkeypatch.setattr(hooks, "execute", boom)
    assert uninstall_hooks(cfg, {}) == {"m": ["disk on fire"]}


# ---- preview and check ------------------------------------------------------------------------

@needs_sandbox
def test_preview(cfg, home, capsys, monkeypatch):
    hook(cfg, MARK)
    hook(cfg, "def install(): raise SystemExit(3)\ndef uninstall(): pass\n", "bad")
    hook(cfg, MARK, "live")
    hooks.preview(cfg, {}, ["m", "bad", "live", "none"], {"live": LIVE})
    out = capsys.readouterr().out
    assert "    created  ~/.cache/m/marker" in out and "bad: preview failed (install() raised)" in out
    assert "live" not in out.replace("deliver", "") and not (home / ".cache").exists()
    monkeypatch.setattr(hooks, "execute", lambda *a, **kw: (_ for _ in ()).throw(DotmodError("x")))
    hooks.preview(cfg, {}, ["m"], {})
    assert "m: preview failed: x" in capsys.readouterr().out


def test_preview_needs_the_sandbox(cfg, monkeypatch, capsys):
    monkeypatch.setattr(hooks, "sandbox_ok", lambda: False)
    hooks.preview(cfg, {}, ["m"], {})
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("sandboxed", [
    pytest.param(True, marks=needs_sandbox), False])
def test_check(cfg, home, capsys, monkeypatch, sandboxed):
    opts = {} if sandboxed else LIVE
    hook(cfg, MARK)
    assert hooks.check(cfg, "m", {}, opts)
    out = capsys.readouterr().out
    assert "install   created  ~/.cache/m/marker" in out and "uninstall removed  ~/.cache/m" in out
    hook(cfg, MARK.replace("M.unlink()\n    M.parent.rmdir()\n    M.parent.parent.rmdir()", 'import os; os.chmod(M, 0o600)'))
    assert not hooks.check(cfg, "m", {}, opts)
    out = capsys.readouterr().out
    assert "uninstall changed  ~/.cache/m/marker" in out and "!! leftover: ~/.cache/m/marker" in out
    hook(cfg, MARK.replace("def uninstall():", "def uninstall():\n    raise SystemExit(1)"))
    assert not hooks.check(cfg, "m", {}, opts)
    assert "!! uninstall() failed" in capsys.readouterr().out
    assert not (home / ".cache").exists()


def test_snapshot(tmp_path):
    write(tmp_path / "d/f", "x", 0o640)
    (tmp_path / "l").symlink_to("d")
    snap = hooks._snapshot(tmp_path)
    assert snap["~/l"] == ("link", "d") and snap["~/d"][0] == "dir" and snap["~/d/f"][::2] == ("file", 0o640)


def test_outcome_defaults():
    assert Outcome() == Outcome(0, [], [], False, "")
