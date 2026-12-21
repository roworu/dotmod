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

## llama: a hook per machine

=== "python"

    ```python
    --8<-- "examples/modules/llama/_hook.py"
    ```

=== "bash"

    ```bash
    --8<-- "examples/modules/llama/_hook.sh"
    ```

Builds llama.cpp, with CUDA on the `workstation` profile (`DOTMOD_PROFILE`). For a new release run
`dotmod hook llama install`.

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
sources what the hook wrote.

## Profiles

```toml
--8<-- "examples/dotmod.toml"
```

A machine named `workstation` gets that profile, others get `default` (or pass `--profile`).
