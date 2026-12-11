import json
import os
import sys
from pathlib import Path

import pytest

from conftest import write
from dotmod import link, secrets
from dotmod.config import DotmodError
from dotmod.facts import Facts
from dotmod.link import Action, Item, Plan, apply_files, desired_items, drift, make_plan, read_state
from dotmod.module import load_module


@pytest.fixture
def facts(cfg):
    cfg.profile_facts = {"work": True}
    return Facts(cfg, [])


def module(cfg, facts, name, files, toml=None):
    d = cfg.modules_dir / name
    for rel, body in files.items():
        write(d / rel, body)
    if toml:
        write(d / "module.toml", toml)
    return load_module(cfg, name, facts)


def items_for(cfg, facts, mods, secrets_=None):
    return desired_items(cfg, mods, facts, secrets_ if secrets_ is not None else {"KEY": "v"})


def run(cfg, facts, mods, secrets_=None, hooks=None, env=None, force=False):
    items = items_for(cfg, facts, mods, secrets_)
    plan = make_plan(cfg, items, hooks or {}, env or {}, force)
    apply_files(cfg, plan, items)
    return plan


# ---- small helpers ----------------------------------------------------------------------------

def test_tilde(home):
    assert link.tilde(home / "a") == "~/a" and link.tilde(home) == "~" and link.tilde("/etc/x") == "/etc/x"
    assert link.tilde(f"{home}x/y") == f"{home}x/y"


def test_paint(monkeypatch):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    assert link.paint("x", "red") == "\033[31mx\033[0m"
    monkeypatch.setenv("NO_COLOR", "1")
    assert link.paint("x", "red") == "x"
    monkeypatch.delenv("NO_COLOR")
    monkeypatch.setattr(sys, "platform", "win32")
    assert link.paint("x", "red") == "x"


def test_log_and_step(capsys):
    link.log("hi")
    link.step("undo", "zsh")
    assert capsys.readouterr().out == ">>> hi\nundo     zsh\n"


def test_plan_empty():
    assert Plan([], [], [], []).empty()
    assert not Plan([], [], ["h"], []).empty()


# ---- state ------------------------------------------------------------------------------------

def test_read_state_default_and_damaged(cfg):
    assert read_state(cfg) == {"files": {}, "dirs": []}
    for bad in ("not json", "[]", '{"files": {}}'):
        write(cfg.state_file, bad)
        with pytest.raises(DotmodError, match="damaged state file"):
            read_state(cfg)


def test_hooks_state_roundtrip(cfg):
    assert link._hooks_state(cfg) == {}
    link._write_hooks(cfg, {"a": "1", "b/_x": ""})
    assert cfg.hooks_file.read_text() == "a 1\nb/_x \n"
    assert link._hooks_state(cfg) == {"a": "1", "b/_x": ""}


def test_hook_digest_tracks_source_and_env(cfg):
    assert link._hook_digest(cfg, "m", {}) is None
    write(cfg.modules_dir / "m/_hook.py", "x")
    d = link._hook_digest(cfg, "m", {"A": "1"})
    assert d == link._hook_digest(cfg, "m", {"A": "1"}) != link._hook_digest(cfg, "m", {"A": "2"})


# ---- rendering --------------------------------------------------------------------------------

def test_render(facts, capsys):
    assert link._render(b"plain", {}, facts, "f") is None
    assert link._render(b"\0bin", {}, facts, "f") is None
    assert link._render(b"\0bin", {}, facts, "f", force=True) == b"\0bin"
    assert link._render(b"\xff", {}, facts, "f", force=True) == b"\xff"
    assert link._render(b"{{OTHER}}", {"K": "v"}, facts, "f") is None
    assert link._render(b"{{OTHER}}", {}, facts, "f", force=True) == b"{{OTHER}}"
    assert link._render(b"{{if work}}\nW\n{{end}}\n{{X}}\n", {}, facts, "f") == b"W\n{{X}}\n"
    assert link._render(b"{{ K }} {{M}}", {"K": "v"}, facts, "f") == b"v {{M}}"
    assert "missing secrets in f: M" in capsys.readouterr().out


def test_desired_items_kinds_and_modes(cfg, facts, home, capsys):
    m = module(cfg, facts, "m", {".plain": "x", ".tpl": "a={{KEY}}\n", ".cond": "{{if work}}\nw\n{{end}}\n"},
               toml='root = "~/root"\n')
    (cfg.modules_dir / "m/.tpl").chmod(0o644)
    (cfg.modules_dir / "m/.cond").chmod(0o640)
    items = items_for(cfg, facts, [m])
    plain, tpl, cond = (items[str(home / "root" / n)] for n in (".plain", ".tpl", ".cond"))
    assert plain.kind == "link" and plain.src == (cfg.modules_dir / "m/.plain").resolve()
    assert tpl.kind == "render" and tpl.data == b"a=v\n" and tpl.mode == 0o600
    assert cond.kind == "render" and cond.data == b"w\n" and cond.mode == 0o640
    desired_items(cfg, [m], facts, {})
    assert "no secrets available" in capsys.readouterr().out


def test_desired_items_decrypts_age_files(cfg, facts, home, monkeypatch):
    m = module(cfg, facts, "m", {".netrc.age": "cipher"})
    monkeypatch.setattr(secrets, "identity_text", lambda c: "id")
    monkeypatch.setattr(secrets, "decrypt_bytes", lambda ident, p: b"pw={{KEY}}\n")
    item = items_for(cfg, facts, [m])[str(home / ".netrc")]
    assert (item.kind, item.data, item.mode) == ("decrypted", b"pw=v\n", 0o600)


def test_desired_items_rejects_two_sources_for_one_path(cfg, facts):
    a = module(cfg, facts, "a", {".x": "1"})
    b = module(cfg, facts, "b", {".x": "2"})
    with pytest.raises(DotmodError, match="is provided by both"):
        items_for(cfg, facts, [a, b])


def test_desired_items_rejects_a_file_needed_as_a_dir(cfg, facts):
    a = module(cfg, facts, "a", {".x": "1"})
    b = module(cfg, facts, "b", {".x/y": "2"})
    with pytest.raises(DotmodError, match="needs it as a directory"):
        items_for(cfg, facts, [a, b])


# ---- plan and apply ---------------------------------------------------------------------------

def test_apply_links_renders_and_records(cfg, facts, home):
    m = module(cfg, facts, "m", {".config/app/a": "x", ".tpl": "{{KEY}}"})
    plan = run(cfg, facts, [m])
    assert sorted(a.op for a in plan.actions) == ["+link", "~render"]
    assert os.readlink(home / ".config/app/a") == str(cfg.modules_dir / "m/.config/app/a")
    assert (home / ".tpl").read_text() == "v"
    state = read_state(cfg)
    assert state["dirs"] == [str(home / ".config"), str(home / ".config/app")]
    assert state["files"][str(home / ".tpl")]["kind"] == "render"
    assert make_plan(cfg, items_for(cfg, facts, [m]), {}, {}).empty()


def test_force_redoes_everything_but_counts_it_as_forced(cfg, facts, capsys):
    m = module(cfg, facts, "m", {".a": "x", ".tpl": "{{KEY}}"})
    run(cfg, facts, [m])
    plan = make_plan(cfg, items_for(cfg, facts, [m]), {}, {}, force=True)
    assert [a.forced for a in plan.actions] == [True, True]
    link.print_plan(plan)
    assert "=redo    2 unchanged files (--force)" in capsys.readouterr().out


def test_a_foreign_file_or_a_file_parent_is_a_conflict(cfg, facts, home):
    m = module(cfg, facts, "m", {".a": "x", ".d/b": "y"})
    write(home / ".a", "mine")
    write(home / ".d", "a file where a dir should be")
    plan = make_plan(cfg, items_for(cfg, facts, [m]), {}, {})
    assert sorted(plan.conflicts) == [home / ".a", home / ".d/b"]


def test_an_existing_correct_link_is_adopted(cfg, facts, home):
    m = module(cfg, facts, "m", {".a": "x"})
    (home / ".a").symlink_to(cfg.modules_dir / "m/.a")
    plan = make_plan(cfg, items_for(cfg, facts, [m]), {}, {})
    assert [a.op for a in plan.actions] == ["+link"] and not plan.conflicts


def test_missing_managed_files_are_recreated(cfg, facts, home):
    m = module(cfg, facts, "m", {".a": "x", ".tpl": "{{KEY}}"})
    run(cfg, facts, [m])
    (home / ".a").unlink()
    (home / ".tpl").unlink()
    assert len(run(cfg, facts, [m]).actions) == 2
    assert (home / ".a").is_symlink() and (home / ".tpl").read_text() == "v"


def test_link_changes(cfg, facts, home):
    m = module(cfg, facts, "m", {".a": "x", ".b": "x", ".c": "x"})
    run(cfg, facts, [m])
    # a link moved elsewhere by the user is a conflict
    (home / ".a").unlink()
    (home / ".a").symlink_to("/elsewhere")
    # a render that becomes a plain link is replaced (it's ours)
    state = read_state(cfg)
    (home / ".b").unlink()
    write(home / ".b", "rendered")
    state["files"][str(home / ".b")] = {"kind": "render", "src": "s", "hash": link._sha(b"rendered")}
    # a recorded link whose source moved but still points at the old source is ours
    state["files"][str(home / ".c")]["src"] = str(cfg.modules_dir / "m/.c")
    link._write_state(cfg, state)
    (cfg.modules_dir / "m/.c").rename(cfg.modules_dir / "m/.c2")
    m = load_module(cfg, "m", facts)
    plan = make_plan(cfg, items_for(cfg, facts, [m]), {}, {})
    assert plan.conflicts == [home / ".a"]
    assert {a.dst.name: a.op for a in plan.actions} == {".b": "+link", ".c2": "+link", ".c": "-remove"}


def test_render_changes(cfg, facts, home):
    m = module(cfg, facts, "m", {".t": "{{KEY}}", ".e": "{{KEY}}", ".l": "{{KEY}}", ".f": "{{KEY}}"})
    run(cfg, facts, [m])
    (home / ".e").write_text("edited by hand")
    state = read_state(cfg)
    state["files"][str(home / ".l")]["kind"] = "link"  # was a link before, now a render
    (home / ".l").write_text("old")
    (home / ".f").unlink()
    (home / ".f").symlink_to("/foreign")
    link._write_state(cfg, state)
    write(cfg.modules_dir / "m/.t", "new {{KEY}}")
    plan = make_plan(cfg, items_for(cfg, facts, [m]), {}, {})
    notes = {a.dst.name: a.note for a in plan.actions}
    assert notes == {".t": "", ".e": "(edited, will be overwritten)", ".l": "(edited, will be overwritten)"}
    assert plan.conflicts == [home / ".f"]
    # a render target replaced by our own recorded link is ours to replace
    state["files"][str(home / ".f")] = {"kind": "link", "src": "/foreign", "hash": link._sha(b"")}
    link._write_state(cfg, state)
    plan = make_plan(cfg, items_for(cfg, facts, [m]), {}, {})
    assert ".f" in {a.dst.name for a in plan.actions} and not plan.conflicts
    apply_files(cfg, plan, items_for(cfg, facts, [m]))
    assert (home / ".e").read_text() == "v" and (home / ".t").read_text() == "new v"


def test_part_note_shows_in_the_plan(cfg, facts, capsys):
    m = module(cfg, facts, "m", {"_w/.a": "x"}, toml='[[part]]\ndir = "_w"\nwhen = { work = true }\n')
    plan = make_plan(cfg, items_for(cfg, facts, [m]), {}, {})
    assert plan.actions[0].note == "(from _w)"


def test_removed_items_are_unlinked_and_empty_dirs_pruned(cfg, facts, home):
    m = module(cfg, facts, "m", {".x/y/a": "1", ".x/keep": "2"})
    run(cfg, facts, [m])
    write(home / ".x/y/user-file", "mine")
    (cfg.modules_dir / "m/.x/y/a").unlink()
    (cfg.modules_dir / "m/.x/keep").unlink()
    plan = run(cfg, facts, [load_module(cfg, "m", facts)])
    assert {a.op for a in plan.actions} == {"-remove"}
    assert not (home / ".x/y/a").exists() and (home / ".x/y/user-file").exists()
    assert read_state(cfg) == {"files": {}, "dirs": [str(home / ".x"), str(home / ".x/y")]}


def test_unlink_modules_keeps_edited_files(cfg, facts, home):
    m = module(cfg, facts, "m", {".a/b": "x", ".t": "{{KEY}}"})
    run(cfg, facts, [m])
    (home / ".t").write_text("edited")
    link.unlink_modules(cfg)
    assert not (home / ".a").exists() and (home / ".t").read_text() == "edited"
    assert not cfg.state_file.exists()
    link.unlink_modules(cfg)  # no state at all


def test_symlink_failure_on_windows_explains_developer_mode(cfg, facts, monkeypatch):
    m = module(cfg, facts, "m", {".a": "x"})
    items = items_for(cfg, facts, [m])
    plan = make_plan(cfg, items, {}, {})

    def boom(self, target):
        raise OSError("no")

    monkeypatch.setattr(Path, "symlink_to", boom)
    with pytest.raises(OSError, match="^no$"):
        apply_files(cfg, plan, items)
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(OSError, match="Developer Mode"):
        apply_files(cfg, plan, items)


def test_apply_skips_actions_without_an_item(cfg):
    apply_files(cfg, Plan([Action("-remove", Path("/x"))], [], [], []), {})
    assert read_state(cfg) == {"files": {}, "dirs": []}


# ---- hooks in the plan ------------------------------------------------------------------------

def test_hook_plan(cfg, capsys):
    for name in ("new", "same", "changed", "always"):
        write(cfg.modules_dir / name / "_hook.py", name)
    link._write_hooks(cfg, {"same": link._hook_digest(cfg, "same", {}), "changed": "old",
                            "always": link._hook_digest(cfg, "always", {}), "gone": "x"})
    opts = {"new": {}, "same": {}, "changed": {}, "always": {"always_run": True}, "nofile": {}}
    plan = make_plan(cfg, {}, opts, {})
    assert plan.hooks_install == ["new", "changed", "always"]
    assert plan.hooks_uninstall == ["changed", "always", "gone"]
    assert make_plan(cfg, {}, opts, {}, force=True).hooks_install == ["new", "same", "changed", "always"]
    link.print_plan(plan)
    out = capsys.readouterr().out
    assert "hooks (4)" in out and "hook     changed rerun" in out and "hook     gone uninstall" in out
    assert "hook     new install" in out


def test_print_plan_files_and_conflicts(home, capsys):
    item = Item(home / ".a", "link", Path("/s"))
    link.print_plan(Plan([Action("+link", home / ".a", "(from _p)", item)], [home / ".b"], [], []))
    assert capsys.readouterr().out == ("files (1)\n  +link    ~/.a (from _p)\nconflicts (1)\n"
                                       "  !conflict ~/.b already exists and is not managed by dotmod\n")


# ---- drift ------------------------------------------------------------------------------------

def test_drift(cfg, facts, home, tmp_path):
    m = module(cfg, facts, "m", {".gone": "", ".replaced": "", ".moved": "", ".broken": "", ".edited": "{{KEY}}",
                                 ".ok": "", ".fine": "{{KEY}}"})
    run(cfg, facts, [m])
    (home / ".gone").unlink()
    (home / ".replaced").unlink()
    (home / ".replaced").write_text("file")
    (home / ".moved").unlink()
    (home / ".moved").symlink_to("/elsewhere")
    (cfg.modules_dir / "m/.broken").unlink()
    (home / ".edited").write_text("changed")
    assert sorted(drift(cfg)) == sorted([
        f"missing  {home}/.gone", f"replaced {home}/.replaced (now a regular file)",
        f"changed  {home}/.moved (points elsewhere)", f"broken   {home}/.broken (target is gone)",
        f"edited   {home}/.edited"])


# ---- pull -------------------------------------------------------------------------------------

@pytest.fixture
def decrypted(cfg, facts, home, monkeypatch):
    """A managed decrypted copy of modules/m/.netrc.age, with age faked."""
    src = write(cfg.modules_dir / "m/.netrc.age", "cipher")
    plain = {"value": b"login {{USER}}\npass {{PASS}}\n"}
    monkeypatch.setattr(secrets, "identity_text", lambda c: "id")
    monkeypatch.setattr(secrets, "decrypt_bytes", lambda ident, p: plain["value"])
    monkeypatch.setattr(secrets, "decrypt", lambda c: {"USER": "me", "PASS": "longsecretvalue"})
    monkeypatch.setattr(secrets, "encrypt_bytes", lambda c, data: b"enc:" + data)
    run(cfg, facts, [load_module(cfg, "m", facts)], {"USER": "me", "PASS": "longsecretvalue"})
    return src, home / ".netrc", plain


def test_pull_reencrypts_with_long_secrets_put_back(cfg, decrypted, capsys):
    src, dst, _ = decrypted
    assert dst.read_text() == "login me\npass longsecretvalue\n"
    dst.write_text("login me\npass longsecretvalue\nextra\n")
    link.pull(cfg, dst)
    # "me" is too short to put back safely, the long value becomes its placeholder again
    assert src.read_bytes() == b"enc:login me\npass {{PASS}}\nextra\n"
    assert read_state(cfg)["files"][str(dst)]["hash"] == link._sha(dst.read_bytes())
    assert "pulled" in capsys.readouterr().out


def test_pull_keeps_binary_as_is(cfg, decrypted):
    src, dst, _ = decrypted
    dst.write_bytes(b"\0longsecretvalue")
    link.pull(cfg, dst)
    assert src.read_bytes() == b"enc:\0longsecretvalue"


def test_pull_refuses_condition_blocks_and_unmanaged_files(cfg, decrypted, home):
    src, dst, plain = decrypted
    plain["value"] = b"{{if work}}\nx\n{{end}}\n"
    with pytest.raises(SystemExit, match="has {{if}} blocks"):
        link.pull(cfg, dst)
    with pytest.raises(SystemExit, match="is not a decrypted file managed by dotmod"):
        link.pull(cfg, write(home / ".other", "x"))
