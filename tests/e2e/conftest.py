"""e2e harness: drives the installed `dotmod` CLI as a black box against a throwaway $HOME.

The tests encode docs/commands.md, docs/modules.md and docs/hooks.md. Where the docs leave the exact wording open, they assume:
- exit code 0 = success (warnings included), non-zero = refused or failed; failures name the path/module/fact
- `plan` prints one action per line, indented under `files (N)`/`hooks (N)`/`conflicts (N)` headers: `+link <path>`, `~render <path>`, `-remove <path>` (paths under
  $HOME as `~/...`), `hook <module> install|uninstall|rerun`; a clean state prints none of those;
  `plan` never changes anything; `apply --force` counts unchanged files on one `=redo` line
- hook problems come last as `<module> install|undo: <reason>` lines
- `apply` asks `[Y/n]` (Enter applies) unless `--yes`; with no tty / EOF it aborts without changes
- `keys init` prints the generated passphrase once as `passphrase: <value>`
- the passphrase is asked by age on the tty ("passphrase" in the prompt)
- `status` exits non-zero when it reports drift (edited copy, missing/broken link, ...)
- hook facts env vars: DOTMOD_<FACT NAME UPPERCASED, "-" -> "_">
"""

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pexpect
import pytest

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "repo"
PASS_RE = r"[Pp]assphrase[^\n]*:"
UNSET = object()


@dataclass
class Result:
    code: int
    out: str

    @property
    def ok(self) -> bool:
        return self.code == 0

    def plan(self) -> list[tuple[str, str]]:
        """(action, rest of line) for every plan action line."""
        rows = []
        for line in self.out.splitlines():
            m = re.match(r"\s*([+~-]\w+|hook)\s+(.*\S)", line)
            if m:
                rows.append((m.group(1), m.group(2)))
        return rows

    def has(self, action: str, needle: str) -> bool:
        return any(a == action and needle in rest for a, rest in self.plan())


class Env:
    """One test's world: $HOME, state dir, a copy of the fixture repo and a PATH shim dir."""

    def __init__(self, root: Path, keyring=None):
        self.root = root
        self.home, self.state, self.tmp, self.bin = (root / n for n in ("home", "state", "tmp", "bin"))
        self.repo = root / "repo"
        for d in (self.home, self.state, self.tmp, self.bin):
            d.mkdir()
        shutil.copytree(FIXTURE, self.repo)
        for f in ("plain/.local/bin/plain-hi", "scripts/.local/bin/one", "scripts/.local/bin/two"):
            (self.repo / "modules" / f).chmod(0o755)
        self.get_keyring = keyring  # callable, so only secrets tests need a working `keys init`
        self.passphrase: str | None = None
        self.profile_name = "default"
        self.vars = {
            **{k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "PYTHONPATH")},
            "HOME": str(self.home), "USER": "e2e", "LOGNAME": "e2e", "TMPDIR": str(self.tmp),
            "XDG_STATE_HOME": str(self.state), "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_CACHE_HOME": str(self.home / ".cache"),
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_PAGER": "cat",
            "GIT_AUTHOR_NAME": "e2e", "GIT_AUTHOR_EMAIL": "e2e@example.com",
            "GIT_COMMITTER_NAME": "e2e", "GIT_COMMITTER_EMAIL": "e2e@example.com",
        }
        self.vars["PATH"] = f"{self.bin}:{self.vars['PATH']}"
        self.exe = shutil.which("dotmod", path=self.vars["PATH"]) or "dotmod"

    # ---- running dotmod -------------------------------------------------------------------

    def dm(self, *args: str, profile=UNSET, repo: Path | None = None, answers=(), passphrase=False,
           env=None, cwd: Path | None = None, timeout: int = 90) -> Result:
        """Run `dotmod [--profile P] args`. Uses a tty when answers/passphrase are given.

        answers: [(regex, reply)] sent whenever the prompt shows up. passphrase: True answers age's
        prompt with the env's passphrase, a str answers with that string.
        """
        prof = self.profile_name if profile is UNSET else profile
        cmd = [self.exe, *(["--profile", prof] if prof else []), *(["--repo", str(repo)] if repo else []), *args]
        e = {**self.vars, **(env or {})}
        cwd = cwd or self.repo
        if not (answers or passphrase):
            p = subprocess.run(cmd, env=e, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=timeout)
            return Result(p.returncode, p.stdout + p.stderr)
        rules = list(answers)
        if passphrase:
            rules.append((PASS_RE, passphrase if isinstance(passphrase, str) else self.passphrase))
        child = pexpect.spawn(cmd[0], cmd[1:], env=e, cwd=str(cwd), encoding="utf-8", timeout=timeout)
        out = ""
        while True:
            i = child.expect([r for r, _ in rules] + [pexpect.EOF])
            out += child.before + (child.after if i < len(rules) else "")
            if i == len(rules):
                break
            child.sendline(rules[i][1])
        child.close()
        code = child.exitstatus if child.exitstatus is not None else 128 + (child.signalstatus or 0)
        return Result(code, out.replace("\r\n", "\n"))

    def apply(self, *args: str, **kw) -> Result:
        return self.dm("apply", "--yes", *args, **kw)

    def ok(self, *args: str, **kw) -> Result:
        """Run and assert exit 0."""
        r = self.dm(*args, **kw)
        assert r.ok, f"dotmod {' '.join(args)} failed ({r.code}):\n{r.out}"
        return r

    def fail(self, *args: str, **kw) -> Result:
        """Run and assert non-zero exit."""
        r = self.dm(*args, **kw)
        assert not r.ok, f"dotmod {' '.join(args)} unexpectedly succeeded:\n{r.out}"
        return r

    def run(self, *cmd: str, input: str | None = None, env=None) -> subprocess.CompletedProcess:
        """Run a non-dotmod command in the test's environment."""
        return subprocess.run(cmd, env={**self.vars, **(env or {})}, cwd=self.repo, input=input,
                              capture_output=True, text=True)

    # ---- building repos -------------------------------------------------------------------

    def use(self, *modules: str, name: str = "t", extra: str = "") -> None:
        """Make a profile of exactly these modules the default for dm()."""
        with (self.repo / "dotmod.toml").open("a") as f:
            f.write(f"\n[profiles.{name}]\nmodules = {list(modules)!r}\n".replace("'", '"') + extra)
        self.profile_name = name

    def toml(self, text: str) -> None:
        """Append raw toml to dotmod.toml."""
        with (self.repo / "dotmod.toml").open("a") as f:
            f.write("\n" + text + "\n")

    def module(self, name: str, files: dict[str, str | bytes] | None = None, toml: str | None = None,
               hook: str | None = None) -> Path:
        """Create modules/<name> with files (rel path -> content), module.toml and _hook.py."""
        mod = self.repo / "modules" / name
        mod.mkdir(parents=True, exist_ok=True)
        content = dict(files or {})
        if toml is not None:
            content["module.toml"] = toml
        if hook is not None:
            content["_hook.py"] = hook
        for rel, data in content.items():
            self.write(mod / rel, data)
        return mod

    @staticmethod
    def write(path: Path, data: str | bytes) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def git_init(self) -> None:
        self.run("git", "init", "-q", "-b", "main", str(self.repo))

    # ---- keys and secrets -----------------------------------------------------------------

    def with_keys(self, secrets: dict[str, str] | None = None) -> None:
        """Install the shared test identity + recipients; optionally encrypt a secrets.env.age."""
        keyring = self.get_keyring()
        ident = self.home / ".local/share/dotmod/identity.age"
        ident.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(keyring.identity, ident)
        (self.repo / "recipients.txt").write_text(keyring.recipients)
        self.passphrase = keyring.passphrase
        if secrets is not None:
            self.set_secrets(secrets)

    def set_secrets(self, secrets: dict[str, str]) -> None:
        text = "".join(f"{k}={v}\n" for k, v in secrets.items())
        (self.repo / "secrets.env.age").write_bytes(self.encrypt(text.encode()))

    def encrypt(self, data: bytes) -> bytes:
        p = subprocess.run(["age", "-R", str(self.repo / "recipients.txt")], input=data,
                           capture_output=True, check=True)
        return p.stdout

    def new_identity(self) -> tuple[Path, str]:
        """A plain (not passphrase-protected) pq identity file and its recipient, e.g. a backup key."""
        path = self.root / f"backup{len(list(self.root.glob('backup*')))}.key"
        subprocess.run(["age-keygen", "-pq", "-o", str(path)], check=True, capture_output=True)
        pub = subprocess.run(["age-keygen", "-y", str(path)], check=True, capture_output=True, text=True)
        return path, pub.stdout.strip()

    @staticmethod
    def age_decrypt(identity: Path, data: bytes) -> subprocess.CompletedProcess:
        return subprocess.run(["age", "-d", "-i", str(identity)], input=data, capture_output=True)

    def editor(self, script: str) -> dict[str, str]:
        """A $VISUAL that runs a python snippet with the file path in `path` (a Path)."""
        ed = self.bin / "editor"
        ed.write_text(f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\npath = Path(sys.argv[1])\n{script}\n")
        ed.chmod(0o755)
        return {"VISUAL": str(ed), "EDITOR": str(ed)}

    # ---- inspecting -----------------------------------------------------------------------

    def tree(self, base: Path | None = None) -> dict[str, str]:
        """Every path under base (default $HOME) -> 'dir' | 'link:<target>' | 'file'."""
        base = base or self.home
        out = {}
        for p in sorted(base.rglob("*")):
            rel = str(p.relative_to(base))
            if base == self.home and rel.startswith(".local/share/dotmod"):
                continue  # the age identity, kept on purpose
            out[rel] = f"link:{os.readlink(p)}" if p.is_symlink() else "dir" if p.is_dir() else "file"
        if base == self.home:  # parents of the identity
            for d in (".local/share", ".local"):
                if out.get(d) == "dir" and not any(k.startswith(d + "/") for k in out):
                    del out[d]
        return out

    def state_files(self) -> list[Path]:
        return [p for p in self.state.rglob("*") if p.is_file()]

    def everything_on_disk(self, needle: bytes, *, skip: tuple[Path, ...] = ()) -> list[Path]:
        """Files under repo/state/tmp containing needle (plaintext leak check)."""
        hits = []
        for base in (self.repo, self.state, self.tmp):
            for p in base.rglob("*"):
                if p.is_file() and not p.is_symlink() and p not in skip and needle in p.read_bytes():
                    hits.append(p)
        return hits

    def is_link_to_repo(self, rel: str, module: str, src: str | None = None) -> bool:
        p = self.home / rel
        return p.is_symlink() and p.resolve() == (self.repo / "modules" / module / (src or rel)).resolve()


@dataclass
class Keyring:
    identity: Path
    recipients: str
    passphrase: str


@pytest.fixture(scope="session")
def keyring(tmp_path_factory) -> Keyring:
    """One real `keys init` run, shared: pq identity is slow-ish and every secrets test needs one."""
    env = Env(tmp_path_factory.mktemp("keyring"))
    out = env.dm("keys", "init", profile=None).out
    m = re.search(r"passphrase:\s*(\S.*?)\s*$", out, re.M)
    assert m, f"keys init must print `passphrase: <value>`:\n{out}"
    return Keyring(env.home / ".local/share/dotmod/identity.age",
                   (env.repo / "recipients.txt").read_text(), m.group(1))


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "sandboxed: needs a working bwrap (skipped where it can't run)")


@pytest.fixture
def env(tmp_path, request) -> Env:
    if request.node.get_closest_marker("sandboxed"):
        request.getfixturevalue("bwrap")
    return Env(tmp_path, lambda: request.getfixturevalue("keyring"))


@pytest.fixture
def bwrap() -> None:
    """Sandbox tests: skip where bwrap can't run, unless the container demands it."""
    ok = shutil.which("bwrap") and subprocess.run(
        ["bwrap", "--unshare-user", "--ro-bind", "/", "/", "true"], capture_output=True).returncode == 0
    if not ok:
        if os.environ.get("DOTMOD_E2E_REQUIRE_BWRAP"):
            pytest.fail("bwrap unusable in the container (check podman security options)")
        pytest.skip("bwrap unusable here")


HOOK_TMPL = '''\
from pathlib import Path

DIR = Path.home() / ".cache" / "{name}"


def install() -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / "marker").write_text("{value}\\n")


def uninstall() -> None:
    (DIR / "marker").unlink(missing_ok=True)
    for d in (DIR, DIR.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''


def hook(name: str = "h", value: str = "on") -> str:
    """A well-behaved hook that writes ~/.cache/<name>/marker and removes it again."""
    return HOOK_TMPL.format(name=name, value=value)


COUNTING_HOOK = '''\
from pathlib import Path

LOG = Path.home() / ".cache" / "{name}" / "calls"


def install() -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write("install\\n")


def uninstall() -> None:
    LOG.unlink(missing_ok=True)
    for d in (LOG.parent, LOG.parent.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''


def counting_hook(name: str = "count") -> str:
    """A hook whose ~/.cache/<name>/calls gets one line per install(), so re-runs are countable."""
    return COUNTING_HOOK.format(name=name)


def shim(env, name: str, script: str) -> None:
    """Put an executable on PATH; under $HOME because sandboxed hooks get a fresh /tmp."""
    d = env.home / ".shims"
    env.write(d / name, script).chmod(0o755)
    env.vars["PATH"] = f"{d}:{env.vars['PATH']}"


def ld_hook(call: str) -> str:
    """A hook whose install() and uninstall() both run `call` (python code, may use `subprocess`)."""
    return f'''\
import subprocess
from pathlib import Path

OUT = Path.home() / ".cache" / "ld" / "out"


def install() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(str({call}))


def uninstall() -> None:
    {call}
    OUT.unlink(missing_ok=True)
    for d in (OUT.parent, OUT.parent.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''


SANDBOX_MODES = [pytest.param("", id="sandboxed", marks=pytest.mark.sandboxed),
                 pytest.param("live = true\n", id="live")]
