"""State written by older dotmod releases (tests/fixtures/state/<version>/, captured from the release binaries
with `@HOME@` and `@REPO@` standing in for the paths) must keep working: no crash, no foreign-file errors,
and `remove` still takes away everything that version put down.

To add a version: build the fixture repo's `legacy` profile (plain, scripts, hooked, zsh) with that release in a
throwaway home, copy `<state dir>/dotmod/{state.json,managed_hooks,hooks/}` there and replace the paths."""

import json
import shutil
from pathlib import Path

import pytest

STATES = Path(__file__).resolve().parent.parent / "fixtures" / "state"
VERSIONS = sorted(p.name for p in STATES.iterdir()) if STATES.is_dir() else []

LEGACY_PROFILE = '[profiles.legacy]\nmodules = ["plain", "scripts", "hooked", "zsh"]'


def install_legacy_state(env, version: str) -> dict:
    """Put the captured state in the state dir and recreate the links/dirs it describes in the test's home."""
    dest = env.state / "dotmod"
    shutil.copytree(STATES / version, dest)
    for path in dest.rglob("*"):
        if path.is_file():
            path.write_text(path.read_text().replace("@HOME@", str(env.home)).replace("@REPO@", str(env.repo)))
    state = json.loads((dest / "state.json").read_text())
    for d in state["dirs"]:
        Path(d).mkdir(exist_ok=True)
    for dst, rec in state["files"].items():
        assert rec["kind"] == "link", "fixtures only hold links"
        Path(dst).symlink_to(rec["src"])
    env.toml(LEGACY_PROFILE)
    env.profile_name = "legacy"
    return state


@pytest.mark.parametrize("version", VERSIONS)
def test_old_state_is_read_and_planned_without_errors(env, version):
    install_legacy_state(env, version)
    r = env.ok("plan")
    assert "Traceback" not in r.out and not [a for a, _ in r.plan() if a in ("-remove", "!conflict")]
    s = env.dm("status")
    assert "Traceback" not in s.out and s.ok, s.out


@pytest.mark.parametrize("version", VERSIONS)
def test_old_state_survives_an_apply_and_then_removes_clean(env, version):
    state = install_legacy_state(env, version)
    r = env.apply()
    assert "Traceback" not in r.out
    for dst in state["files"]:
        assert Path(dst).is_symlink(), dst
    assert not env.ok("plan").plan()
    env.ok("remove")
    assert env.tree() == {}


@pytest.mark.parametrize("version", VERSIONS)
def test_old_state_is_removed_by_remove_without_an_apply_first(env, version):
    install_legacy_state(env, version)
    env.ok("remove")
    assert env.tree() == {}
    assert not any(p.name == "state.json" for p in env.state_files())


@pytest.mark.parametrize("version", VERSIONS)
def test_old_state_still_notices_drift(env, version):
    state = install_legacy_state(env, version)
    victim = Path(next(iter(state["files"])))
    victim.unlink()
    r = env.fail("status")
    assert "missing" in r.out and victim.name in r.out
