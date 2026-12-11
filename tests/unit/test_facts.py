import subprocess
import sys

import pytest

from conftest import write
from dotmod import facts
from dotmod.config import DotmodError
from dotmod.facts import Facts, parse_value, set_machine_fact, text


@pytest.mark.parametrize("platform, name", [("linux", "linux"), ("darwin", "macos"), ("win32", "windows"),
                                            ("freebsd14", "freebsd14")])
def test_current_os(monkeypatch, platform, name):
    monkeypatch.setattr(sys, "platform", platform)
    assert facts.current_os() == name


def test_parse_value_and_text():
    assert parse_value("true") is True and parse_value("false") is False and parse_value("x") == "x"
    assert text(True) == "true" and text(False) == "false" and text(3) == "3"


def test_distro_reads_os_release(monkeypatch, tmp_path):
    release = write(tmp_path / "os-release", 'NAME="Fedora"\nID="fedora"\n')
    real = facts.Path
    monkeypatch.setattr(facts, "Path", lambda p: release if p == "/etc/os-release" else real(p))
    assert facts._distro() == "fedora"
    release.write_text("NAME=x\n")
    assert facts._distro() == ""
    release.unlink()
    assert facts._distro() == ""


def test_set_machine_fact_writes_and_merges(cfg):
    set_machine_fact(cfg, "gpu", "amd")
    set_machine_fact(cfg, "wired", "true")
    path = facts.machine_facts_file(cfg)
    assert path.read_text() == '"gpu" = "amd"\n"wired" = true\n'
    with pytest.raises(DotmodError, match="built in"):
        set_machine_fact(cfg, "os", "x")


def test_bad_machine_facts_file(cfg):
    write(facts.machine_facts_file(cfg), "x = [\n")
    with pytest.raises(DotmodError, match="invalid"):
        Facts(cfg, [])


def test_facts_precedence_profile_machine_flag(cfg):
    cfg.profile_facts = {"a": "profile", "b": "profile", "c": "profile"}
    write(facts.machine_facts_file(cfg), 'b = "machine"\nc = "machine"\n')
    f = Facts(cfg, ["c=flag", "d=true"])
    assert (f.get("a"), f.get("b"), f.get("c"), f.get("d")) == ("profile", "machine", "flag", True)
    assert f.get("os") == facts.current_os() and f.get("profile") == "default"


@pytest.mark.parametrize("flag", ["novalue", "=x"])
def test_bad_fact_flag(cfg, flag):
    with pytest.raises(DotmodError, match="bad --fact"):
        Facts(cfg, [flag])


def test_builtin_facts_cannot_be_overridden(cfg):
    with pytest.raises(DotmodError, match="'os' is built in"):
        Facts(cfg, ["os=plan9"])


def test_probes_run_once_lazily_and_stay_out_of_env(cfg, monkeypatch, capsys):
    cfg.probes = {"yes": "true", "no": "false", "slow": "sleep 10"}
    calls = []
    real = subprocess.run

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd == "sleep 10":
            raise subprocess.TimeoutExpired(cmd, 5)
        return real(cmd, **kw)

    monkeypatch.setattr(subprocess, "run", run)
    f = Facts(cfg, ["my-fact=1"])
    assert f.known("yes") and f.known("os") and not f.known("nope")
    assert f.get("yes") is True and f.get("yes") is True and f.get("no") is False and f.get("slow") is False
    assert calls == ["true", "false", "sleep 10"]
    env = f.env()
    assert env["DOTMOD_MY_FACT"] == "1" and "DOTMOD_YES" not in env and env["DOTMOD_PROFILE"] == "default"
    with pytest.raises(DotmodError, match="unknown fact 'nope'"):
        f.get("nope")
    f.print_probes()
    assert "fact     yes = true (probe: true)" in capsys.readouterr().out
