# Examples

[`examples/`](https://github.com/roworu/dotmod/tree/main/examples) is a working dotfiles repo, one
module per feature. To copy a module into your repo:

```
curl -fsSL https://github.com/roworu/dotmod/archive/main.tar.gz | tar -xz -C ~/dotfiles/modules --strip-components=3 dotmod-main/examples/modules/tmux
```

Then add `"tmux"` to `modules` in your `dotmod.toml`. Replace `tmux` with any module below.

## tmux: plain files

`modules/tmux/.config/tmux/tmux.conf` is linked to `~/.config/tmux/tmux.conf`. Edit it in the repo
or through the link: it's the same file.

`README.md` at the module root is never linked. For other files that should stay in the repo, use
`exclude`:

```toml
--8<-- "examples/modules/tmux/module.toml"
```

## git: one module for every os

```
modules/git
├── .gitconfig
├── _linux/.config/git/os
├── _macos/.config/git/os
└── _windows/.config/git/os
```

`.gitconfig` is the same everywhere and includes `~/.config/git/os`, which comes from the folder of
the current os.

## ssh: secrets

```
--8<-- "examples/modules/ssh/.ssh/config"
```

The values of `{{HOMELAB_HOST}}` and `{{HOMELAB_USER}}` live in `secrets.env.age`
(`dotmod secrets edit`). To hide a whole file, encrypt it:
`dotmod secrets encrypt modules/ssh/.ssh/config.d/work` makes `work.age`, deployed decrypted.

## fonts: a first hook

Each hook comes in python (`_hook.py`) and bash (`_hook.sh`). Keep the one you like and
delete the other: if both are there, `_hook.py` runs.

=== "python"

    ```python
    --8<-- "examples/modules/fonts/_hook.py"
    ```

=== "bash"

    ```bash
    --8<-- "examples/modules/fonts/_hook.sh"
    ```

Downloads a font, checks its SHA-256 and unpacks it. To upgrade, change `URL` and `SHA256`: the next
`apply` runs `install` again.

## uv: a hook on every apply

=== "python"

    ```python
    --8<-- "examples/modules/uv/_hook.py"
    ```

=== "bash"

    ```bash
    --8<-- "examples/modules/uv/_hook.sh"
    ```

```toml
--8<-- "examples/modules/uv/module.toml"
```

Most hooks run only when they change. `every_apply` runs this one on each `apply`, so
`uv self update` keeps uv on its latest release. `apply` doesn't ask first when this is all it
would do.

## settings: a hook per os

```
modules/settings
├── module.toml
├── _data/gnome.txt
├── _data/macos.txt
├── _linux/_hook.py
└── _macos/_hook.py
```

=== "python"

    ```python
    --8<-- "examples/modules/settings/_macos/_hook.py"
    ```

=== "bash"

    ```bash
    --8<-- "examples/modules/settings/_macos/_hook.sh"
    ```

```
--8<-- "examples/modules/settings/_data/macos.txt"
```

Each os runs only the hook in its own folder: `defaults write` on macos, `gsettings set` on linux.
The lists live in `_data/`, which is never linked; edit one and the next `apply` runs `install()`
again. The macos hook adds a note, shown at the end of `apply`, to log out.

## zsh: a bigger hook

=== "python"

    ```python
    --8<-- "examples/modules/zsh/_hook.py"
    ```

=== "bash"

    ```bash
    --8<-- "examples/modules/zsh/_hook.sh"
    ```

Downloads plugins and writes a PATH from the folders that exist. `.zshrc` stays a plain link and
sources what the hook wrote. If zsh isn't your login shell, the hook writes a line to
`$DOTMOD_NOTES`, and `apply` shows it at the end: hook output is hidden on a terminal.

## llama: a hook per machine

=== "python"

    ```python
    --8<-- "examples/modules/llama/_hook.py"
    ```

=== "bash"

    ```bash
    --8<-- "examples/modules/llama/_hook.sh"
    ```

```toml
--8<-- "examples/modules/llama/module.toml"
```

Builds llama.cpp with CUDA on the `workstation` profile, ROCm on `desktop` and Metal on macos
(`DOTMOD_PROFILE`). `module.toml`:

- `profiles` skips llama on every other machine.
- `[deps] modules` needs `zsh`, which puts `~/.local/bin/llama-serve` on PATH. `apply` stops if
  zsh isn't enabled, and runs its hook first.
- `[deps] tools`, `[os.macos.deps]` and `[profile.<name>.deps]` list the build tools of each
  machine, so `doctor` and `apply` warn when one is missing.

For a new release run `dotmod hook llama install`.

## Profiles

```toml
--8<-- "examples/dotmod.toml"
```

A machine named `workstation`, `desktop` or `macbook` gets that profile, others get `default` (or
pass `--profile`). Every profile has the same modules: llama's `module.toml` picks its machines.

To try fewer modules on one machine, put a `dotmod.local.toml` next to `dotmod.toml`. It replaces
the profile's list, and `.gitignore` keeps it out of git:

```toml
modules = ["tmux", "git"]
```
