"""Profiles the way several machines use them: odd hostnames, deep extends, switching, bad files."""

import shutil
import subprocess

import pytest



def no_crash(r) -> None:
    assert "Traceback" not in r.out, r.out


def linked(env, module, rel):
    return env.is_link_to_repo(rel, module)


# ---- hostnames -------------------------------------------------------------------------------------

@pytest.fixture
def as_host(env):
    """Run dotmod on a machine with the given hostname (own uts namespace); skipped where that isn't allowed."""
    ok = subprocess.run(["unshare", "-u", "-r", "true"], capture_output=True).returncode == 0 if shutil.which("unshare") else False
    if not ok:
        pytest.skip("cannot unshare the uts namespace here")
    real = env.exe

    def set_host(name: str) -> None:
        wrapper = env.bin / "dotmod-host"
        wrapper.write_text(f"#!/bin/sh\nexec unshare -u -r python3 -c 'import os, socket, sys; socket.sethostname(sys.argv[1]); "
                           f"os.execv(sys.argv[2], sys.argv[2:])' \"{name}\" \"{real}\" \"$@\"\n")
        wrapper.chmod(0o755)
        env.exe = str(wrapper)

    return set_host


@pytest.mark.parametrize("host", ["MacBook-Pro.local", "WORKSTATION", "a.b.c", "box_1"])
def test_profile_named_after_an_unusual_hostname_is_picked(env, as_host, host):
    as_host(host)
    env.toml(f'[profiles."{host}"]\nmodules = ["plain"]')
    env.apply(profile=None)
    assert linked(env, "plain", ".config/plain/config") and not (env.home / ".gitconfig").exists()


def test_hostname_match_is_exact_so_another_case_falls_back_to_default(env, as_host):
    as_host("Workstation")
    env.toml('[profiles."WORKSTATION"]\nmodules = ["plain"]')
    env.apply(profile=None)
    assert (env.home / ".gitconfig").exists()  # the default profile, which has git


# ---- extends and switching ---------------------------------------------------------------------------

def test_a_four_level_extends_chain_merges_base_first(env):
    env.module("m1", {".m1": ""})
    env.module("m2", {".m2": ""})
    env.module("m3", {".m3": ""})
    env.module("m4", {".m4": ""})
    env.toml('[profiles.l1]\nmodules = ["m1"]\n[profiles.l2]\nextends = "l1"\nmodules = ["m2"]\n'
             '[profiles.l3]\nextends = "l2"\nmodules = ["m3", "m1"]\n[profiles.l4]\nextends = "l3"\nmodules = ["m4"]')
    env.apply(profile="l4")
    assert {k for k in env.tree() if k.startswith(".m")} == {".m1", ".m2", ".m3", ".m4"}


def test_disabling_an_inherited_module_either_works_or_says_why_not(env):
    env.toml('[profiles.child]\nextends = "default"\nmodules = ["ghostty"]')
    r = env.ok("disable", "plain", profile="child")
    env.apply(profile="child")
    still = linked(env, "plain", ".config/plain/config")
    assert not still or "extends" in r.out.lower() or "inherit" in r.out.lower()


def test_switching_profiles_undoes_only_what_the_new_one_lacks(env):
    env.apply(profile="laptop")
    assert (env.home / ".ssh/config").exists()
    r = env.ok("plan", profile="default")
    removed = [p for a, p in r.plan() if a == "-remove"]
    assert removed and all("plain" not in p and "gitconfig" not in p for p in removed)
    assert not [a for a, p in r.plan() if a == "+link"]
    env.apply(profile="default")
    assert not (env.home / ".ssh/config").exists() and linked(env, "plain", ".config/plain/config")


def test_switching_back_and_forth_converges(env):
    for prof in ("laptop", "default", "windows", "laptop", "default"):
        env.apply(profile=prof)
        assert not env.ok("plan", profile=prof).plan(), prof
    env.ok("remove", profile="default")
    assert env.tree() == {}


# ---- bad input ---------------------------------------------------------------------------------------

def test_invalid_dotmod_toml_is_a_clean_error_naming_it(env):
    env.write(env.repo / "dotmod.toml", "[profiles.default\nmodules = [")
    r = env.fail("plan", profile=None)
    no_crash(r)
    assert "dotmod.toml" in r.out


def test_a_profile_whose_modules_is_not_a_list_is_a_clean_error(env):
    env.toml('[profiles.bad]\nmodules = "plain"')
    r = env.fail("plan", profile="bad")
    no_crash(r)


def test_a_profile_with_only_extends_is_fine(env):
    env.toml('[profiles.copy]\nextends = "default"')
    env.apply(profile="copy")
    assert linked(env, "plain", ".config/plain/config")
