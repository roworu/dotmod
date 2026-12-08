# dotfiles repo layout

```toml
# dotmod.toml
[secrets]
file = "secrets.env.age"
recipients = "recipients.txt"       # age1pq1... lines, committed
identity = "~/.local/share/dotmod/identity.age"   # default, passphrase-protected, never in the repo

[profiles.default]
modules = ["git", "zsh"]

[profiles.workstation]              # picked by hostname or --profile
extends = "default"
modules = ["alacritty"]
facts = { gpu = "cuda" }
```

`modules/<name>/` mirrors `$HOME` (or `root` from `module.toml`), and dotmod symlinks its files there.
dotmod never links anything at a module's root that starts with `_`, nor `module.toml` or the root
`README.md`. Tool caches (`__pycache__`, `.ruff_cache`, `.mypy_cache`, `.pytest_cache`) are skipped anywhere.

# modules and os selection

Make one module per app, not one per os. For os differences, use one of three tools, cheapest first:

1. os overrides in `module.toml`.
2. `_linux/`, `_macos/`, `_windows/` parts: files added on that os only. They replace a common
   file with the same path. Use them with the app's own include mechanism.
   A `_hook.py` there replaces the common one the same way (see [hooks](hooks.md)).
3. inline condition blocks, for small differences in a file that can't include.

```toml
# module.toml
description = "ghostty terminal"
platforms = ["linux", "macos", "windows"]  # default all, skipped elsewhere with a note
requires = ["ghostty"]                     # binaries, `doctor` warns if missing
depends = ["fonts"]                        # enabled along with this one
conflicts = []
root = "~/.config/ghostty"                 # default "~", %VAR% is expanded
exclude = []                               # globs of common files to skip
live = false                               # hook can't be sandboxed (see [hooks](hooks.md))
network = false                            # hook may use the network
always_run = false                         # rerun the hook on every apply

[os.windows]                               # any top-level key, overridden on that os
root = "%LOCALAPPDATA%/ghostty"

[[part]]                                   # parts for conditions other than os
dir = "_cuda"
when = { gpu = "cuda" }
```

Keys resolve in this order: top-level keys, then `[os.<os>]`, then matching `[[part]]`s. Files layer
in this order: common tree minus `exclude`, then `_<os>/`, then matching part dirs. Later wins.
`plan` shows which part a file came from.

## facts and conditions

Built-in facts: `os`, `arch`, `distro`, `hostname`, `user`, `profile`. Custom facts, lowest to
highest priority:

1. probes
2. `[profiles.X] facts`
3. `<state dir>/facts.toml` (`dotmod facts set gpu none`)
4. `dotmod apply --fact gpu=cuda`

A probe is a command whose exit code is the value:

```toml
[facts.direct-connected]
run = "ping -c1 -W1 homelab.lan"
```

Probes run only when a condition uses them, and they have a short timeout. A user fact can't shadow
a built-in one. An unknown fact in a condition is an error. Hooks get facts as `DOTMOD_<NAME>`.

Inline blocks take whole lines and may nest. A file with blocks becomes a rendered copy:

```
{{if os == "macos"}}
  UseKeychain yes
{{elif distro in ["fedora", "rhel"] and not direct-connected}}
  GSSAPIAuthentication no
{{else}}
  ControlMaster auto
{{end}}
```

Comparisons are `==`, `!=`, `in [...]` and `not in [...]`. Join them with `and`, `or`, `not` and
parentheses.
