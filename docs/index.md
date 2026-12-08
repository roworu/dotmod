# dotmod

dotmod is a dotfiles manager with modules, per-host profiles, reversible hooks and post-quantum age
secrets. It is "home-manager without nix", in one binary.

A dotfiles repo holds `dotmod.toml` and a `modules/<name>/` folder per app. dotmod symlinks each
module's files into `$HOME`. It renders `{{KEY}}` placeholders and `*.age` files from age secrets. It
runs a module's `_hook.py` for anything that is not a file.

- Start with [install](install.md) and the [quick start](quick-start.md).
- Copy from the [examples](examples/index.md).
- Look up details in the reference: [commands](commands.md), [modules](modules.md),
  [hooks](hooks.md).

## How it works

1. dotmod reads `dotmod.toml`, picks the profile for this machine and lists its modules.
2. Each module file becomes a symlink in `$HOME`. A file with secrets or condition blocks becomes a
   rendered copy instead.
3. `plan` shows the changes. `apply` makes them and runs the hooks that are new or changed.
4. dotmod records everything it did, outside the repo. `remove` undoes exactly that.

## How it compares

| | dotmod | stow | chezmoi | yadm | home-manager |
|---|---|---|---|---|---|
| files in `$HOME` | symlinks | symlinks | copies | real files | symlinks |
| templates | `{{if}}` blocks, facts | no | go templates | yes | nix |
| secrets | age, post-quantum | no | age, gpg | gpg, age | add-ons |
| scripts | sandboxed hooks | no | yes | bootstrap | yes |
| undo | `dotmod remove` | `stow -D` | manual | manual | rollback |
| needs | one binary | perl | one binary | git | nix |

dotmod is the middle ground between stow and home-manager. It does more than stow (templates,
secrets, hooks, profiles). Unlike home-manager, it does not install packages, and it has no nix
learning curve. If you want reproducible package sets too, use home-manager. If you only need
symlinks, stow is enough.
