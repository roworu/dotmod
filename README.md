# dotmod

A dotfiles manager with modules, per-host profiles, reversible hooks and post-quantum age secrets.
"home-manager without nix", in one binary.

**Docs:** <https://roworu.github.io/dotmod/>

## Features

- symlinks module files into `$HOME`, and `dotmod remove` undoes exactly that
- one module per app, with `_linux/`, `_macos/` and `_windows/` parts
- profiles per machine, and facts for `{{if}}` blocks
- secrets with age (post-quantum), as `{{KEY}}` placeholders or whole `.age` files
- sandboxed `_hook.py` hooks for anything that is not a file

## How it works

```mermaid
flowchart LR
  toml["dotmod.toml<br>profile: modules, facts"] --> apply
  mods["modules/&lt;name&gt;/<br>files, _&lt;os&gt;/, parts, _hook.py"] --> apply
  sec["secrets.env.age, *.age"] -- "decrypted in memory" --> apply
  apply["dotmod apply"] -- "plain file: symlink" --> home["$HOME"]
  apply -- "secrets or conditions: rendered copy" --> home
  apply -- "_hook.py install(), sandboxed" --> home
  apply -- "records every change" --> state["state dir<br>~/.local/state/dotmod"]
  state --> remove["dotmod remove"] -- "undoes exactly that" --> home
```

## Install

linux:

```
curl -fsSL --create-dirs https://github.com/roworu/dotmod/releases/latest/download/dotmod-linux-x86_64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
```

macos:

```
curl -fsSL --create-dirs https://github.com/roworu/dotmod/releases/latest/download/dotmod-macos-arm64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
```

Run the same command again to update.

## Quick start

```
dotmod init ~/dotfiles   # save the printed passphrase
cd ~/dotfiles
dotmod new zsh           # put your files in modules/zsh
dotmod enable zsh
dotmod plan
dotmod apply
```

See the [docs](https://roworu.github.io/dotmod/examples/) for examples.

## Development

See [docs/development.md](docs/development.md) and [CHANGELOG.md](CHANGELOG.md).
