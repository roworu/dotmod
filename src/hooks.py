"""Hooks: plain install()/uninstall() functions in a module's _hook.py or _hook.sh, run as they are.

A hook must be safe to run again: `apply` reruns install() whenever the hook's source or a file
in the module's _data/ changes.
state.json keeps "module -> source hash" per hook that ran, so a disabled module's uninstall()
still runs and an unchanged hook isn't rerun.
"""

lazy import functools
lazy import hashlib
lazy import os
lazy import shutil
lazy import subprocess
lazy import sys
lazy import tempfile
lazy import threading
lazy import time
lazy from pathlib import Path

lazy from dotmod import ui
lazy from dotmod.config import Config, DotmodError
lazy from dotmod.link import read_state, write_state
lazy from dotmod.module import CACHE_DIRS, Module, load_module, missing_tools

# imports a hook file and calls install() or uninstall() (a missing uninstall() is a no-op);
# an exception's traceback starts at the first frame in the hook file
RUNNER = """
import importlib.util, sys, traceback
sys.dont_write_bytecode = True
script, action = sys.argv[1:3]
try:
    spec = importlib.util.spec_from_file_location("dotmod_hook", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fn = getattr(mod, action, None)
    if fn is None:
        sys.exit(0 if action == "uninstall" else f"{script} defines no {action}()")
    fn()
except Exception as e:
    tb = e.__traceback__
    while tb and tb.tb_frame.f_code.co_filename != script:
        tb = tb.tb_next
    traceback.print_exception(type(e), e, tb)
    sys.exit(1)
"""
# sources a bash hook and calls install or uninstall the same way, under `set -e`
BASH_RUNNER = """
set -e
source "$1"
if declare -F "$2" >/dev/null; then "$2"
elif [ "$2" != uninstall ]; then echo "$1 defines no $2()" >&2; exit 1
fi
"""
OUT = "  │ "
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
VERBOSE = False  # stream hook output even on a terminal (--verbose)
NOTES: list[tuple[str, str]] = []  # (module, line) hooks wrote to $DOTMOD_NOTES, shown at the end


def digest(mod: Module) -> str:
    """Hash of the hook's source and the module's _data/ files: install() reruns when it changes."""
    h = hashlib.sha256(mod.hook.read_bytes())
    data = mod.path / "_data"
    for src in sorted(data.rglob("*")):
        rel = src.relative_to(data)
        if src.is_file() and not CACHE_DIRS.intersection(rel.parts):
            h.update(rel.as_posix().encode("utf-8", "surrogateescape") + b"\0")
            h.update(hashlib.sha256(src.read_bytes()).digest())
    return h.hexdigest()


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
def python() -> str:
    """Interpreter for hook code: in a pyinstaller build sys.executable is dotmod itself."""
    if not getattr(sys, "frozen", False):
        return sys.executable
    for name in ("python3", "python"):
        # run it: the windows store alias is a stub that fails
        if (py := shutil.which(name)) and subprocess.run(
                [py, "-c", "import sys; sys.exit(sys.version_info < (3, 11))"],
                capture_output=True, env=_environ()).returncode == 0:
            return py
    raise DotmodError("hooks need python >= 3.11 on PATH (this dotmod binary can't run them itself)")


def _command(mod: Module, action: str) -> list[str]:
    """How to run the hook's action: python for _hook.py, bash for _hook.sh."""
    if mod.hook.suffix != ".sh":
        return [python(), "-P", "-c", RUNNER, str(mod.hook), action]
    if not (bash := shutil.which("bash")):
        raise DotmodError(f"{mod.name}: _hook.sh needs bash on PATH")
    return [bash, "-c", BASH_RUNNER, "bash", str(mod.hook), action]


def _read(proc: subprocess.Popen, lines: list[str], echo: bool) -> None:
    """Collect the hook's output lines, printing them indented if echo."""
    for raw in proc.stdout:
        line = raw.decode("utf-8", "replace").rstrip()
        lines.append(line)
        if echo:
            print(ui.paint(OUT, "dim") + line, flush=True)


def _spin(reader: threading.Thread, lines: list[str], title: str, width: int) -> None:
    """Redraw one status line with the hook's last output line until it is done."""
    i = 0
    while reader.is_alive():
        last = next((ln.split("\r")[-1].strip() for ln in reversed(lines) if ln.strip()), "")
        print(f"\r\033[K{ui.paint(SPIN[i % len(SPIN)], 'cyan')} {title}  {ui.paint(last[:width], 'dim')}",
              end="", flush=True)
        i += 1
        reader.join(0.1)
    print("\r\033[K", end="", flush=True)


def run(cfg: Config, mod: Module, action: str) -> str:
    """Run one hook function; returns "" on success, else why it failed.

    On a terminal the output is hidden behind a status line and shown only if the hook fails;
    otherwise (or with --verbose) it is streamed indented.
    """
    live = not VERBOSE and sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
    title = f"{mod.name} {ui.paint(action, 'dim')}"
    lines: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        notes = Path(tmp) / "notes"
        env = {**_environ(), "PYTHONUNBUFFERED": "1", "DOTMOD_MODULE_DIR": str(mod.hook.parent),
               "DOTMOD_PROFILE": cfg.profile, "DOTMOD_NOTES": str(notes)}
        t0 = time.monotonic()
        if not live:
            ui.row("▸", title, "cyan", indent=0)
        with subprocess.Popen(_command(mod, action), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
            if live:
                reader = threading.Thread(target=_read, args=(proc, lines, False), daemon=True)
                reader.start()
                _spin(reader, lines, title, shutil.get_terminal_size().columns - len(mod.name) - len(action) - 6)
            else:
                _read(proc, lines, True)
        if notes.exists():
            NOTES.extend((mod.name, ln) for ln in notes.read_text("utf-8", "replace").splitlines() if ln.strip())
    took = f"{time.monotonic() - t0:.1f}s"
    if proc.returncode:
        if live:
            ui.row("▸", title, "cyan", indent=0)
            for line in lines:
                print(ui.paint(OUT, "dim") + line)
        ui.row("✗", f"{mod.name} {action} failed", "red", took, indent=0)
        return next((ln.strip() for ln in reversed(lines) if ln.strip()), f"{action}() failed")
    ui.row("✓", f"{mod.name} {action}", "green", took, indent=0)
    return ""


def install(cfg: Config, mods: list[Module]) -> dict[str, str]:
    """Run install() of each module; returns why each failed one failed.

    A hook is recorded before it runs, so one that fails halfway is still undone when disabled,
    and is retried on the next apply.
    """
    state = read_state(cfg)
    failed = {}
    for mod in mods:
        for tool in missing_tools(mod):
            ui.warn(f"{mod.name} requires {tool}, not found")
        state["hooks"][mod.name] = ""
        write_state(cfg, state)
        if why := run(cfg, mod, "install"):
            failed[mod.name] = why
            continue
        state["hooks"][mod.name] = digest(mod)
        write_state(cfg, state)
    return failed


def uninstall(cfg: Config, names: list[str]) -> dict[str, str]:
    """Run uninstall() of each recorded module's current hook, newest first; returns failures.

    A failed one stays recorded, so the next run retries it.
    """
    state = read_state(cfg)
    failed = {}
    for name in reversed(names):
        # only a module gone from the repo is skipped; a bad module.toml stops here, the hook stays recorded
        mod = load_module(cfg, name) if (cfg.modules_dir / name).is_dir() else None
        if mod is None or mod.hook is None:
            ui.warn(f"{name}: hook is gone from the repo, nothing to undo")
        elif why := run(cfg, mod, "uninstall"):
            failed[name] = why
            continue
        state["hooks"].pop(name, None)
        write_state(cfg, state)
    return failed
