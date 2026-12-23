"""Hook features the docs promise beyond install/uninstall: $DOTMOD_NOTES, _data/ and quiet output."""

import sys

from conftest import counting_hook, hook

HERE = "macos" if sys.platform == "darwin" else "linux"

NOTE_PY = """\
import os

def install():
    with open(os.environ["DOTMOD_NOTES"], "a") as f:
        f.write("run `chsh -s zsh`\\n\\n")

def uninstall():
    open(os.environ["DOTMOD_NOTES"], "a").write("log out to finish\\n")
"""

NOTE_SH = 'install() { echo "from bash" >> "$DOTMOD_NOTES"; }\n'


def calls(env, name="count"):
    log = env.home / ".cache" / name / "calls"
    return log.read_text().count("install") if log.exists() else 0


# ---- $DOTMOD_NOTES ------------------------------------------------------------------------------


def test_notes_are_listed_last_in_apply(env):
    env.module("py", hook=NOTE_PY)
    env.module("sh", {"_hook.sh": NOTE_SH})
    env.use("py", "sh")
    r = env.apply()
    tail = r.out[r.out.index("Notes") :]
    assert "py: run `chsh -s zsh`" in tail and "sh: from bash" in tail
    assert r.out.rstrip().endswith("done") and r.out.index("Notes") > r.out.index(
        "✓ sh install"
    )


def test_notes_appear_in_remove_and_the_hook_command(env):
    env.module("py", hook=NOTE_PY)
    env.use("py")
    env.apply()
    assert "py: run `chsh -s zsh`" in env.ok("hook", "py", "install").out
    assert "py: log out to finish" in env.ok("remove").out


def test_notes_of_a_failing_hook_are_still_shown_before_the_failure(env):
    env.module(
        "m",
        hook='import os\ndef install():\n    open(os.environ["DOTMOD_NOTES"], "a").write("try sudo x\\n")\n'
        "    raise SystemExit('broke')\n",
    )
    env.use("m")
    r = env.apply()
    assert not r.ok and r.out.index("m: try sudo x") < r.out.index("m install: broke")


def test_no_notes_no_notes_section(env):
    env.module("m", hook=hook("m"))
    env.use("m")
    assert "Notes" not in env.apply().out


def test_notes_survive_a_hidden_hook_output_on_a_terminal(env):
    env.module(
        "m",
        hook=NOTE_PY.replace("def install():", "def install():\n    print('noise')", 1),
    )
    env.use("m")
    r = env.dm("apply", answers=[(r"Apply\?", "y")])
    assert r.ok and "m: run `chsh -s zsh`" in r.out and "noise" not in r.out


# ---- _data/ -------------------------------------------------------------------------------------


def test_data_files_are_never_linked(env):
    env.module("m", {"_data/list.txt": "a\n", ".rc": "x"}, hook=hook("m"))
    env.use("m")
    env.apply()
    assert sorted(p for p, k in env.tree().items() if k != "dir") == [
        ".cache/m/marker",
        ".rc",
    ]


def test_a_data_change_reruns_install(env):
    mod = env.module("m", {"_data/list.txt": "a\n"}, hook=counting_hook())
    env.use("m")
    env.apply()
    assert "nothing to do" in env.apply().out
    env.write(mod / "_data/list.txt", "b\n")
    assert env.ok("plan").has("hook", "m install")
    env.apply()
    env.write(mod / "_data/sub/new.bin", b"\x00\xff")
    env.apply()
    (mod / "_data/list.txt").unlink()
    env.apply()
    assert calls(env) == 4


def test_a_change_outside_data_does_not_rerun_install(env):
    mod = env.module("m", {".rc": "1", "notes.md": "x"}, hook=counting_hook())
    env.use("m")
    env.apply()
    env.write(mod / ".rc", "2")
    env.write(mod / "README.md", "docs")
    assert "nothing to do" in env.apply().out and calls(env) == 1


def test_an_os_hook_reads_data_from_the_module_root(env):
    reader = (
        "import os\nfrom pathlib import Path\n\ndef install():\n"
        '    data = Path(os.environ["DOTMOD_MODULE_DIR"]).parent / "_data" / "list.txt"\n'
        '    (Path.home() / "got").write_text(data.read_text())\n'
    )
    sh_reader = 'install() { cp "$DOTMOD_MODULE_DIR/../_data/list.txt" ~/got-sh; }\n'
    env.module("py", {"_data/list.txt": "py-data\n", f"_{HERE}/_hook.py": reader})
    env.module("sh", {"_data/list.txt": "sh-data\n", f"_{HERE}/_hook.sh": sh_reader})
    env.use("py", "sh")
    env.apply()
    assert (env.home / "got").read_text() == "py-data\n" and (
        env.home / "got-sh"
    ).read_text() == "sh-data\n"
    env.write(env.repo / "modules/py/_data/list.txt", "changed\n")
    env.apply()
    assert (env.home / "got").read_text() == "changed\n"


# ---- output -------------------------------------------------------------------------------------


def test_on_a_terminal_hook_output_is_hidden_unless_verbose(env):
    env.module("m", hook=hook("m") + '\nprint("hello from hook")\n')
    env.use("m")
    quiet = env.dm("apply", answers=[(r"Apply\?", "y")])
    assert (
        quiet.ok and "hello from hook" not in quiet.out and "✓ m install" in quiet.out
    )
    loud = env.dm("--verbose", "hook", "m", "install", answers=[(r"Apply\?", "y")])
    assert loud.ok and "│ hello from hook" in loud.out


def test_on_a_terminal_a_failing_hook_shows_its_output(env):
    env.module(
        "m",
        hook='def install():\n    print("step one")\n    raise SystemExit("broke")\n',
    )
    env.use("m")
    r = env.dm("apply", answers=[(r"Apply\?", "y")])
    assert not r.ok and "step one" in r.out and "m install failed" in r.out
