"""Unit tests: import `dotmod` straight from src/ (no install needed) and give every test a throwaway
$HOME, state dir and repo, so nothing ever touches the real ones."""

import importlib.util
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"

if "dotmod" not in sys.modules:  # hatch maps src/ to the dotmod package only at build time
    spec = importlib.util.spec_from_file_location("dotmod", SRC / "__init__.py",
                                                  submodule_search_locations=[str(SRC)])
    sys.modules["dotmod"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sys.modules["dotmod"])

from dotmod import hooks, secrets  # noqa: E402
from dotmod.config import Config  # noqa: E402

DOTMOD_TOML = """\
[profiles.default]
modules = []
"""


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fresh $HOME with XDG dirs inside it, and module-level caches reset."""
    h = tmp_path / "home"
    h.mkdir()
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(h))
    for var, sub in (("XDG_STATE_HOME", ".local/state"), ("XDG_DATA_HOME", ".local/share"),
                     ("XDG_CONFIG_HOME", ".config"), ("XDG_CACHE_HOME", ".cache")):
        monkeypatch.setenv(var, str(h / sub))
    for var in ("DOTMOD_AGE", "NO_COLOR", "LD_LIBRARY_PATH_ORIG"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(secrets, "_identity", None)
    secrets.age_bin.cache_clear()
    hooks._probe.cache_clear()
    hooks._python.cache_clear()
    hooks.UNTRACED.clear()
    yield h
    secrets.age_bin.cache_clear()
    hooks._probe.cache_clear()
    hooks._python.cache_clear()
    hooks.UNTRACED.clear()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """An empty dotfiles repo with a default profile."""
    r = tmp_path / "repo"
    (r / "modules").mkdir(parents=True)
    (r / "dotmod.toml").write_text(DOTMOD_TOML)
    return r


@pytest.fixture
def cfg(repo: Path, home: Path) -> Config:
    """A Config for the empty repo, state and identity under the fake home."""
    return Config(root=repo, modules=[], state_dir=home / ".local/state/dotmod",
                  recipients=repo / "recipients.txt", identity=home / ".local/share/dotmod/identity.age")


def write(path: Path, text: str = "", mode: int | None = None) -> Path:
    """Write text to path, making parents; optionally chmod."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if mode is not None:
        path.chmod(mode)
    return path
