# Commands

Every command, in the order you'd use them.

| Command | Does |
|---|---|
| [`init`](#init) | make a dotfiles repo and an age key |
| [`new`](#new) | make a module |
| [`enable` / `disable`](#enable-disable) | add or drop a module in a profile |
| [`plan`](#plan) | show what `apply` would change |
| [`apply`](#apply) | link files and run hooks |
| [`status`](#status) | report drift |
| [`facts`](#facts) | set a fact for this machine |
| [`hook`](#hook) | run or check one hook |
| [`doctor`](#doctor) | check tools, sandbox and hooks |
| [`keys`](#keys) | manage the age key and recipients |
| [`secrets`](#secrets) | edit and encrypt secrets |
| [`remove`](#remove) | undo everything |

Global flags: `--repo PATH` (default: the nearest `dotmod.toml` upwards) and `--profile NAME`.

Every command exits 0 on success. On failure it exits non-zero and prints `!!! <reason>` on stderr.
`status` exits 1 on drift.

dotmod records what it puts in `$HOME` in `~/.local/state/dotmod` (`%LOCALAPPDATA%\dotmod` on
windows), never in the repo. So `remove` takes away exactly that. dotmod never overwrites a file it
did not make, and it notices copies you edited.

## init

Scaffold a dotfiles repo: `dotmod.toml`, an example module and a post-quantum age key. dotmod prints
the key passphrase once. Save it. In a git repo it also adds `*.age diff=age` to
`.gitattributes` and a local `diff.age.textconv`.

```
dotmod init ~/dotfiles
```

```
passphrase: E6lWGaYR5BsBLcpWxTobBMhH
store it in your password manager: it's the only way back if this machine is lost
initialized /home/you/dotfiles
```

## new

Scaffold `modules/<name>/` with a `module.toml`. `--hook` adds a `_hook.py` template.

```
dotmod new zsh
dotmod new zsh --hook
```

```
>>> created module zsh at /home/you/dotfiles/modules/zsh
```

Creates `modules/zsh/module.toml` (and `_hook.py` with `--hook`).

## enable / disable

Add or remove a module in the current profile.

```
dotmod enable zsh
dotmod --profile workstation enable alacritty
dotmod disable zsh
```

```
>>> enabled zsh in profile default
>>> enabled alacritty in profile workstation
>>> disabled zsh in profile default
```

Edits `modules = [...]` in `dotmod.toml`.

## plan

Show what `apply` would change (files, which part a file came from, lint warnings, sandbox
previews of hooks) without touching anything. `--fact NAME=VALUE` sets a fact for this run.

```
dotmod plan
dotmod plan --fact gpu=cuda
```

```
files (3)
  +link    ~/.config/example/config
  ~render  ~/.ssh/config
  -remove  ~/.config/old/config
hooks (2)
  hook     zsh install
  hook     git rerun
    warning: zsh: install() writes ~/.config/zsh but uninstall() never mentions it
```

- `+link`: new symlink
- `~render`: rendered or decrypted copy
- `-remove`: no longer wanted
- `hook <module> install|uninstall|rerun`: rerun = undo, then install again (the hook or its facts changed)

If a file exists and isn't ours, `plan` reports `!conflict <path> already exists and is not managed by dotmod`.

## apply

`apply` is incremental. It asks first, then undoes stale hooks, links files and installs changed
hooks. Hooks go last, so a failing one can't skip linking. It refuses to overwrite a file dotmod
doesn't manage.

```
dotmod apply
dotmod apply --yes             # no prompt
dotmod apply --force           # relink/rerender every file, rerun every hook
dotmod apply --fact gpu=cuda
```

The plan, then the prompt, then progress. A hook's own output is indented under its step:

```
files (1)
  +link    ~/.config/example/config
hooks (1)
  hook     zsh install

Apply? [Y/n] y
files    1 changed
install  zsh
         │ zsh plugins downloaded
>>> Done!
```

With `--force`, files that are already up to date are counted on one line
(`=redo    52 unchanged files (--force)`), so the real changes stand out.

If nothing needs to change, it prints `>>> Nothing to do`. Ctrl+C prints `aborted` and exits 130.

Only one `apply`, `remove` or `hook` runs at a time. A second one prints
`>>> Waiting for another dotmod run to finish...` and starts when the first ends.

Hook problems are listed last, one line each, and `apply` exits 1. A hook whose undo failed is
not installed again. If a hook fails with an exception, its traceback shows only the hook's own
frames.

```
undo     fonts
         ✗ failed, see the end
files    52 changed
install  zsh
skip     fonts install (its undo failed)

!!! 2 hook problems:
    fonts undo: stray write to ~/.local/share/fonts/Font.ttf (install() never touched it)
    fonts install: skipped, its undo failed
Fix the hook, then run `dotmod apply` again.
```

Hooks that ran subprocesses get one note at the end, since their writes aren't traced.

## status

Report drift: missing, broken or replaced links, and edited copies. Exits 1 if anything drifted.

```
dotmod status
```

```
clean
```

If anything drifted, it exits 1 and prints one line per drifted path:

```
missing  /home/you/.config/example/config
replaced /home/you/.zshrc (now a regular file)
changed  /home/you/.gitconfig (points elsewhere)
broken   /home/you/.vimrc (target is gone)
edited   /home/you/.ssh/config
```

## facts

Set a fact for this machine. It is stored in `<state dir>/facts.toml`. See
[facts](modules.md#facts).

```
dotmod facts set gpu none
```

```
>>> set fact gpu=none
```

Writes `"gpu" = "none"` to `<state dir>/facts.toml`.

## hook

Run one module's hook by hand: `install`, `uninstall` or `check`. `check` runs install, then
uninstall, over an empty temporary home, which must end up empty. See [hooks](hooks.md).

```
dotmod hook zsh install
dotmod hook zsh check
```

```
check zsh
install   created  /tmp/tmp.x/home/.config
install   created  /tmp/tmp.x/home/.config/zsh
install   created  /tmp/tmp.x/home/.config/zsh/marker
uninstall removed  /tmp/tmp.x/home/.config
uninstall removed  /tmp/tmp.x/home/.config/zsh
uninstall removed  /tmp/tmp.x/home/.config/zsh/marker
```

If a path is still there after `uninstall()`, dotmod reports
`!! leftover: <path> created by install(), still there after uninstall()` and the exit code is 1.
`install` and `uninstall` print `install  zsh` and `undo     zsh`, and list problems last like `apply`.

## doctor

Check the age binary, required tools, sandbox availability, `live` hooks and the hook round trip.

```
dotmod doctor
```

```
age: /usr/bin/age (1.3.2)
warning: bwrap sandbox unavailable (bwrap not found in PATH), hooks run with the tracing fallback
warning: module ghostty requires ghostty, not found
```

## keys

Manage the age identity and recipients. Keys are post-quantum by default (`age-keygen -pq`,
ML-KEM-768 + X25519), and the identity is passphrase-encrypted. age refuses to mix pq and classic
recipients, so ssh and plugin keys need `[secrets] classic = true` (`doctor` warns). `rekey`
re-encrypts every `.age` file. Old ciphertext stays in git history, so after a leak, rotate the
real credentials.

```
dotmod keys init               # make an identity (init already does this)
dotmod keys show               # identity path and recipients
dotmod keys add-recipient age1pq1...
dotmod keys rekey              # after adding/removing a recipient
```

```
$ dotmod keys show
identity: /home/you/.local/share/dotmod/identity.age
recipient: age1pq1c32hj7gvq...

$ dotmod keys add-recipient age1pq1...
>>> recipient in recipients.txt, run `dotmod keys rekey` to re-encrypt existing files

$ dotmod keys rekey
rekeyed secrets.env.age
rekeyed modules/ssh/.ssh/config.age
```

## secrets

Two kinds of secrets:

- dotmod fills `{{KEY}}` placeholders in a module file from `secrets.env.age` when the key exists.
  It decrypts the secrets in memory only. The file becomes a rendered copy.
- A module file ending in `.age` is encrypted whole: `modules/ssh/.ssh/config.age` deploys to
  `~/.ssh/config` (mode 0600, placeholders still rendered).

```
dotmod secrets edit                                # edit secrets.env.age in $VISUAL
dotmod secrets encrypt modules/ssh/.ssh/config     # -> config.age, plaintext deleted
dotmod secrets edit modules/ssh/.ssh/config.age    # decrypt, edit, re-encrypt on save
dotmod secrets cat modules/ssh/.ssh/config.age     # print decrypted
dotmod secrets pull ~/.ssh/config                  # take an edited deployed copy back into the repo
```

`encrypt` prints `>>> encrypted modules/ssh/.ssh/config -> modules/ssh/.ssh/config.age`. `edit` with
no file prints `encrypted -> secrets.env.age`, and `edit` of a `.age` file is silent. `cat` writes the
plaintext to stdout. `pull` prints:

```
>>> pulled /home/you/.ssh/config -> /home/you/dotfiles/modules/ssh/.ssh/config.age
```

Decrypting asks for the identity passphrase on the tty.

Example: a new module with a fully encrypted `~/.ssh/config`:

```
dotmod new ssh && dotmod enable ssh
mkdir -p modules/ssh/.ssh && cp ~/.ssh/config modules/ssh/.ssh/config
dotmod secrets encrypt modules/ssh/.ssh/config   # -> config.age, plaintext deleted
mv ~/.ssh/config ~/.ssh/config.bak               # dotmod won't replace a foreign file
dotmod apply
```

```
files (1)
  ~render  ~/.ssh/config

Apply? [Y/n] y
files    1 changed
>>> Done!
```

## remove

Undo everything dotmod put in `$HOME` (files and hook effects).

```
dotmod remove
```

```
>>> Removing managed files...
undo     zsh
>>> All modules removed!
```
