import socket

import pytest


def linked(env, module, rel):
    return env.is_link_to_repo(rel, module)


def test_default_profile_when_hostname_has_none(env):
    env.apply(profile=None)
    assert linked(env, "plain", ".config/plain/config") and linked(env, "git", ".gitconfig")
    assert not (env.home / ".ssh").exists()


def test_hostname_profile_is_picked(env):
    env.toml(f'[profiles.{socket.gethostname()}]\nmodules = ["plain"]')
    env.apply(profile=None)
    assert linked(env, "plain", ".config/plain/config")
    assert not (env.home / ".gitconfig").exists()


def test_explicit_profile_beats_hostname(env):
    env.toml(f'[profiles.{socket.gethostname()}]\nmodules = ["plain"]')
    env.apply(profile="windows")
    assert (env.home / ".gitconfig").exists() and not (env.home / ".zshrc").exists()


def test_extends_merges_base_first_without_duplicates(env):
    env.toml('[profiles.dup]\nextends = "default"\nmodules = ["plain", "ssh"]')
    r = env.ok("plan", profile="dup")
    assert sum(1 for a, p in r.plan() if a == "+link" and "plain/config" in p) == 1
    env.apply(profile="laptop")
    assert linked(env, "plain", ".config/plain/config") and (env.home / ".ssh/config").exists()


def test_unknown_profile_fails(env):
    r = env.fail("plan", profile="nope")
    assert "nope" in r.out


def test_circular_extends_fails(env):
    env.toml('[profiles.a]\nextends = "b"\n[profiles.b]\nextends = "a"')
    env.fail("plan", profile="a")


def test_repo_found_from_a_subdirectory(env):
    env.use("plain")
    env.ok("plan", cwd=env.repo / "modules" / "plain")


def test_repo_flag_works_from_anywhere(env, tmp_path):
    env.use("plain")
    env.apply(repo=env.repo, cwd=tmp_path)
    assert linked(env, "plain", ".config/plain/config")


def test_no_repo_is_an_error_naming_the_config_file(env, tmp_path):
    r = env.fail("plan", profile=None, cwd=tmp_path)
    assert "dotmod.toml" in r.out


def test_repo_is_untouched_by_apply_and_state_lives_elsewhere(env):
    env.use("plain", "templated", "zsh")
    before = env.tree(env.repo)
    env.apply()
    assert env.tree(env.repo) == before
    assert env.state_files(), "state goes to $XDG_STATE_HOME/dotmod"
    assert all((env.state / "dotmod") in f.parents for f in env.state_files())


def test_enable_adds_the_module_to_the_profile(env):
    env.use("plain")
    env.module("extra", {".extra": "x\n"})
    env.ok("enable", "extra")
    env.apply()
    assert linked(env, "extra", ".extra")


def test_enable_is_idempotent(env):
    env.use("plain")
    env.ok("enable", "git")
    env.ok("enable", "git")
    assert env.ok("plan").plan().count(("+link", str(env.home / ".gitconfig"))) <= 1


def test_enable_unknown_module_fails(env):
    env.use("plain")
    r = env.fail("enable", "nope")
    assert "nope" in r.out


def test_disable_removes_the_module_from_the_profile(env):
    env.use("plain", "git")
    env.ok("disable", "git")
    env.apply()
    assert not (env.home / ".gitconfig").exists() and linked(env, "plain", ".config/plain/config")


def test_disable_a_module_not_enabled_is_harmless(env):
    env.use("plain")
    env.ok("disable", "git")


def test_enable_in_one_profile_does_not_touch_another(env):
    env.use("plain")
    env.ok("enable", "git")
    env.apply(profile="windows")
    assert not (env.home / ".config/git").exists() or not linked(env, "git", ".config/git/work")
