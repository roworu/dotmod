# bugs

## release binaries can't run hooks

Seen with the linux binary of 0.1.1; `src/` is unchanged since. Files still link, but every hook fails. Installing from source (`uv tool install <path>`) works.

Reproduce with the release binary: `dotmod hook <module> check`, on a module with a sandboxed hook:

```
[PYI-...:ERROR] Failed to load Python shared library '/tmp/_MEI.../libpython3.12.so.1.0'
```

Two causes, both in `src/hooks.py`:

1. `_bwrap()` mounts a tmpfs over `/tmp`, which hides the `/tmp/_MEI*` dir the pyinstaller onefile binary unpacks itself into.
2. `_bwrap()`, `_trace()` and `check()` start hooks with `[sys.executable, "-P", "-c", ...]`. In a pyinstaller build `sys.executable` is dotmod, not python, so the code lands in dotmod's own argument parser: `error: argument command: invalid choice: ...`. Unpacking outside `/tmp` (`TMPDIR=~/.cache/x`) gets past the first cause and shows this one. `live = true` hooks use the same call, so they should fail too (not tested).

Possible fix: when `sys.frozen` is set, run hooks with a `python3` from `PATH`, or add a hidden dotmod subcommand that runs the hook code and keep the unpack dir visible in the sandbox.

The e2e tests run against a pip install, so they don't catch this; the release workflow should run a hook with the built binary.

## Failed live hook is never retried

Seen with 0.1.1 installed from source (c29ee6a) on linux.

A `live = true` hook whose `install()` fails is treated as installed: `plan` no longer lists it, and the next `apply` says there is nothing to do and exits 0.

Reproduce with a module `a` that has `live = true` in `module.toml` and this `_hook.py`:

```python
def install():
    raise RuntimeError("boom")


def uninstall():
    pass
```

```
$ dotmod apply --yes
!!! hook a: install() failed
$ dotmod apply --yes
>>> Nothing to do
```

Cause: `install_hooks()` in `src/hooks.py` records the hook's digest before running it, so that a failing hook can still be undone, but the digest stays after a failure and the hook looks up to date. The same path is used for every hook where the sandbox isn't available (macos, windows, linux without user namespaces).

Possible fix: keep the hook recorded for the undo, but with a digest that never matches, so the next `apply` undoes it and runs it again.

## `__file__` doesn't point to the module in sandboxed hooks

Seen with 0.1.1 installed from source (c29ee6a) on linux.

Sandboxed hooks run from `/tmp/dotmod-hook.py`, so `__file__` doesn't point into the module and a hook can't read files next to itself. With `live = true` the same `install()` works, because it runs from its real path. `docs/hooks.md` doesn't mention this.

Reproduce with a module that has a `data.txt` and this `_hook.py`:

```python
from pathlib import Path


def install():
    print((Path(__file__).parent / "data.txt").read_text())


def uninstall():
    pass
```

`dotmod apply` fails with `FileNotFoundError`; after adding `live = true` to `module.toml` it works.

Cause: `_bwrap()` in `src/hooks.py` binds only the hook file, to `/tmp/dotmod-hook.py`.

Workaround: read the linked copy under `Path.home()`.

Possible fix: pass the module dir to hooks (e.g. as an env variable, which would also work for `uninstall()`, since that runs from a stored copy), or document the limit.

## One failing hook blocks all hooks after it

Seen with 0.1.1 installed from source (c29ee6a) on linux.

`apply` stops at the first hook whose `install()` fails, so the hooks after it don't run. They stay pending, but a hook that keeps failing blocks them on every `apply`.

Reproduce with modules `a` and `b`, enabled in that order, where `a`'s `install()` raises and `b`'s creates a file: the file is never created, however often `apply` runs.

Cause: `install_hooks()` in `src/hooks.py` raises on the first failure. `uninstall_hooks()` already carries on and reports the failures at the end.

Possible fix: do the same for installs and exit 1 with the list of failed hooks. If stopping is intended, it should be documented.
