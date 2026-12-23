import json
import os
import sys
from pathlib import Path

import pytest

from conftest import write
from dotmod import link, secrets
from dotmod.config import DotmodError
from dotmod.link import Action, Item, Plan, apply_files, desired_items, drift, make_plan, read_state, write_state
from dotmod.module import load_module


def module(cfg, name, files):
    d = cfg.modules_dir / name
    for rel, body in files.items():
        write(d / rel, body)
    return load_module(cfg, name)


def items_for(cfg, mods, secrets_=None):
    return desired_items(cfg, mods, secrets_ if secrets_ is not None else {"KEY": "v"})


def run(cfg, mods, secrets_=None, force=False, adopt=False):
    items = items_for(cfg, mods, secrets_)
    plan = make_plan(cfg, items, {}, force, adopt)
    apply_files(cfg, plan, items)
    return plan


def ops(plan):
    return {a.dst.name: a.op for a in plan.actions}


def test_plan_empty():
    assert Plan().empty()
    assert not Plan(hooks_install=["h"]).empty()


# ---- state ------------------------------------------------------------------------------------

def test_read_state_default_and_damaged(cfg):
    assert read_state(cfg) == {"files": {}, "hooks": {}}
    for bad in ("not json", "[]", '{"x": {}}'):
        write(cfg.state_file, bad)
        with pytest.raises(DotmodError, match="damaged state file"):
            read_state(cfg)


def test_write_state_removes_an_empty_state_and_old_hook_tracking(cfg):
    write(cfg.state_dir / "managed_hooks", "a 1\nb/_linux 2\n\n")
    write(cfg.state_dir / "hooks/a/meta.json", "{}")
    write(cfg.state_file, json.dumps({"files": {}, "dirs": ["/x"]}))
    state = read_state(cfg)
    assert state == {"files": {}, "hooks": {"a": "", "b": ""}}  # old keys, rerun once
    write_state(cfg, state)
    assert json.loads(cfg.state_file.read_text()) == {"files": {}, "hooks": {"a": "", "b": ""}}
    assert not (cfg.state_dir / "managed_hooks").exists() and not (cfg.state_dir / "hooks").exists()
    write_state(cfg, {"files": {}, "hooks": {}})
    assert not cfg.state_file.exists()


# ---- rendering --------------------------------------------------------------------------------

def test_render(capsys):
    assert link._render(b"plain", {}, "f") is None
    assert link._render(b"\0bin", {}, "f") is None
    assert link._render(b"\0bin", {}, "f", force=True) == b"\0bin"
    assert link._render(b"\xff", {}, "f", force=True) == b"\xff"
    assert link._render(b"{{OTHER}}", {"K": "v"}, "f") is None
    assert link._render(b"{{OTHER}}", {}, "f", force=True) == b"{{OTHER}}"
    assert link._render(b"{{ K }} {{M}}", {"K": "v"}, "f") == b"v {{M}}"
    assert "missing secrets in f: M" in capsys.readouterr().out


def test_desired_items_kinds_and_modes(cfg, home):
    m = module(cfg, "m", {".plain": "x", ".tpl": "a={{KEY}}\n"})
    (cfg.modules_dir / "m/.tpl").chmod(0o644)
    items = items_for(cfg, [m])
    plain, tpl = items[str(home / ".plain")], items[str(home / ".tpl")]
    assert plain.kind == "link" and plain.src == (cfg.modules_dir / "m/.plain").resolve()
    assert plain.module == "m"
    assert tpl.kind == "render" and tpl.data == b"a=v\n" and tpl.mode == 0o600


def test_desired_items_decrypts_age_files(cfg, home, monkeypatch):
    m = module(cfg, "m", {".netrc.age": "cipher"})
    monkeypatch.setattr(secrets, "identity_text", lambda c: "id")
    monkeypatch.setattr(secrets, "decrypt_bytes", lambda ident, p: b"pw={{KEY}}\n")
    item = items_for(cfg, [m])[str(home / ".netrc")]
    assert (item.kind, item.data, item.mode) == ("decrypted", b"pw=v\n", 0o600)


def test_desired_items_rejects_two_sources_for_one_path(cfg):
    a = module(cfg, "a", {".x": "1"})
    b = module(cfg, "b", {".x": "2"})
    with pytest.raises(DotmodError, match="is provided by both"):
        items_for(cfg, [a, b])


def test_desired_items_rejects_a_file_needed_as_a_dir(cfg):
    a = module(cfg, "a", {".x": "1"})
    b = module(cfg, "b", {".x/y": "2"})
    with pytest.raises(DotmodError, match="needs it as a directory"):
        items_for(cfg, [a, b])


# ---- plan and apply ---------------------------------------------------------------------------

def test_apply_links_renders_and_records(cfg, home):
    m = module(cfg, "m", {".config/app/a": "x", ".tpl": "{{KEY}}"})
    plan = run(cfg, [m])
    assert ops(plan) == {"a": "link", ".tpl": "render"}
    assert os.readlink(home / ".config/app/a") == str(cfg.modules_dir / "m/.config/app/a")
    assert (home / ".tpl").read_text() == "v"
    assert read_state(cfg)["files"][str(home / ".tpl")]["kind"] == "render"
    assert make_plan(cfg, items_for(cfg, [m]), {}).empty()


def test_force_redoes_everything_but_counts_it_as_forced(cfg, capsys):
    m = module(cfg, "m", {".a": "x", ".tpl": "{{KEY}}"})
    run(cfg, [m])
    plan = make_plan(cfg, items_for(cfg, [m]), {}, force=True)
    assert [a.forced for a in plan.actions] == [True, True]
    link.print_plan(plan)
    assert "2 unchanged files redone (--force)" in capsys.readouterr().out


def test_a_foreign_file_or_a_file_parent_is_a_conflict(cfg, home):
    m = module(cfg, "m", {".a": "x", ".d/b": "y", ".l": "z"})
    write(home / ".a", "mine")
    write(home / ".d", "a file where a dir should be")
    (home / ".l").symlink_to("/elsewhere")
    plan = make_plan(cfg, items_for(cfg, [m]), {})
    assert sorted(i.dst for i in plan.conflicts) == [home / ".a", home / ".d/b", home / ".l"]


def test_any_link_into_the_repo_is_ours_without_state(cfg, home):
    m = module(cfg, "m", {".a": "x", ".b": "y"})
    (home / ".a").symlink_to(cfg.modules_dir / "m/.a")  # already right
    (home / ".b").symlink_to(cfg.modules_dir / "old/.b")  # into the repo, but stale
    plan = make_plan(cfg, items_for(cfg, [m]), {})
    assert ops(plan) == {".b": "link"} and not plan.conflicts


def test_adopt_moves_a_foreign_file_into_the_module(cfg, home):
    m = module(cfg, "m", {".a": "repo"})
    write(home / ".a", "mine")
    plan = run(cfg, [m], adopt=True)
    assert ops(plan) == {".a": "adopt"}
    assert (cfg.modules_dir / "m/.a").read_text() == "mine"
    assert os.readlink(home / ".a") == str(cfg.modules_dir / "m/.a")


def test_adopt_follows_a_foreign_link_and_keeps_a_backup_of_a_copy(cfg, home, tmp_path):
    m = module(cfg, "m", {".a": "repo", ".t": "{{KEY}}"})
    (home / ".a").symlink_to(write(tmp_path / "stow/.a", "stowed"))
    write(home / ".t", "old secret file")
    write(home / ".t.bak", "an older backup")
    plan = run(cfg, [m], adopt=True)
    assert ops(plan) == {".a": "adopt", ".t": "backup"}
    assert (cfg.modules_dir / "m/.a").read_text() == "stowed"
    assert (home / ".t").read_text() == "v" and (home / ".t.bak1").read_text() == "old secret file"
    assert (home / ".t.bak").read_text() == "an older backup"


def test_adopt_leaves_a_directory_as_a_conflict(cfg, home):
    m = module(cfg, "m", {".a": "x"})
    (home / ".a").mkdir()
    assert [i.dst for i in make_plan(cfg, items_for(cfg, [m]), {}, adopt=True).conflicts] == [home / ".a"]


def test_missing_managed_files_are_recreated(cfg, home):
    m = module(cfg, "m", {".a": "x", ".tpl": "{{KEY}}"})
    run(cfg, [m])
    (home / ".a").unlink()
    (home / ".tpl").unlink()
    assert len(run(cfg, [m]).actions) == 2
    assert (home / ".a").is_symlink() and (home / ".tpl").read_text() == "v"


def test_render_changes(cfg, home):
    m = module(cfg, "m", {".t": "{{KEY}}", ".e": "{{KEY}}", ".l": "{{KEY}}", ".f": "{{KEY}}"})
    run(cfg, [m])
    (home / ".e").write_text("edited by hand")
    state = read_state(cfg)
    state["files"][str(home / ".l")]["kind"] = "link"  # a link before, the user put a file there
    (home / ".l").write_text("user file")
    (home / ".f").unlink()
    (home / ".f").symlink_to("/foreign")
    write_state(cfg, state)
    write(cfg.modules_dir / "m/.t", "new {{KEY}}")
    plan = make_plan(cfg, items_for(cfg, [m]), {})
    assert {a.dst.name: a.note for a in plan.actions} == {".t": "", ".e": "edited copy, will be overwritten"}
    assert sorted(i.dst.name for i in plan.conflicts) == [".f", ".l"]


def test_a_copy_turns_into_a_link_and_back(cfg, home):
    m = module(cfg, "m", {".t": "{{KEY}}"})
    run(cfg, [m])
    assert ops(run(cfg, [m], secrets_={})) == {".t": "link"} and (home / ".t").is_symlink()
    assert ops(run(cfg, [m])) == {".t": "render"} and not (home / ".t").is_symlink()


def test_removed_items_are_unlinked_and_empty_dirs_pruned(cfg, home):
    m = module(cfg, "m", {".x/y/a": "1", ".x/z/b": "2", ".keep": "3"})
    run(cfg, [m])
    write(home / ".x/y/user-file", "mine")
    (cfg.modules_dir / "m/.x/y/a").unlink()
    (cfg.modules_dir / "m/.x/z/b").unlink()
    plan = run(cfg, [load_module(cfg, "m")])
    assert ops(plan) == {"a": "remove", "b": "remove"}
    assert (home / ".x/y/user-file").exists() and not (home / ".x/z").exists()
    assert list(read_state(cfg)["files"]) == [str(home / ".keep")]


def test_a_replaced_stale_file_is_forgotten_not_removed(cfg, home):
    m = module(cfg, "m", {".a": "x"})
    run(cfg, [m])
    (home / ".a").unlink()
    write(home / ".a", "mine now")
    (cfg.modules_dir / "m/.a").unlink()
    assert run(cfg, [load_module(cfg, "m")]).empty()
    assert (home / ".a").read_text() == "mine now" and read_state(cfg)["files"] == {}


def test_unlink_all_keeps_edited_files(cfg, home, capsys):
    m = module(cfg, "m", {".a/b": "x", ".t": "{{KEY}}"})
    run(cfg, [m])
    (home / ".t").write_text("edited")
    assert link.unlink_all(cfg) == 1
    assert not (home / ".a").exists() and (home / ".t").read_text() == "edited"
    assert "kept ~/.t" in capsys.readouterr().out
    assert not cfg.state_file.exists()
    assert link.unlink_all(cfg) == 0


def test_unlink_all_keeps_the_hooks(cfg):
    write_state(cfg, {"files": {}, "hooks": {"h": "1"}})
    link.unlink_all(cfg)
    assert read_state(cfg)["hooks"] == {"h": "1"}


def test_prune_stops_at_home(home):
    write(home / ".a/b/c", "")
    (home / ".a/b/c").unlink()
    link._prune(home / ".a/b/c")
    assert not (home / ".a").exists() and home.is_dir()


def test_symlink_failure_on_windows_explains_developer_mode(cfg, monkeypatch):
    m = module(cfg, "m", {".a": "x"})
    items = items_for(cfg, [m])
    plan = make_plan(cfg, items, {})

    def boom(self, target):
        raise OSError("no")

    monkeypatch.setattr(Path, "symlink_to", boom)
    with pytest.raises(OSError, match="^no$"):
        apply_files(cfg, plan, items)
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(OSError, match="Developer Mode"):
        apply_files(cfg, plan, items)


# ---- hooks in the plan ------------------------------------------------------------------------

def test_hook_plan(cfg, capsys):
    write_state(cfg, {"files": {}, "hooks": {"same": "1", "changed": "old", "gone": "x"}})
    plan = make_plan(cfg, {}, {"new": "1", "same": "1", "changed": "2"})
    assert plan.hooks_install == ["new", "changed"] and plan.hooks_uninstall == ["gone"]
    assert make_plan(cfg, {}, {"new": "1", "same": "1"}, force=True).hooks_install == ["new", "same"]
    link.print_plan(plan)
    out = capsys.readouterr().out
    assert "Hooks" in out and "gone  uninstall" in out and "new  install" in out and "changed  install" in out


def test_every_apply_hooks_are_always_planned(cfg, capsys):
    write_state(cfg, {"files": {}, "hooks": {"live": "1", "same": "1"}})
    plan = make_plan(cfg, {}, {"live": "1", "same": "1"}, every_apply={"live"})
    assert plan.hooks_install == ["live"] and plan.hooks_every_apply == {"live"} and not plan.empty()
    link.print_plan(plan)
    assert "▸ live  install, every apply" in capsys.readouterr().out


def test_print_plan_groups_by_module(home, capsys):
    item = Item(home / ".a", "render", Path("/s"), "zsh")
    link.print_plan(Plan([Action("render", home / ".a", item), Action("remove", home / ".old")],
                         [Item(home / ".b", "link", Path("/s"), "git")]))
    assert capsys.readouterr().out == (
        "Files  2 to change\n  zsh\n    ~ ~/.a  render\n  no longer wanted\n    - ~/.old\n"
        "Conflicts  exist and aren't dotmod's: `apply --adopt` takes them over\n  ! ~/.b  git\n")


# ---- drift ------------------------------------------------------------------------------------

def test_drift(cfg, home):
    m = module(cfg, "m", {".gone": "", ".replaced": "", ".moved": "", ".broken": "", ".edited": "{{KEY}}",
                          ".ok": "", ".fine": "{{KEY}}"})
    run(cfg, [m])
    (home / ".gone").unlink()
    (home / ".replaced").unlink()
    (home / ".replaced").write_text("file")
    (home / ".moved").unlink()
    (home / ".moved").symlink_to("/elsewhere")
    (cfg.modules_dir / "m/.broken").unlink()
    (home / ".edited").write_text("changed")
    assert sorted(drift(cfg)) == sorted([
        ("missing", home / ".gone"), ("replaced", home / ".replaced"),
        ("points elsewhere", home / ".moved"), ("broken", home / ".broken"), ("edited", home / ".edited")])


# ---- pull -------------------------------------------------------------------------------------

@pytest.fixture
def decrypted(cfg, home, monkeypatch):
    """A managed decrypted copy of modules/m/.netrc.age, with age faked."""
    src = write(cfg.modules_dir / "m/.netrc.age", "cipher")
    monkeypatch.setattr(secrets, "identity_text", lambda c: "id")
    monkeypatch.setattr(secrets, "decrypt_bytes", lambda ident, p: b"login {{USER}}\npass {{PASS}}\n")
    monkeypatch.setattr(secrets, "decrypt", lambda c: {"USER": "me", "PASS": "longsecretvalue"})
    monkeypatch.setattr(secrets, "encrypt_bytes", lambda c, data: b"enc:" + data)
    run(cfg, [load_module(cfg, "m")], {"USER": "me", "PASS": "longsecretvalue"})
    return src, home / ".netrc"


def test_pull_reencrypts_with_long_secrets_put_back(cfg, decrypted, capsys):
    src, dst = decrypted
    assert dst.read_text() == "login me\npass longsecretvalue\n"
    dst.write_text("login me\npass longsecretvalue\nextra\n")
    link.pull(cfg, dst)
    # "me" is too short to put back safely, the long value becomes its placeholder again
    assert src.read_bytes() == b"enc:login me\npass {{PASS}}\nextra\n"
    assert read_state(cfg)["files"][str(dst)]["hash"] == link._sha(dst.read_bytes())
    assert "pulled" in capsys.readouterr().out


def test_pull_keeps_binary_as_is(cfg, decrypted):
    src, dst = decrypted
    dst.write_bytes(b"\0longsecretvalue")
    link.pull(cfg, dst)
    assert src.read_bytes() == b"enc:\0longsecretvalue"


def test_pull_refuses_unmanaged_files(cfg, decrypted, home):
    with pytest.raises(DotmodError, match="is not a decrypted file managed by dotmod"):
        link.pull(cfg, write(home / ".other", "x"))
