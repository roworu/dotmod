import socket
import tomllib

import pytest

DUMP = '''\
import os
from pathlib import Path

OUT = Path.home() / ".cache" / "envdump" / "env"


def install() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("".join(f"{k}={v}\\n" for k, v in sorted(os.environ.items()) if k.startswith("DOTMOD_")))


def uninstall() -> None:
    OUT.unlink(missing_ok=True)
    for d in (OUT.parent, OUT.parent.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''


def dump(env, *args, **kw) -> dict[str, str]:
    env.module("envdump", {".d": "x"}, hook=DUMP)
    if env.profile_name == "default":
        env.use("envdump")
    env.apply(*args, **kw)
    lines = (env.home / ".cache/envdump/env").read_text().splitlines()
    return dict(l.split("=", 1) for l in lines)


def test_builtin_facts_reach_hooks_as_env_vars(env):
    d = dump(env)
    assert d["DOTMOD_OS"] == "linux"
    assert d["DOTMOD_HOSTNAME"] == socket.gethostname()
    assert d["DOTMOD_USER"] == "e2e" and d["DOTMOD_PROFILE"] == "t"
    assert d["DOTMOD_ARCH"] and "DOTMOD_DISTRO" in d
    with open("/etc/os-release") as f:
        ident = [l.split("=")[1].strip().strip('"') for l in f if l.startswith("ID=")][0]
    assert d["DOTMOD_DISTRO"] == ident


def test_profile_facts_are_visible(env):
    env.module("envdump", {".d": "x"}, hook=DUMP)
    env.use("envdump", extra='facts = { gpu = "cuda", fast = true }\n')
    env.apply()
    d = dict(l.split("=", 1) for l in (env.home / ".cache/envdump/env").read_text().splitlines())
    assert d["DOTMOD_GPU"] == "cuda" and d["DOTMOD_FAST"].lower() == "true"


def test_precedence_profile_then_machine_then_flag(env):
    env.module("envdump", {".d": "x"}, hook=DUMP)
    env.use("envdump", extra='facts = { gpu = "profile" }\n')

    def gpu(*args):
        env.apply(*args)
        return dict(l.split("=", 1) for l in (env.home / ".cache/envdump/env").read_text().splitlines())["DOTMOD_GPU"]

    assert gpu() == "profile"
    env.ok("facts", "set", "gpu", "machine")
    assert gpu() == "machine"
    assert gpu("--fact", "gpu=flag") == "flag"


def test_facts_set_writes_the_machine_facts_file_outside_the_repo(env):
    env.use("plain")
    env.ok("facts", "set", "gpu", "none")
    f = env.state / "dotmod/facts.toml"
    assert tomllib.loads(f.read_text())["gpu"] == "none"
    assert not (env.repo / "facts.toml").exists()


def test_fact_names_may_contain_dashes(env):
    env.module("envdump", {".d": "x"}, hook=DUMP)
    env.use("envdump")
    env.apply("--fact", "has-gpu=yes")
    assert "DOTMOD_HAS_GPU=yes" in (env.home / ".cache/envdump/env").read_text()


def test_malformed_fact_flag_is_an_error(env):
    env.use("plain")
    env.fail("apply", "--yes", "--fact", "novalue")


@pytest.mark.parametrize("how", ["flag", "profile", "machine"])
def test_user_facts_cannot_shadow_builtin_ones(env, how):
    env.use("plain", extra='facts = { os = "fake" }\n' if how == "profile" else "")
    if how == "machine":
        env.fail("facts", "set", "os", "fake")
        return
    args = ["--fact", "os=fake"] if how == "flag" else []
    r = env.fail("plan", *args)
    assert "os" in r.out


PROBE_MOD = '{{if probed}}\nyes\n{{else}}\nno\n{{end}}\n'


def probe_env(env, cmd: str):
    env.toml(f'[facts.probed]\nrun = "{cmd}"')
    env.module("p", {".p": PROBE_MOD})
    env.use("p")


def test_probe_exit_code_is_the_value(env):
    probe_env(env, "true")
    env.apply()
    assert (env.home / ".p").read_text() == "yes\n"
    env.toml('[facts.probed2]\nrun = "false"')
    env.module("p2", {".p2": PROBE_MOD.replace("probed", "probed2")})
    env.use("p2", name="t2")
    env.apply()
    assert (env.home / ".p2").read_text() == "no\n"


def test_probe_runs_only_when_a_condition_uses_it(env):
    probe_env(env, f"touch {env.root}/ran")
    env.use("plain", name="plainonly")
    env.ok("plan", profile="plainonly")
    assert not (env.root / "ran").exists()
    env.ok("plan", profile="t")
    assert (env.root / "ran").exists()


def test_plan_prints_each_probe_result(env):
    probe_env(env, "true")
    out = env.ok("plan").out
    assert any("probed" in l and "true" in l.lower() for l in out.splitlines())


def test_probe_timeout_and_failure_mean_false(env):
    probe_env(env, "sleep 60")
    import time
    t = time.time()
    env.apply()
    assert time.time() - t < 30 and (env.home / ".p").read_text() == "no\n"


def test_probe_with_a_missing_command_is_false(env):
    probe_env(env, "definitely-not-a-command-xyz")
    env.apply()
    assert (env.home / ".p").read_text() == "no\n"


def test_a_set_value_beats_the_probe_and_skips_it(env):
    probe_env(env, f"touch {env.root}/ran; true")
    env.apply("--fact", "probed=false")
    assert (env.home / ".p").read_text() == "no\n" and not (env.root / "ran").exists()


def test_unknown_fact_in_a_condition_is_an_error_not_false(env):
    env.module("typo", {".t": "{{if gpuu == \"cuda\"}}\nx\n{{end}}\n"})
    env.use("typo")
    r = env.fail("plan")
    assert "gpuu" in r.out and "typo" in r.out
