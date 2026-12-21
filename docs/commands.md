# Commands

Global flags: `--repo PATH` (default: the nearest `dotmod.toml` upwards), `--profile NAME`
and `-v`/`--verbose` (show hook output while hooks run).
On failure a command prints `error: <reason>` and exits non-zero. `NO_COLOR=1` turns off colors.

| Command | Does |
|---|---|
| `init [PATH]` | make a repo, an example module and an age key (prints the passphrase once: save it) |
| `new NAME [--hook]` | make `modules/NAME/` with a `module.toml` (and a `_hook.py` template) |
| `enable NAME` / `disable NAME` | add or drop a module in the current profile (`--local`: [only on this machine](modules.md#one-machine-only)) |
| `plan` | show what `apply` would change |
| `apply [--yes] [--force] [--adopt]` | link files, run hooks |
| `status` | report drift, exit 1 if any |
| `hook NAME install\|uninstall` | run one hook by hand |
| `doctor` | check age, python and the tools modules require |
| `keys init\|show\|add-recipient KEY\|rekey` | manage the age key and recipients |
| `secrets edit\|encrypt\|cat\|pull [FILE]` | edit and encrypt secrets |
| `remove` | undo everything |

## plan and apply

```
dotmod · default  3 modules · ~/dotfiles

Files  3 to change
  zsh
    + ~/.zshrc
  ssh
    ~ ~/.ssh/config  render
  no longer wanted
    - ~/.oldrc
Hooks
  ▸ zsh  install
Conflicts  exist and aren't dotmod's: `apply --adopt` takes them over
  ! ~/.gitconfig  git
```

`+` new link, `~` rendered or decrypted copy, `-` file no module wants any more, `!` a file in the
way. `apply` shows the plan, asks (Enter is yes), then removes hooks of disabled modules, writes
files and runs new or changed hooks:

```
✓ files 2 linked, 1 removed
✓ zsh install  1.2s

Notes
  ! zsh: restart your shell

✓ done
```

On a terminal a running hook shows one status line with its last output line; its full output is
shown only if it fails. With `--verbose`, or when the output isn't a terminal, the output is printed
indented under a `▸ zsh install` line. Lines a hook writes to `$DOTMOD_NOTES` are listed under
`Notes` at the end.

- `--yes`: don't ask.
- `--force`: rewrite every file and rerun every hook.
- `--adopt`: take over files in the way. A file is moved into the module and linked (check
  `git diff`). Where a secret copy goes, the old file is kept as `.bak`.

A failed hook doesn't stop the others. Failures are listed last, `apply` exits 1, and the hook runs
again on the next `apply`. Only one `apply`, `remove` or `hook` runs at a time.

## What dotmod owns

A symlink into the repo's `modules/` is dotmod's. A copy is dotmod's while it still has the content
dotmod wrote. dotmod never touches anything else unless you pass `--adopt`. It keeps a list of the
paths it wrote in `~/.local/state/dotmod/state.json` so it can find them later. If you lose that file,
the next `apply` writes it again.

`remove` runs every hook's `uninstall()` and deletes the files that are still dotmod's. A copy you
edited stays.

## Secrets

- `{{KEY}}` in a module file is filled from `secrets.env.age` (`KEY=value` lines). The file becomes a
  copy, readable only by you.
- A module file ending in `.age` is decrypted whole: `.ssh/config.age` becomes `~/.ssh/config` (0600).

```
dotmod secrets edit                           # edit secrets.env.age in $VISUAL
dotmod secrets encrypt modules/ssh/.ssh/config  # -> config.age, plaintext deleted
dotmod secrets edit modules/ssh/.ssh/config.age
dotmod secrets cat modules/ssh/.ssh/config.age
dotmod secrets pull ~/.ssh/config             # take an edited copy back into the repo
```

Keys are post-quantum (`age-keygen -pq`) and the identity is protected by a passphrase. After
`keys add-recipient`, run `keys rekey` to encrypt every `.age` file again. ssh or plugin recipients
need `classic = true` under `[secrets]`.
