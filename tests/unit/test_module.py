import re

import pytest

from conftest import write
from dotmod import module
from dotmod.config import DotmodError
from dotmod.module import load_module, resolve


def mod(cfg, name, files=None, toml=None):
    d = cfg.modules_dir / name
    d.mkdir(parents=True, exist_ok=True)
    for rel, body in (files or {}).items():
        write(d / rel, body)
    if toml is not None:
        write(d / "module.toml", toml)
    return d


def test_load_module_layers_files_and_hook(cfg, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "linux")
    d = mod(cfg, "m", {
        ".a": "common", ".b": "common", "README.md": "doc", "sub/README.md": "kept", "_hook.py": "",
        "__pycache__/x.pyc": "", "sub/.mypy_cache/y": "", "skip.log": "", "keep.txt": "",
        "_linux/.b": "linux", "_linux/_hook.py": "", "_macos/.c": "mac", "_other/.o": "never",
    }, toml='''\
[files]
exclude = ["*.log"]
[os.linux.module]
description = "on linux"
''')
    m = load_module(cfg, "m")
    assert m.meta["module"]["description"] == "on linux"
    assert m.files == {".a": d / ".a", ".b": d / "_linux/.b", "sub/README.md": d / "sub/README.md",
                       "keep.txt": d / "keep.txt"}
    assert m.hook == d / "_linux/_hook.py"


def test_common_hook_when_the_os_dir_has_none(cfg, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "macos")
    d = mod(cfg, "m", {"_hook.py": "", "_linux/_hook.py": "", "_macos/.x": ""})
    assert load_module(cfg, "m").hook == d / "_hook.py"


def test_load_module_without_toml_or_hook(cfg):
    mod(cfg, "m", {".x": ""})
    m = load_module(cfg, "m")
    assert not any(m.meta.values()) and m.hook is None and list(m.files) == [".x"]


def test_load_module_errors(cfg):
    with pytest.raises(DotmodError, match="'nope' not found"):
        load_module(cfg, "nope")
    mod(cfg, "m", toml="x = [")
    with pytest.raises(DotmodError, match="module m: invalid module.toml"):
        load_module(cfg, "m")


def test_resolve_keeps_order_and_skips_platforms(cfg, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "linux")
    mod(cfg, "b")
    mod(cfg, "a", toml='[module]\nos = ["linux"]')
    mod(cfg, "mac", toml='[module]\nos = ["macos", "windows"]')
    cfg.modules = ["b", "mac", "a"]
    mods, notes = resolve(cfg)
    assert [m.name for m in mods] == ["b", "a"]
    assert notes == ["mac skipped: only for macos, windows"]


def test_resolve_missing_module(cfg):
    cfg.modules = ["ghost"]
    with pytest.raises(DotmodError, match="'ghost' not found"):
        resolve(cfg)


def test_bash_hook_is_found_and_python_wins(cfg, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "linux")
    d = mod(cfg, "m", {"_hook.sh": "", ".x": ""})
    m = load_module(cfg, "m")
    assert m.hook == d / "_hook.sh" and list(m.files) == [".x"]
    write(d / "_linux/_hook.sh", "")
    assert load_module(cfg, "m").hook == d / "_linux/_hook.sh"  # os dir beats the common python hook
    write(d / "_hook.py", "")
    assert load_module(cfg, "m").hook == d / "_linux/_hook.sh"
    write(d / "_linux/_hook.py", "")
    assert load_module(cfg, "m").hook == d / "_linux/_hook.py"


# ---- module.toml tables ----------------------------------------------------------------------

def test_os_then_profile_tables_override_lists_add_up(cfg, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "linux")
    cfg.profile = "laptop"
    mod(cfg, "m", {"a": "", "b": "", "c": "", "d": ""}, toml='''\
[module]
description = "base"
[files]
exclude = ["a"]
[hook]
every_apply = true
[deps]
tools = ["git"]
[os.linux.files]
exclude = ["b"]
[os.linux.deps]
tools = ["notify-send"]
[os.macos.files]
exclude = ["d"]
[profile.laptop.module]
description = "on the laptop"
[profile.laptop.hook]
every_apply = false
[profile.other.files]
exclude = ["d"]
''')
    m = load_module(cfg, "m")
    assert m.meta == {"module": {"description": "on the laptop"}, "files": {"exclude": ["a", "b"]},
                      "hook": {"every_apply": False}, "deps": {"tools": ["git", "notify-send"]}}
    assert sorted(m.files) == ["c", "d"]


@pytest.mark.parametrize("toml, error", [
    ('platforms = ["macos"]', "unknown key 'platforms'"),
    ('[module]\nplatforms = ["macos"]', "unknown key module.'platforms'"),
    ("[hooks]\nevery_apply = true", "unknown key 'hooks'"),
    ("[os.linux.deps]\nrequires = []", "unknown key os.linux.deps.'requires'"),
    ("[os.window.files]\nexclude = []", "unknown os 'window' in [os.window]"),
    ("[profile.laptop]\nexclude = []", "unknown key profile.laptop.'exclude'"),
    ("module = 1", "'module' must be a table"),
    ("os = 1", "'os' must be a table"),
    ("[os]\nlinux = 1", "[os.linux] must be a table"),
])
def test_unknown_keys_are_refused(cfg, toml, error):
    mod(cfg, "m", toml=toml)
    with pytest.raises(DotmodError, match=f"^module m: module.toml: {re.escape(error)}"):
        load_module(cfg, "m")


def test_resolve_skips_modules_of_other_profiles(cfg, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "linux")
    mod(cfg, "gpu", toml='[module]\nprofiles = ["workstation", "desktop"]')
    mod(cfg, "plain")
    cfg.modules = ["gpu", "plain"]
    assert resolve(cfg) == ([load_module(cfg, "plain")], ["gpu skipped: only for profile workstation, desktop"])
    cfg.profile = "desktop"
    assert [m.name for m in resolve(cfg)[0]] == ["gpu", "plain"]


def test_resolve_puts_needed_modules_first(cfg, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "linux")
    mod(cfg, "app", toml='[deps]\nmodules = ["shell", "fonts"]')
    mod(cfg, "shell", toml='[deps]\nmodules = ["fonts"]')
    mod(cfg, "fonts")
    mod(cfg, "other")
    cfg.modules = ["other", "app", "fonts", "shell"]
    assert [m.name for m in resolve(cfg)[0]] == ["other", "fonts", "shell", "app"]


def test_resolve_refuses_a_need_that_is_not_enabled_or_skipped(cfg, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "linux")
    mod(cfg, "app", toml='[deps]\nmodules = ["shell"]')
    mod(cfg, "shell", toml='[module]\nos = ["macos"]')
    cfg.modules = ["app"]
    with pytest.raises(DotmodError, match="module app needs 'shell', which isn't enabled here"):
        resolve(cfg)
    cfg.modules = ["app", "shell"]  # enabled, but skipped on this os
    with pytest.raises(DotmodError, match="needs 'shell'"):
        resolve(cfg)


def test_resolve_refuses_modules_that_need_each_other(cfg):
    mod(cfg, "a", toml='[deps]\nmodules = ["b"]')
    mod(cfg, "b", toml='[deps]\nmodules = ["a"]')
    cfg.modules = ["a", "b"]
    with pytest.raises(DotmodError, match="modules need each other: a -> b -> a"):
        resolve(cfg)


def test_missing_tools(cfg):
    mod(cfg, "m", toml='[deps]\ntools = ["sh", "surely-missing-tool"]')
    assert module.missing_tools(load_module(cfg, "m")) == ["surely-missing-tool"]
