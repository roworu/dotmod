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
exclude = ["*.log"]
[os.linux]
description = "on linux"
''')
    m = load_module(cfg, "m")
    assert m.meta["description"] == "on linux"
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
    assert m.meta == {} and m.hook is None and list(m.files) == [".x"]


def test_load_module_errors(cfg):
    with pytest.raises(DotmodError, match="'nope' not found"):
        load_module(cfg, "nope")
    mod(cfg, "m", toml="x = [")
    with pytest.raises(DotmodError, match="module m: invalid module.toml"):
        load_module(cfg, "m")


def test_resolve_keeps_order_and_skips_platforms(cfg, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "linux")
    mod(cfg, "b")
    mod(cfg, "a", toml='platforms = ["linux"]')
    mod(cfg, "mac", toml='platforms = ["macos", "windows"]')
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
