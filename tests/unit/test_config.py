import socket
import sys
from pathlib import Path

import pytest

from conftest import write
from dotmod import config
from dotmod.config import Config, DotmodError, edit_profile_modules, find_root, load


def test_config_paths(cfg):
    assert cfg.modules_dir == cfg.root / "modules"
    assert cfg.state_file == cfg.state_dir / "state.json"
    assert cfg.hooks_file == cfg.state_dir / "managed_hooks"


def test_find_root_walks_up(repo):
    deep = repo / "modules/a/b"
    deep.mkdir(parents=True)
    assert find_root(deep) == repo


def test_find_root_exits_without_a_config(tmp_path):
    with pytest.raises(SystemExit, match="no dotmod.toml"):
        find_root(tmp_path / "home")


def test_state_and_data_dirs_follow_xdg(home, monkeypatch):
    assert config.state_dir() == home / ".local/state/dotmod"
    assert config.data_dir() == home / ".local/share/dotmod"
    monkeypatch.delenv("XDG_STATE_HOME")
    monkeypatch.delenv("XDG_DATA_HOME")
    assert config.state_dir() == home / ".local/state/dotmod"
    assert config.data_dir() == home / ".local/share/dotmod"


def test_state_and_data_dirs_on_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert config.state_dir() == tmp_path / "dotmod"
    assert config.data_dir() == tmp_path / "dotmod"


def test_chain_merges_bases_first_and_rejects_cycles():
    profiles = {"a": {"modules": ["x"]}, "b": {"extends": "a", "modules": ["y", "x"]}}
    assert config._chain(profiles, "b") == [profiles["a"], profiles["b"]]
    assert config._modules(config._chain(profiles, "b")) == ["x", "y"]
    with pytest.raises(SystemExit, match="unknown or circular"):
        config._chain({"a": {"extends": "a"}}, "a")
    with pytest.raises(SystemExit, match="'nope'"):
        config._chain(profiles, "nope")


def test_load_reads_profiles_facts_probes_and_secrets(repo, home):
    (repo / "dotmod.toml").write_text('''\
[secrets]
file = "s.env.age"
recipients = "r.txt"
identity = "~/id.age"
classic = true

[facts.wired]
run = "true"

[facts.other]
note = "no run key"

[profiles.default]
modules = ["a"]
facts = { gpu = "amd", x = 1 }

[profiles.laptop]
extends = "default"
modules = ["b"]
facts = { gpu = "intel" }
''')
    cfg = load(repo, "laptop")
    assert cfg.root == repo.resolve() and cfg.profile == "laptop"
    assert cfg.modules == ["a", "b"]
    assert cfg.profile_facts == {"gpu": "intel", "x": 1}
    assert cfg.probes == {"wired": "true"}
    assert cfg.secrets_file == repo.resolve() / "s.env.age"
    assert cfg.recipients == repo.resolve() / "r.txt"
    assert cfg.identity == home / "id.age"
    assert cfg.classic is True


def test_load_defaults(repo, home):
    cfg = load(repo, None)
    assert cfg.profile == "default" and cfg.secrets_file is None and not cfg.classic
    assert cfg.recipients == repo.resolve() / "recipients.txt"
    assert cfg.identity == home / ".local/share/dotmod/identity.age"


def test_load_picks_the_hostname_profile(repo, monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "box")
    (repo / "dotmod.toml").write_text('[profiles.default]\nmodules = []\n[profiles.box]\nmodules = ["m"]\n')
    assert load(repo).profile == "box"


def test_load_finds_the_repo_from_the_cwd(repo, monkeypatch):
    monkeypatch.chdir(repo / "modules")
    assert load().root == repo.resolve()


def test_load_rejects_bad_toml(repo):
    (repo / "dotmod.toml").write_text("[profiles\n")
    with pytest.raises(DotmodError, match="invalid dotmod.toml"):
        load(repo)


@pytest.mark.parametrize("before, module, enable, after", [
    ('[profiles.default]\nmodules = ["a", "b"]\n', "c", True, 'modules = ["a", "b", "c"]'),
    ('[profiles.default]\nmodules = ["a", "b"]\n', "a", False, 'modules = ["b"]'),
    ('[profiles.default]\nmodules = [\n  "a",\n  "b",\n]\n', "a", True, 'modules = ["b", "a"]'),
    ('[profiles.default]\nfacts = {}\n', "a", True, 'modules = ["a"]'),
])
def test_edit_profile_modules(cfg, before, module, enable, after):
    (cfg.root / "dotmod.toml").write_text(before + "\n[profiles.other]\nmodules = [\"z\"]\n")
    edit_profile_modules(cfg, module, enable)
    text = (cfg.root / "dotmod.toml").read_text()
    assert after in text and 'modules = ["z"]' in text


def test_edit_profile_modules_needs_the_profile_header(cfg):
    cfg.profile = "missing"
    with pytest.raises(DotmodError, match="'missing' not found"):
        edit_profile_modules(cfg, "a", True)
