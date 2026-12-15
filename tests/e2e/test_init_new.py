import tomllib


def test_init_scaffolds_a_repo(env, tmp_path):
    target = tmp_path / "newrepo"
    env.ok("init", str(target), profile=None)
    assert (target / "dotmod.toml").is_file()
    assert (target / "modules").is_dir()
    assert (target / ".gitignore").is_file()
    assert any((target / "modules").iterdir()), "an example module is scaffolded"
    tomllib.loads((target / "dotmod.toml").read_text())


def test_init_without_path_uses_cwd(env, tmp_path):
    target = tmp_path / "cwdrepo"
    target.mkdir()
    env.ok("init", profile=None, cwd=target)
    assert (target / "dotmod.toml").is_file()


def test_init_generates_a_post_quantum_key_and_recipients(env, tmp_path):
    target = tmp_path / "newrepo"
    r = env.ok("init", str(target), profile=None)
    assert (env.home / ".local/share/dotmod/identity.age").is_file()
    lines = [l for l in (target / "recipients.txt").read_text().splitlines() if l and not l.startswith("#")]
    assert len(lines) == 1 and lines[0].startswith("age1pq1")
    assert "passphrase" in r.out and "password manager" in r.out


def test_init_refuses_an_existing_repo(env):
    before = (env.repo / "dotmod.toml").read_text()
    env.fail("init", str(env.repo), profile=None)
    assert (env.repo / "dotmod.toml").read_text() == before


def test_init_in_a_git_repo_sets_up_age_diffs(env, tmp_path):
    target = tmp_path / "gitrepo"
    target.mkdir()
    env.run("git", "init", "-q", str(target))
    env.ok("init", str(target), profile=None)
    assert "*.age diff=age" in (target / ".gitattributes").read_text()
    cfg = env.run("git", "-C", str(target), "config", "--local", "diff.age.textconv").stdout
    assert "dotmod secrets cat" in cfg
    # textconv is local git config only, never a tracked file
    assert "textconv" not in (target / ".gitattributes").read_text()


def test_fresh_repo_applies_cleanly(env, tmp_path):
    target = tmp_path / "newrepo"
    env.ok("init", str(target), profile=None)
    env.ok("apply", "--yes", repo=target, profile="default")
    env.ok("remove", repo=target, profile="default")
    assert all(kind == "dir" for kind in env.tree().values())


def test_new_scaffolds_a_module(env):
    env.ok("new", "foo")
    mod = env.repo / "modules" / "foo"
    tomllib.loads((mod / "module.toml").read_text())
    assert not (mod / "_hook.py").exists()


def test_new_refuses_an_existing_module(env):
    env.fail("new", "plain")
    assert (env.repo / "modules/plain/.config/plain/config").is_file()


def test_new_hook_writes_a_template_that_installs_and_uninstalls(env):
    env.ok("new", "foo", "--hook")
    text = (env.repo / "modules/foo/_hook.py").read_text()
    assert "def install()" in text and "def uninstall()" in text
    env.ok("hook", "foo", "install")
    env.ok("hook", "foo", "uninstall")
    assert not (env.home / ".config/foo/marker").exists()
