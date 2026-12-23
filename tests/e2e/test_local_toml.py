"""dotmod.local.toml: one machine's own module list, replacing the profile's unless --profile is given."""

import socket

from conftest import hook


def setup(env, local: str | None = None) -> None:
    """Modules a, b, c (c with a hook); the default profile enables a and b."""
    (env.repo / "dotmod.toml").write_text('[profiles.default]\nmodules = ["a", "b"]\n')
    for name in "abc":
        env.module(name, {f".{name}": name}, hook=hook(name) if name == "c" else None)
    if local is not None:
        (env.repo / "dotmod.local.toml").write_text(local)


def linked(env) -> list[str]:
    return sorted(
        p for p in env.tree() if p.startswith(".") and not p.startswith(".cache")
    )


def test_local_list_replaces_the_profile_list(env):
    setup(env, 'modules = ["b", "c"]\n')
    r = env.apply(profile=None)
    assert linked(env) == [".b", ".c"] and (env.home / ".cache/c/marker").exists()
    assert "modules from dotmod.local.toml" in r.out


def test_local_list_also_replaces_a_hostname_profile(env):
    setup(env, 'modules = ["c"]\n')
    env.toml(f'[profiles.{socket.gethostname()}]\nmodules = ["a"]')
    env.apply(profile=None)
    assert linked(env) == [".c"]


def test_an_explicit_profile_ignores_the_local_list(env):
    setup(env, 'modules = ["c"]\n')
    r = env.apply(profile="default")
    assert linked(env) == [".a", ".b"] and "dotmod.local.toml" not in r.out


def test_removing_the_local_file_brings_back_the_profile(env):
    setup(env, 'modules = ["c"]\n')
    env.apply(profile=None)
    (env.repo / "dotmod.local.toml").unlink()
    env.apply(profile=None)
    assert linked(env) == [".a", ".b"] and not (env.home / ".cache/c").exists()


def test_an_empty_local_list_enables_nothing(env):
    setup(env, "modules = []\n")
    env.apply(profile=None)
    assert linked(env) == []


def test_an_unknown_module_in_the_local_list_names_the_file(env):
    setup(env, 'modules = ["a", "nope"]\n')
    r = env.fail("apply", "--yes", profile=None)
    assert "dotmod.local.toml" in r.out and "nope" in r.out and env.tree() == {}


def test_a_bad_local_file_is_a_clean_error(env):
    for text in ("modules = [", 'modules = "a"\n', 'modules = ["a"]\nextends = "x"\n'):
        setup(env, text)
        r = env.fail("plan", profile=None)
        assert "invalid dotmod.local.toml" in r.out and "Traceback" not in r.out


def test_status_and_remove_follow_the_local_list(env):
    setup(env, 'modules = ["c"]\n')
    env.apply(profile=None)
    assert env.ok("status", profile=None).ok
    env.ok("remove", profile=None)
    assert env.tree() == {}
