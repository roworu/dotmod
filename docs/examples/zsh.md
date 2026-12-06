# Plugins and a dynamic PATH

**You learn:** how to structure a bigger hook. It downloads several files, and it writes a file
whose content depends on what exists on the machine.

!!! tip "Ready to use"
    Download [`examples/modules/zsh`](https://github.com/roworu/dotmod/tree/main/examples/modules/zsh) into your repo and enable it.

    ```
    curl -fsSL https://github.com/roworu/dotmod/archive/main.tar.gz | tar -xz -C ~/dotfiles/modules --strip-components=3 dotmod-main/examples/modules/zsh
    dotmod --repo ~/dotfiles enable zsh
    ```

```
modules/zsh
├── module.toml
├── .zshrc
└── _hook.py
```

## What goes where

A plain file does not change, so dotmod links it. Content that depends on the machine, or comes from
the network, is made by the hook.

| Made by | What |
|---|---|
| dotmod (symlink) | `~/.zshrc` |
| the hook | `~/.zsh/paths.zsh`, `~/.zsh/plugins.zsh`, `~/.zsh/plugins/*` |

`.zshrc` stays small. It only sources what the hook made:

```sh
--8<-- "examples/modules/zsh/.zshrc"
```

## `module.toml`

```toml
--8<-- "examples/modules/zsh/module.toml"
```

## `_hook.py`

```python
--8<-- "examples/modules/zsh/_hook.py"
```

The hook has three jobs. Each one is a small function.

### 1. Build the PATH from what exists

`write_paths()` checks `PATH_DIRS` and keeps only the folders that exist now. On a mac with brew,
`~/.zsh/paths.zsh` can look like this:

```sh
export PATH="/Users/you/.local/bin:/opt/homebrew/bin:/opt/homebrew/sbin:$PATH"
```

On a machine with none of them, it holds a comment. The shell never gets a PATH entry that points at
nothing.

### 2. Download the plugins

`PLUGIN_LIST` holds a name, a URL, a SHA-256 and the file to source for each plugin. The loop in
`install_plugins()` downloads each one, checks it, and unpacks it into `~/.zsh/plugins/<name>`
without the top folder of the tarball. Then it writes `~/.zsh/plugins.zsh` with one `source` line per
plugin, in the order of the list.

`zsh-syntax-highlighting` is last on purpose. Its docs say to source it after other plugins.

### 3. Undo it in the other order

`uninstall()` removes the plugin folder and the two files. Then it removes `~/.zsh` if it is now
empty. A folder you filled yourself stays.

## Try it

```
dotmod hook zsh check
dotmod apply
exec zsh
```

## The PATH is fixed at install time

The hook looks at the machine once. If you install brew later, the PATH file does not change by
itself. Run the hook again:

```
dotmod apply --force
```

`--force` re-runs every hook, not only this one. Other hooks, such as the [font](fonts.md) or the
[llama build](llama.md), run again too.

## Make it your own

- Add a folder to `PATH_DIRS`. Order matters: the first one wins.
- Add a plugin to `PLUGIN_LIST`. Get its checksum with `curl -fsSL <url> | sha256sum`.
- To always check at shell start instead, put the `if [ -d ... ]` tests in `.zshrc` and drop
  `write_paths()`. You trade a few milliseconds per shell for no stale PATH.
