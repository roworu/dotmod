"""Hooks: plain install()/uninstall() functions in a module's _hook.py or _hook.sh, run as they are.

A hook must be safe to run again: `apply` reruns install() whenever the hook's source changes.
state.json keeps "module -> source hash" per hook that ran, so a disabled module's uninstall()
still runs and an unchanged hook isn't rerun.
"""

import functools
import hashlib
import os
import shutil
import subprocess
import sys
import time

from dotmod import ui
from dotmod.config import Config, DotmodError
from dotmod.link import read_state, write_state
from dotmod.module import Module, load_module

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


def digest(mod: Module) -> str:
    """Hash of the hook's source: install() reruns when it changes."""
    return hashlib.sha256(mod.hook.read_bytes()).hexdigest()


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


def run(cfg: Config, mod: Module, action: str) -> str:
    """Run one hook function with its output indented; returns "" on success, else why it failed."""
    env = {**_environ(), "PYTHONUNBUFFERED": "1", "DOTMOD_MODULE_DIR": str(mod.hook.parent),
           "DOTMOD_PROFILE": cfg.profile}
    t0 = time.monotonic()
    tail = ""
    ui.row("▸", f"{mod.name} {ui.paint(action, 'dim')}", "cyan", indent=0)
    with subprocess.Popen(_command(mod, action), env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            print(ui.paint(OUT, "dim") + line, flush=True)
            tail = line.strip() or tail
    took = f"{time.monotonic() - t0:.1f}s"
    if proc.returncode:
        ui.row("✗", f"{mod.name} {action} failed", "red", took, indent=0)
        return tail or f"{action}() failed"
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
        try:
            mod = load_module(cfg, name)
        except DotmodError:
            mod = None
        if mod is None or mod.hook is None:
            ui.warn(f"{name}: hook is gone from the repo, nothing to undo")
        elif why := run(cfg, mod, "uninstall"):
            failed[name] = why
            continue
        state["hooks"].pop(name, None)
        write_state(cfg, state)
    return failed
