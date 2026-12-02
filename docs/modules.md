# dotfiles repo layout

```toml
# dotmod.toml
[secrets]
file = "secrets.env.age"
recipients = "recipients.txt"       # age1pq1... lines, committed
identity = "~/.local/share/dotmod/identity.age"   # default; passphrase-protected, never in the repo

[profiles.default]
modules = ["git", "zsh"]

[profiles.workstation]              # picked by hostname or --profile
extends = "default"
modules = ["alacritty"]
facts = { gpu = "cuda" }
```

`modules/<name>/` mirrors `$HOME` (or `root` from `module.toml`) and is symlinked there.
Anything at a module's root starting with `_`, `module.toml` and the root `README.md` are never linked.

# modules and os selection

One module per app, not per os. Three tools, cheapest first:

1. os overrides in `module.toml`.
2. `_linux/`, `_macos/`, `_windows/` parts: files added on that os only, replacing a common
   file with the same path. Pair with the app's own include mechanism.
   A `_hook.py` there replaces the common one the same way (see [hooks](hooks.md)).
3. inline condition blocks, for small differences in a file that can't include.

```toml
# module.toml
description = "ghostty terminal"
platforms = ["linux", "macos", "windows"]  # default all; elsewhere skipped with a note
requires = ["ghostty"]                     # binaries; `doctor` warns if missing
depends = ["fonts"]                        # enabled along with this one
conflicts = []
root = "~/.config/ghostty"                 # default "~"; %VAR% is expanded
exclude = []                               # globs of common files to skip
live = false                               # hook can't be sandboxed (see [hooks](hooks.md))
network = false                            # hook may use the network

[os.windows]                               # any top-level key, overridden on that os
root = "%LOCALAPPDATA%/ghostty"

[[part]]                                   # parts for conditions other than os
dir = "_cuda"
when = { gpu = "cuda" }
```

Resolution: top-level keys, then `[os.<os>]`, then matching `[[part]]`s. Files: common tree minus
`exclude`, then `_<os>/`, then matching part dirs; later wins. `plan` shows which part a file
came from.

## facts and conditions

Built-in facts: `os`, `arch`, `distro`, `hostname`, `user`, `profile`. Custom facts, lowest to
highest priority: probes, `[profiles.X] facts`, `<state dir>/facts.toml` (`dotmod facts set gpu none`),
`dotmod apply --fact gpu=cuda`. A probe is a command whose exit code is the value:

```toml
[facts.direct-connected]
run = "ping -c1 -W1 homelab.lan"
```

Probes run only when a condition uses them, with a short timeout. A user fact can't shadow a
built-in one and an unknown fact in a condition is an error. Hooks get facts as `DOTMOD_<NAME>`.

Inline blocks, whole lines only, may nest; a file with blocks becomes a rendered copy:

```
{{if os == "macos"}}
  UseKeychain yes
{{elif distro in ["fedora", "rhel"] and not direct-connected}}
  GSSAPIAuthentication no
{{else}}
  ControlMaster auto
{{end}}
```

Comparisons are `==`, `!=`, `in [...]`, `not in [...]`, joined with `and`, `or`, `not`, parentheses.
