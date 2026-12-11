"""Hooks: plain install()/uninstall() functions in a module's _hook.py.

Real runs happen in a bwrap sandbox whose $HOME is an overlay (writes land in a scratch dir),
so what a hook changes is known exactly, checked, and only then committed to the real $HOME.
Where bwrap can't run (macos, windows, `live = true` hooks, no user namespaces) the hook runs
in-process under a python audit hook that records, and for uninstall() blocks, file writes.
Per hook, state_dir/hooks/<key>/ keeps the source that ran and the set of paths install() touched.
"""

import ast
import functools
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from dotmod.config import Config, DotmodError
from dotmod.link import _hook_digest, _hooks_state, _write_hooks, paint, step, tilde
from dotmod.module import HOOK, Module

# prints an exception's traceback from the first frame in the hook file on, without the runner's frames
SHOW = """
def show(e):
    import traceback
    tb = e.__traceback__
    while tb and tb.tb_frame.f_code.co_filename != sys.argv[1]:
        tb = tb.tb_next
    traceback.print_exception(type(e), e, tb)
"""

# imports a hook file and calls its install() or uninstall()
RUNNER = """
import importlib.util, sys
sys.dont_write_bytecode = True
""" + SHOW + """
try:
    spec = importlib.util.spec_from_file_location("dotmod_hook", sys.argv[1])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    getattr(mod, sys.argv[2])()
except Exception as e:
    show(e)
    sys.exit(1)
"""

# like RUNNER, but records writes under $HOME; uninstall may only touch `allowed` (None = no check)
TRACER = """
import importlib.util, json, os, sys
sys.dont_write_bytecode = True
script, action, out, allowed_json, home, repo = sys.argv[1:7]
allowed = None if allowed_json == "null" else set(json.loads(allowed_json))
touched, strays, blocked, state = [], [], [], {"sub": False, "on": True}
WRITE = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
""" + SHOW + """


def note(op, path, is_dir=False, follow=False):
    if isinstance(path, int) or not state["on"]:
        return
    path = os.path.abspath(os.fsdecode(path))
    # writing a file follows its link; removing, renaming or creating one changes only its parent dir
    real = os.path.realpath(path) if follow else os.path.join(os.path.realpath(os.path.dirname(path)),
                                                               os.path.basename(path))
    if real == repo or real.startswith(repo + os.sep):
        blocked.append(path)  # recorded, so a hook that catches the error still fails
        raise PermissionError(f"dotmod: {path} is in the dotfiles repo ({real}), hooks may not write there")
    if not path.startswith(home + os.sep):
        return
    if action == "uninstall" and allowed is not None and path not in allowed:
        strays.append(path)
        raise PermissionError(f"dotmod: stray write to {path}")
    touched.append({"path": path, "op": op, "dir": is_dir})


def at(path, dir_fd):
    # rmtree removes by dir fd + bare name: resolve against that dir, not the cwd
    if dir_fd is None or dir_fd < 0 or isinstance(path, int) or os.path.isabs(path):
        return path
    try:
        base = os.readlink(f"/proc/self/fd/{dir_fd}")
    except OSError:
        import fcntl  # macos
        base = os.fsdecode(fcntl.fcntl(dir_fd, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\\0"))
    return os.path.join(base, os.fsdecode(path))


def audit(event, args):
    if event == "open" and args[2] & WRITE:
        note("changed" if os.path.lexists(args[0]) else "created", args[0], follow=True)
    elif event == "os.mkdir" and not os.path.lexists(at(args[0], args[2])):
        note("created", at(args[0], args[2]), True)
    elif event in ("os.remove", "os.rmdir") and os.path.lexists(at(args[0], args[1])):
        note("removed", at(args[0], args[1]))
    elif event == "os.rename":
        note("removed", at(args[0], args[2]))
        note("created", at(args[1], args[3]))
    elif event == "os.chmod":
        note("changed", at(args[0], args[2]), follow=True)
    elif event == "os.truncate":
        note("changed", args[0], follow=True)
    elif event == "os.symlink":
        note("created", at(args[1], args[2]))
    elif event == "os.link":
        note("created", at(args[1], args[3]))
    elif event in ("subprocess.Popen", "os.system"):
        state["sub"] = True


code = 0
sys.addaudithook(audit)
try:
    spec = importlib.util.spec_from_file_location("dotmod_hook", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    getattr(mod, action)()
except SystemExit as e:
    if e.code not in (0, None):  # sys.exit(0) / sys.exit() is a clean finish, as in RUNNER
        code = 1
        if not strays and not blocked:
            show(e)
except BaseException as e:
    code = 1
    if not strays and not blocked:  # dotmod reports these itself
        show(e)
state["on"] = False
code = code or bool(blocked)
with open(out, "w") as f:
    json.dump({"touched": touched, "strays": strays, "blocked": blocked, "sub": state["sub"]}, f)
sys.exit(code)
"""


def options(mod: Module) -> dict:
    """The module.toml keys that change how its hooks run."""
    return {k: bool(mod.meta.get(k, False)) for k in ("live", "network", "always_run")}


# ---- static lint ---------------------------------------------------------------------------

WRITERS = {"write_text", "write_bytes", "mkdir", "touch", "symlink_to", "hardlink_to"}


def _tree(script: Path) -> ast.Module:
    try:
        return ast.parse(script.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        raise DotmodError(f"{script}: {exc}") from None


def validate(folder: str, script: Path) -> None:
    """A hook must define install() and uninstall()."""
    names: set[str] = set()
    for n in _tree(script).body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(n.name)
        elif isinstance(n, ast.Assign):
            names |= {t.id for t in n.targets if isinstance(t, ast.Name)}
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            names |= {(a.asname or a.name).split(".")[0] for a in n.names}
    for fn in ("install", "uninstall"):
        if fn not in names:
            raise DotmodError(f"hook {folder}: {script} defines no {fn}()")


def lint(script: Path) -> list[str]:
    """Paths install() visibly writes that uninstall() never mentions (best effort, can't prove anything)."""
    tree = _tree(script)
    consts = {t.id: n.value for n in tree.body if isinstance(n, ast.Assign)
              for t in n.targets if isinstance(t, ast.Name)}
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}

    def ev(node: ast.AST, depth: int = 0) -> str | None:
        if depth > 20:
            return None
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name) and node.id in consts:
            return ev(consts[node.id], depth + 1)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left, right = ev(node.left, depth + 1), ev(node.right, depth + 1)
            return f"{left}/{right}" if left is not None and right is not None else None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "home" and not node.args:
                return "~"
            if node.func.attr == "expanduser":
                return ev(node.func.value, depth + 1)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Path" \
                and len(node.args) == 1:
            return ev(node.args[0], depth + 1)
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            inner = ev(node.value, depth + 1)
            return inner.rpartition("/")[0] if inner and "/" in inner else None
        return None

    if "install" not in funcs or "uninstall" not in funcs:
        return []
    written: dict[str, None] = {}
    for n in ast.walk(funcs["install"]):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in WRITERS:
            path = ev(n.func.value)
            if path:
                written[path] = None
    mentioned = {p for n in ast.walk(funcs["uninstall"]) if isinstance(n, ast.expr) and (p := ev(n))}
    return [f"install() writes {p} but uninstall() never mentions it" for p in written if p not in mentioned]


# ---- running -------------------------------------------------------------------------------

def _overlay_works(base: str) -> str:
    """Try a bwrap overlay with its upper dir in base; return the error, or "" if it works."""
    try:
        t = tempfile.TemporaryDirectory(dir=base)
    except OSError as exc:
        return f"{base}: {exc.strerror}"
    with t:
        lo, up, wk = (Path(t.name) / n for n in ("lo", "up", "wk"))
        for d in (lo, up, wk):
            d.mkdir()
        r = subprocess.run(["bwrap", "--unshare-user", "--ro-bind", "/", "/", "--tmpfs", "/tmp",
                            "--overlay-src", str(lo), "--overlay", str(up), str(wk), "/tmp/ov",
                            "true"], capture_output=True, text=True, env=_environ())
    if r.returncode == 0:
        return ""
    err = (r.stderr.strip().splitlines() or [f"exit code {r.returncode}"])[-1]
    if "Unknown option --overlay" in err:
        ver = subprocess.run(["bwrap", "--version"], capture_output=True, text=True).stdout.strip()
        return f"{ver or 'bwrap'} has no --overlay, needs bubblewrap >= 0.11.0"
    return f"{base}: {err}"


@functools.cache
def _probe() -> tuple[str | None, str]:
    """Find a scratch dir where a bwrap overlay works; return it, or None and why not."""
    if sys.platform != "linux":
        return None, f"bwrap is linux only, this is {sys.platform}"
    if not shutil.which("bwrap"):
        return None, "bwrap not found in PATH"
    errors = []
    for base in (tempfile.gettempdir(), os.environ.get("XDG_RUNTIME_DIR"), "/dev/shm"):
        if base:
            err = _overlay_works(base)
            if not err:
                return base, ""
            if err not in errors:
                errors.append(err)
    return None, "; ".join(errors)


def scratch_base() -> str | None:
    """A dir for overlay upper dirs: overlayfs refuses to sit on another overlayfs (containers' /tmp)."""
    return _probe()[0]


def sandbox_ok() -> bool:
    """Can bwrap run here with a rootless overlay?"""
    return scratch_base() is not None


def sandbox_problem() -> str:
    """Why the bwrap sandbox can't run here, or "" if it can."""
    return _probe()[1]


@dataclass
class Outcome:
    rc: int = 0
    changes: list[dict] = field(default_factory=list)  # {"path", "op", "dir"}
    strays: list[str] = field(default_factory=list)
    sub: bool = False
    tail: str = ""  # last line the hook printed, usually the error


# hooks that ran subprocesses (whose writes aren't traced), reported once at the end
UNTRACED: set[str] = set()
OUT_PREFIX = "         │ "


def _run(cmd: list[str], env: dict[str, str], cwd: Path | None = None) -> tuple[int, str]:
    """Run a hook process with its output indented under dotmod's; returns exit code and last line."""
    tail = ""
    with subprocess.Popen(cmd, env={**env, "PYTHONUNBUFFERED": "1"}, cwd=cwd,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            print(paint(OUT_PREFIX, "dim") + line, flush=True)
            tail = line.strip() or tail
    return proc.returncode, tail


@dataclass
class Entry:
    rel: str
    kind: str  # file | link | dir | gone
    op: str    # created | changed | removed | replaced


def _hook_env(cfg: Config, folder: str, env: dict[str, str]) -> dict[str, str]:
    """Facts plus DOTMOD_MODULE_DIR: sandboxed hooks run from a copy, so __file__ isn't the module."""
    return {**env, "DOTMOD_MODULE_DIR": str(cfg.modules_dir / folder)}


def _environ() -> dict[str, str]:
    """os.environ as the user started dotmod; the pyinstaller bootloader overrides LD_LIBRARY_PATH."""
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG")
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


@functools.cache
def _python() -> str:
    """Interpreter for hook code: in a pyinstaller build sys.executable is dotmod itself."""
    if not getattr(sys, "frozen", False):
        return sys.executable
    for name in ("python3", "python"):
        # run it: -P needs 3.11 (stock macos has 3.9) and the windows store alias is a stub that fails
        if (py := shutil.which(name)) and subprocess.run(
                [py, "-c", "import sys; sys.exit(sys.version_info < (3, 11))"],
                capture_output=True, env=_environ()).returncode == 0:
            return py
    raise DotmodError("hooks need python >= 3.11 on PATH (this dotmod binary can't run them itself)")


def _bwrap(home: Path, script: Path, action: str, network: bool, mounts: list[str], repo: Path) -> list[str]:
    repo_dir = os.path.realpath(repo)  # read-only even inside the $HOME overlay: links into it can't write it
    cmd = ["bwrap", "--unshare-user", "--die-with-parent", *([] if network else ["--unshare-net"]),
           "--ro-bind", "/", "/", "--tmpfs", "/tmp", *mounts, "--ro-bind-try", repo_dir, repo_dir,
           "--ro-bind", str(script), "/tmp/dotmod-hook.py", "--chdir", str(home)]
    return cmd + [_python(), "-P", "-c", RUNNER, "/tmp/dotmod-hook.py", action]


def _scan(upper: Path, home: Path) -> list[Entry]:
    """What the hook changed, read from the overlay's upper dir (whiteouts are 0:0 char devices)."""
    entries = []
    for dirpath, dirs, files in os.walk(upper):
        for name in sorted(dirs + files):
            path = Path(dirpath) / name
            rel = path.relative_to(upper)
            real = home / rel
            st = path.lstat()
            if stat.S_ISCHR(st.st_mode) and st.st_rdev == 0:
                if os.path.lexists(real):
                    entries.append(Entry(rel.as_posix(), "gone", "removed"))
            elif stat.S_ISDIR(st.st_mode):
                try:
                    opaque = os.getxattr(path, "user.overlay.opaque") == b"y"
                except OSError:
                    opaque = False
                if not os.path.lexists(real):
                    entries.append(Entry(rel.as_posix(), "dir", "created"))
                elif opaque or real.is_symlink() or not real.is_dir():
                    entries.append(Entry(rel.as_posix(), "dir", "replaced"))
            else:
                entries.append(Entry(rel.as_posix(), "link" if stat.S_ISLNK(st.st_mode) else "file",
                                     "changed" if os.path.lexists(real) else "created"))
    return entries


def _rm(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif os.path.lexists(path):
        path.unlink()


def _commit(upper: Path, home: Path, entries: list[Entry], t0: int) -> None:
    """Copy the overlay's changes to the real home, unless a file changed while the hook ran."""
    stale = [e.rel for e in entries if e.kind != "dir" and (
        (e.op == "created" and os.path.lexists(home / e.rel))
        or (e.op != "created" and os.path.lexists(home / e.rel) and not (home / e.rel).is_dir()
            and (home / e.rel).lstat().st_mtime_ns > t0))]
    if stale:
        raise DotmodError(f"~/{stale[0]} changed while the hook ran, nothing was committed: re-run")
    for e in sorted((e for e in entries if e.kind == "gone"), key=lambda e: e.rel, reverse=True):
        _rm(home / e.rel)
    for e in sorted((e for e in entries if e.kind != "gone"), key=lambda e: e.rel):
        real, src = home / e.rel, upper / e.rel
        if e.kind == "dir":
            if e.op == "replaced":
                _rm(real)
            real.mkdir(exist_ok=True)
            continue
        _rm(real)
        if e.kind == "link":
            real.symlink_to(os.readlink(src))
        else:
            shutil.copyfile(src, real)
            real.chmod(stat.S_IMODE(src.lstat().st_mode))


def _hidden(cfg: Config, home: Path) -> list[str]:
    """Existing dirs under $HOME the sandbox masks: keys and dotmod's own data."""
    dirs = [home / ".ssh", home / ".gnupg", cfg.identity.parent, cfg.state_dir]
    return [str(d) for d in dirs if d != home and home in d.parents and d.is_dir()]


def _trace(script: Path, action: str, env: dict[str, str], allowed: list[str] | None, home: Path,
           repo: Path) -> Outcome:
    fd, out = tempfile.mkstemp()
    os.close(fd)
    try:
        rc, tail = _run([_python(), "-P", "-c", TRACER, str(script), action, out,
                         json.dumps(allowed), str(home), os.path.realpath(repo)], {**_environ(), **env})
        data = json.loads(Path(out).read_text() or "{}")
    finally:
        os.unlink(out)
    if data.get("blocked"):
        rc, tail = rc or 1, f"blocked write to {tilde(data['blocked'][0])}: it is a link into the dotfiles repo"
    return Outcome(rc, data.get("touched", []), data.get("strays", []), data.get("sub", False), tail)


def _repo_write(tail: str, repo: Path) -> str:
    """The traced hooks' message, if a sandboxed hook failed writing a link into the read-only repo."""
    m = re.search(r"\[Errno 30\] [^:]+: '(.+)'$", tail)
    real = os.path.realpath(m[1]) if m else ""
    root = os.path.realpath(repo)
    if real == root or real.startswith(root + os.sep):
        return f"blocked write to {tilde(m[1])}: it is a link into the dotfiles repo"
    return ""


def execute(cfg: Config, script: Path, action: str, env: dict[str, str], opts: dict,
            allowed: list[str] | None, commit: bool = True) -> Outcome:
    """Run one hook function; sandboxed and committed only if clean, else traced."""
    home = Path.home()
    if opts.get("live") or not sandbox_ok():
        return _trace(script, action, env, allowed, home, cfg.root)
    with tempfile.TemporaryDirectory(dir=scratch_base()) as tmp:
        upper, work = Path(tmp) / "up", Path(tmp) / "work"
        upper.mkdir()
        work.mkdir()
        mounts = ["--overlay-src", str(home), "--overlay", str(upper), str(work), str(home)]
        for d in _hidden(cfg, home):
            mounts += ["--tmpfs", d]
        t0 = time.time_ns()
        rc, tail = _run(_bwrap(home, script, action, bool(opts.get("network")), mounts,
                               cfg.root), {**_environ(), **env, "TMPDIR": "/tmp"})
        if rc:
            return Outcome(rc, tail=_repo_write(tail, cfg.root) or tail)
        entries = _scan(upper, home)
        out = Outcome(0, [{"path": str(home / e.rel), "op": e.op, "dir": e.kind == "dir"} for e in entries])
        if allowed is not None and action == "uninstall":
            out.strays = [c["path"] for c in out.changes if c["path"] not in allowed]
        if commit and not out.strays:
            _commit(upper, home, entries, t0)
        return out


# ---- state ---------------------------------------------------------------------------------

def _dir(cfg: Config, folder: str) -> Path:
    return cfg.state_dir / "hooks" / folder.replace("/", "__")


def _meta(cfg: Config, folder: str) -> dict | None:
    path = _dir(cfg, folder) / "meta.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _save(cfg: Config, folder: str, script: Path | None, meta: dict) -> None:
    d = _dir(cfg, folder)
    d.mkdir(parents=True, exist_ok=True)
    if script is not None:
        shutil.copyfile(script, d / HOOK)
    (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")


def _forget(cfg: Config, folder: str) -> None:
    shutil.rmtree(_dir(cfg, folder), ignore_errors=True)
    try:
        (cfg.state_dir / "hooks").rmdir()
    except OSError:
        pass


def warn_lint(folder: str, script: Path) -> None:
    """Print static lint warnings for one hook."""
    for w in lint(script):
        print(paint(f"    warning: {folder}: {w}", "yellow"))


def _failed() -> None:
    print(paint(f"{'':<8} ✗ failed, see the end", "red"))


def install_hooks(cfg: Config, env: dict[str, str], folders: list[str], opts: dict[str, dict]) -> dict[str, str]:
    """Run install() for these hooks; the touched set and source are stored for the undo.

    A failing hook doesn't stop the others; returns why each failed hook failed.
    """
    recorded = _hooks_state(cfg)
    failed: dict[str, str] = {}
    for folder in folders:
        try:
            _install_one(cfg, env, folder, opts.get(folder, {}), recorded)
        except DotmodError as exc:
            _failed()
            failed[folder] = str(exc)
    return failed


def _install_one(cfg: Config, env: dict[str, str], folder: str, o: dict, recorded: dict[str, str]) -> None:
    """Run and record one hook's install()."""
    script = cfg.modules_dir / folder / HOOK
    step("install", folder)
    validate(folder, script)
    warn_lint(folder, script)
    traced = o.get("live") or not sandbox_ok()
    if traced:  # writes happen as it runs, so record first: a failing hook is still undone
        recorded[folder] = ""  # never matches a digest, so a failure is undone and retried
        _write_hooks(cfg, recorded)
    out = execute(cfg, script, "install", _hook_env(cfg, folder, env), o, None)
    meta = {"live": bool(o.get("live")), "network": bool(o.get("network")), "touched": out.changes,
            "leftover": []}
    if traced:
        _save(cfg, folder, script, meta)
    if out.sub:
        UNTRACED.add(folder)
    if out.rc:
        raise DotmodError(out.tail or "install() failed")
    _save(cfg, folder, script, meta)
    recorded[folder] = _hook_digest(cfg, folder, env) or ""
    _write_hooks(cfg, recorded)
    _warn_shared(cfg, folder, out.changes, recorded)


def _warn_shared(cfg: Config, folder: str, changes: list[dict], recorded: dict[str, str]) -> None:
    """Warn when this hook wrote a file another recorded hook also wrote: the last one wins."""
    mine = {c["path"] for c in changes if not c["dir"]}
    for other in recorded:
        rec = _meta(cfg, other) if other != folder else None
        for path in sorted(mine & {t["path"] for t in (rec or {}).get("touched", []) if not t["dir"]}):
            print(paint(f"    warning: {folder} and {other} both change {tilde(path)}, "
                        "the one that runs last wins", "yellow"))


def _leftovers(rec: dict) -> list[str]:
    """Paths install() created that are still there (dirs only if nothing else lives in them)."""
    known = {t["path"] for t in rec["touched"]}
    left = []
    for t in rec["touched"]:
        p = Path(t["path"])
        if t["op"] != "created" or not os.path.lexists(p):
            continue
        if t["dir"] and p.is_dir() and any(str(c) not in known for c in p.iterdir()):
            continue
        left.append(t["path"])
    return left


def uninstall_hooks(cfg: Config, env: dict[str, str], folders: list[str] | None = None) -> dict[str, list[str]]:
    """Run uninstall() (newest first) from the stored source, checked against what install() touched.

    Returns the problems per hook that failed; those stay recorded so the next run retries.
    """
    recorded = _hooks_state(cfg)
    failed: dict[str, list[str]] = {}
    for folder in reversed(folders if folders is not None else list(recorded)):
        rec = _meta(cfg, folder)
        repo = cfg.modules_dir / folder / HOOK
        stored = _dir(cfg, folder) / HOOK
        # a stored source that left things behind is replaced by the (presumably fixed) repo one
        script = repo if repo.is_file() and (not stored.is_file() or (rec or {}).get("leftover")) else stored
        if not script.is_file():
            print(paint(f"    warning: no source for {folder} found - skipping its undo", "yellow"))
            recorded.pop(folder, None)
            _write_hooks(cfg, recorded)
            continue
        step("undo", folder)
        problems: list[str] = []
        allowed = [t["path"] for t in rec["touched"]] if rec else None
        try:
            out = execute(cfg, script, "uninstall", _hook_env(cfg, folder, env), rec or {}, allowed)
            if (out.strays or out.tail.startswith("blocked write")) and script == stored and repo.is_file() and repo.read_bytes() != stored.read_bytes():
                # a rejected or blocked stored undo would fail forever: try the repo source, same checks
                step("", "retrying with the repo's _hook.py")
                out = execute(cfg, repo, "uninstall", _hook_env(cfg, folder, env), rec or {}, allowed)
            if out.sub:
                UNTRACED.add(folder)
            problems += [f"stray write to {tilde(p)} (install() never touched it)" for p in out.strays]
            if out.rc and not out.strays:
                problems.append(out.tail or "uninstall() failed")
            left = _leftovers(rec) if rec and not out.rc and not out.strays else []
            problems += [f"leftover {tilde(p)} (install() created it, uninstall() left it)" for p in left]
        except (DotmodError, OSError) as exc:
            problems.append(str(exc))
        if problems:
            _failed()
            failed[folder] = problems
            if rec and any(p.startswith("leftover") for p in problems):
                rec["leftover"] = left
                _save(cfg, folder, None, rec)
            continue
        _forget(cfg, folder)
        recorded.pop(folder, None)
        _write_hooks(cfg, recorded)
    if not recorded and cfg.hooks_file.exists():
        cfg.hooks_file.unlink()
    return failed


def preview(cfg: Config, env: dict[str, str], folders: list[str], opts: dict[str, dict]) -> None:
    """List what each install() would change, run in the sandbox without committing."""
    if not sandbox_ok():
        return
    for folder in folders:
        o = opts.get(folder, {})
        script = cfg.modules_dir / folder / HOOK
        if o.get("live") or o.get("network") or not script.is_file():  # network hooks have real effects
            continue
        try:
            out = execute(cfg, script, "install", _hook_env(cfg, folder, env), o, None, commit=False)
        except DotmodError as exc:
            print(f"    {folder}: preview failed: {exc}")
            continue
        if out.rc:
            print(f"    {folder}: preview failed (install() raised)")
        for c in out.changes:
            print(f"    {c['op']:<8} {tilde(c['path'])}")


# ---- round trip on a fresh home ------------------------------------------------------------

def _snapshot(home: Path) -> dict[str, tuple]:
    snap = {}
    for p in sorted(home.rglob("*")):
        st = p.lstat()
        if p.is_symlink():
            what = ("link", os.readlink(p))
        elif p.is_dir():
            what = ("dir", stat.S_IMODE(st.st_mode))
        else:
            what = ("file", hashlib.sha256(p.read_bytes()).hexdigest(), stat.S_IMODE(st.st_mode))
        snap[f"~/{p.relative_to(home).as_posix()}"] = what
    return snap


def check(cfg: Config, folder: str, env: dict[str, str], opts: dict) -> bool:
    """install() then uninstall() over an empty home: after both it must be empty again."""
    script = cfg.modules_dir / folder / HOOK
    validate(folder, script)
    print(f"check {folder}")
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve() / "home"
        home.mkdir()
        fake = {**_environ(), **_hook_env(cfg, folder, env), "HOME": str(home), "USERPROFILE": str(home),
                "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local/share"),
                "XDG_STATE_HOME": str(home / ".local/state"), "XDG_CACHE_HOME": str(home / ".cache")}
        sandboxed = sandbox_ok() and not opts.get("live")
        snaps = [_snapshot(home)]
        for action in ("install", "uninstall"):
            if sandboxed:
                cmd = _bwrap(home, script, action, bool(opts.get("network")), ["--bind", str(home), str(home)],
                             cfg.root)
            else:
                cmd = [_python(), "-P", "-c", RUNNER, str(script), action]
            rc, _ = _run(cmd, {**fake, **({"TMPDIR": "/tmp"} if sandboxed else {})}, home)
            if rc:
                print(f"!! {action}() failed")
                return False
            snaps.append(_snapshot(home))
            before, after = snaps[-2], snaps[-1]
            for p in sorted(after.keys() | before.keys()):
                op = "removed" if p not in after else "created" if p not in before else \
                    "changed" if before[p] != after[p] else ""
                if op:
                    print(f"{action:<9} {op:<8} {p}")
        left = sorted(p for p in snaps[2] if snaps[2][p] != snaps[0].get(p))
        for p in left:
            print(f"!! leftover: {p} created by install(), still there after uninstall()")
        return not left
