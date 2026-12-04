"""Hooks that drive other programs the way real dotfiles do (hyprctl, systemctl, curl, git, ...).
The programs are shims on PATH; the downloads come from a local http server."""

import http.server
import threading

import pytest

from conftest import SANDBOX_MODES, hook, shim
from test_hooks import frozen_dotmod, marker


def tool_hook(install_call: str, uninstall_call: str, *, name: str = "tool") -> str:
    """A hook that runs a program on install and another on uninstall and prints what it said."""
    return f'''\
import subprocess
from pathlib import Path

MARK = Path.home() / ".cache" / "{name}" / "marker"


def run(*cmd: str) -> None:
    p = subprocess.run(cmd, capture_output=True, text=True, check=True)
    print(p.stdout.strip())


def install() -> None:
    MARK.parent.mkdir(parents=True, exist_ok=True)
    run({install_call})
    MARK.write_text("on")


def uninstall() -> None:
    run({uninstall_call})
    MARK.unlink(missing_ok=True)
    for d in (MARK.parent, MARK.parent.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''


# ---- window manager / desktop settings tools ---------------------------------------------------

@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_hook_drives_a_settings_cli_both_ways(env, toml):
    shim(env, "hyprctl", '#!/bin/sh\necho "hyprctl $*"\n')
    env.module("wm", hook=tool_hook('"hyprctl", "keyword", "general:gaps_in", "5"', '"hyprctl", "reload"', name="wm"), toml=toml)
    env.use("wm")
    assert "hyprctl keyword general:gaps_in 5" in env.apply().out
    assert marker(env, "wm").exists()
    assert "hyprctl reload" in env.ok("remove").out
    assert not (env.home / ".cache/wm").exists()


@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_session_tool_that_cannot_reach_the_bus_fails_that_hook_only(env, toml):
    shim(env, "systemctl", '#!/bin/sh\necho "Failed to connect to bus: No medium found" >&2\nexit 1\n')
    env.module("a", hook=tool_hook('"systemctl", "--user", "enable", "x.service"', '"true"', name="a"), toml=toml)
    env.module("b", hook=hook("b"))
    env.use("a", "b")
    r = env.fail("apply", "--yes")
    assert "hook install failed: a" in r.out and "systemctl" in r.out
    assert marker(env, "b").exists() and not marker(env, "a").exists()
    # the broken hook is not recorded as installed: a fixed tool is picked up by the next apply
    shim(env, "systemctl", "#!/bin/sh\nexit 0\n")
    env.apply()
    assert marker(env, "a").exists()


def test_a_tool_missing_from_path_names_the_tool_not_dotmod(env):
    env.module("m", hook=tool_hook('"definitely-not-installed-xyz", "--go"', '"true"', name="m"), toml="live = true\n")
    env.use("m")
    r = env.fail("apply", "--yes")
    assert "definitely-not-installed-xyz" in r.out and "hook install failed: m" in r.out


def test_a_tool_exiting_non_zero_fails_the_hook(env):
    shim(env, "updater", "#!/bin/sh\nexit 3\n")
    env.module("m", hook=tool_hook('"updater"', '"true"', name="m"), toml="live = true\n")
    env.use("m")
    assert "hook install failed: m" in env.fail("apply", "--yes").out


# ---- git config from a hook while the module links a git file --------------------------------------

# open: a live hook has the real $HOME, so appending to a linked file writes through the symlink into the repo.
# fix needs a decision: refuse the write, or only warn in plan/lint.
@pytest.mark.xfail(reason="GAP: a live hook writes through a linked file into the repo; nothing guards the repo", strict=False)
def test_git_config_hook_next_to_a_linked_gitconfig_never_edits_the_repo(env):
    src = '''\
from pathlib import Path

CFG = Path.home() / ".gitconfig"


def install() -> None:
    with CFG.open("a") as f:
        f.write("[user]\\n\\tname = hook\\n")


def uninstall() -> None:
    pass
'''
    env.module("git", {".gitconfig": "[core]\n\teditor = vi\n"}, hook=src, toml="live = true\n")
    env.use("git")
    env.apply()
    assert (env.repo / "modules/git/.gitconfig").read_text() == "[core]\n\teditor = vi\n"


# ---- downloads (zsh plugins, fonts, nvim plugin managers) -------------------------------------------

@pytest.fixture
def web():
    """A local http server: web.files maps a path to bytes (missing = 404), web.hits counts requests."""
    state = {"files": {}, "hits": []}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            state["hits"].append(self.path)
            body = state["files"].get(self.path)
            self.send_response(200 if body is not None else 404)
            self.send_header("Content-Length", str(len(body or b"")))
            self.end_headers()
            self.wfile.write(body or b"")

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    class Web:
        files, hits = state["files"], state["hits"]
        url = f"http://127.0.0.1:{srv.server_port}"

    yield Web
    srv.shutdown()


FONT_HOOK = '''\
import urllib.request
from pathlib import Path

URL = "{url}/Font.ttf"
FONT = Path.home() / ".local" / "share" / "fonts" / "Font.ttf"


def install() -> None:
    FONT.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(URL, timeout=5) as resp:
        data = resp.read()
    FONT.write_bytes(data)


def uninstall() -> None:
    FONT.unlink(missing_ok=True)
    for d in FONT.parents[:3]:
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''


@pytest.mark.parametrize("toml", [
    pytest.param("network = true\n", id="sandboxed", marks=pytest.mark.usefixtures("bwrap")),
    pytest.param("network = true\nlive = true\n", id="live"),
])
def test_download_hook_installs_once_and_remove_deletes_the_file(env, web, toml):
    web.files["/Font.ttf"] = b"\0font-bytes"
    env.module("fonts", hook=FONT_HOOK.format(url=web.url), toml=toml)
    env.use("fonts")
    env.apply()
    font = env.home / ".local/share/fonts/Font.ttf"
    assert font.read_bytes() == b"\0font-bytes"
    env.apply()
    assert web.hits == ["/Font.ttf"]  # a second apply does not download again
    env.ok("remove")
    assert env.tree() == {}


def test_failed_download_fails_the_hook_leaves_no_font_and_is_retried(env, web):
    env.module("fonts", hook=FONT_HOOK.format(url=web.url), toml="network = true\nlive = true\n")
    env.use("fonts")
    r = env.fail("apply", "--yes")
    assert "fonts" in r.out and "404" in r.out
    web.files["/Font.ttf"] = b"ok"
    env.apply()
    assert (env.home / ".local/share/fonts/Font.ttf").read_bytes() == b"ok"
    assert web.hits == ["/Font.ttf", "/Font.ttf"]


def test_unreachable_server_with_a_timeout_fails_fast(env):
    hook_src = FONT_HOOK.format(url="http://127.0.0.1:9").replace("timeout=5", "timeout=1")
    env.module("fonts", hook=hook_src, toml="network = true\nlive = true\n")
    env.use("fonts")
    r = env.fail("apply", "--yes", timeout=30)
    assert "hook install failed: fonts" in r.out


def test_download_without_network_true_fails_in_the_sandbox_with_the_reason(env, web, bwrap):
    web.files["/Font.ttf"] = b"x"
    env.module("fonts", hook=FONT_HOOK.format(url=web.url))
    env.use("fonts")
    r = env.fail("apply", "--yes")
    assert "fonts" in r.out and web.hits == []


# ---- interpreters and the python hooks run with -----------------------------------------------------

def test_frozen_hook_runs_under_a_real_python_not_under_dotmod(env):
    src = '''\
import sys
from pathlib import Path

OUT = Path.home() / ".cache" / "py" / "out"


def install() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(f"{sys.version_info >= (3, 11)} {getattr(sys, 'frozen', False)}")


def uninstall() -> None:
    OUT.unlink(missing_ok=True)
    for d in (OUT.parent, OUT.parent.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''
    frozen_dotmod(env)
    env.module("m", hook=src, toml="live = true\n")
    env.use("m")
    env.apply()
    assert (env.home / ".cache/py/out").read_text() == "True False"


def test_a_hook_can_run_another_interpreter_from_path(env):
    shim(env, "node", "#!/bin/sh\necho v22.0.0\n")
    env.module("m", hook=tool_hook('"node", "--version"', '"node", "--version"', name="m"), toml="live = true\n")
    env.use("m")
    assert "v22.0.0" in env.apply().out
