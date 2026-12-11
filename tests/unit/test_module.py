import pytest

from conftest import write
from dotmod import module
from dotmod.config import DotmodError
from dotmod.facts import Facts
from dotmod.module import Module, load_module, resolve


@pytest.fixture
def facts(cfg):
    cfg.profile_facts = {"gpu": "amd", "wired": True}
    return Facts(cfg, [])


def mod(cfg, name, files=None, toml=None):
    d = cfg.modules_dir / name
    d.mkdir(parents=True, exist_ok=True)
    for rel, body in (files or {}).items():
        write(d / rel, body)
    if toml is not None:
        write(d / "module.toml", toml)
    return d


def test_root_expands_tilde_and_percent_vars(home, monkeypatch, tmp_path):
    assert Module("m", tmp_path, {}).root == home
    monkeypatch.setenv("APPDATA", "/x/appdata")
    assert Module("m", tmp_path, {"root": "%APPDATA%/Code/%UNSET_VAR%"}).root.as_posix() == "/x/appdata/Code/%UNSET_VAR%"


def test_load_module_layers_files_and_hooks(cfg, facts, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "linux")
    d = mod(cfg, "m", {
        ".a": "common", ".b": "common", "README.md": "doc", "sub/README.md": "kept", "_hook.py": "",
        "__pycache__/x.pyc": "", "sub/.mypy_cache/y": "", "skip.log": "", "keep.txt": "",
        "_linux/.b": "linux", "_linux/_hook.py": "", "_macos/.c": "mac",
        "_amd/.a": "amd", "_amd/_hook.py": "", "_intel/.a": "intel", "amd/.z": "plain dir",
        "plain/.p": "an unmatched part without _",
    }, toml='''\
exclude = ["*.log"]
[[part]]
dir = "_amd"
when = { gpu = "amd", wired = true }
[[part]]
dir = "_intel"
when = { gpu = "intel" }
[[part]]
dir = "missing"
[[part]]
dir = "plain"
when = { gpu = "intel" }
[os.linux]
description = "on linux"
''')
    m = load_module(cfg, "m", facts)
    assert m.meta["description"] == "on linux"
    assert {rel: part for rel, (_, part) in m.files.items()} == {
        ".a": "_amd", ".b": "_linux", "sub/README.md": "", "keep.txt": "", "amd/.z": ""}
    assert m.files[".a"][0] == d / "_amd/.a"
    assert m.hooks == ["m/_amd"]


def test_load_module_without_toml_or_hook(cfg, facts):
    mod(cfg, "m", {".x": ""})
    m = load_module(cfg, "m", facts)
    assert m.meta == {} and m.hooks == [] and list(m.files) == [".x"]


def test_load_module_bad_toml(cfg, facts):
    mod(cfg, "m", toml="x = \n")
    with pytest.raises(DotmodError, match="module m: invalid module.toml"):
        load_module(cfg, "m", facts)


def test_resolve_orders_dependencies_first_and_skips_platforms(cfg, facts, monkeypatch):
    monkeypatch.setattr(module, "current_os", lambda: "linux")
    mod(cfg, "a", toml='depends = ["b", "c"]\n')
    mod(cfg, "b", toml='depends = ["c"]\n')
    mod(cfg, "c")
    mod(cfg, "mac", toml='platforms = ["macos"]\n')
    cfg.modules = ["a", "mac", "c"]
    mods, notes = resolve(cfg, facts)
    assert [m.name for m in mods] == ["c", "b", "a"]
    assert notes == ["skip     mac: platforms ['macos'] don't include linux"]


def test_resolve_missing_module(cfg, facts):
    cfg.modules = ["nope"]
    with pytest.raises(DotmodError, match="'nope' not found under modules/$"):
        resolve(cfg, facts)
    mod(cfg, "a", toml='depends = ["gone"]\n')
    cfg.modules = ["a"]
    with pytest.raises(DotmodError, match=r"'gone' not found under modules/ \(needed by a\)"):
        resolve(cfg, facts)


def test_resolve_conflicts(cfg, facts):
    mod(cfg, "a", toml='conflicts = ["b", "absent"]\n')
    mod(cfg, "b")
    cfg.modules = ["a"]
    assert [m.name for m in resolve(cfg, facts)[0]] == ["a"]
    cfg.modules = ["a", "b"]
    with pytest.raises(DotmodError, match="modules a and b conflict"):
        resolve(cfg, facts)
