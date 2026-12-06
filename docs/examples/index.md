# Examples

Each example is a working module that teaches one thing. The code on each page is the real file from
the [`examples/`](https://github.com/roworu/dotmod/tree/main/examples) folder of the dotmod repo.
Download a module into your own repo, enable it and change it. For example, `tmux`:

```
curl -fsSL https://github.com/roworu/dotmod/archive/main.tar.gz | tar -xz -C ~/dotfiles/modules --strip-components=3 dotmod-main/examples/modules/tmux
dotmod --repo ~/dotfiles enable tmux
```

Read them in this order, from easy to complex. Each one builds on the one before.

| Example | You learn |
|---|---|
| [1. Link your first files](link.md) | a module mirrors `$HOME`, and dotmod links it |
| [2. One git config for every os](git.md) | `_linux/`, `_macos/` and `_windows/` parts |
| [3. Encrypt part or all of a file](ssh.md) | `{{KEY}}` placeholders, `.age` files, `dotmod secrets` |
| [4. Download a font](fonts.md) | your first hook: install, uninstall, a checksum, `network = true` |
| [5. Build llama.cpp for your gpu](llama.md) | facts, parts chosen by a fact, a hook that reads a fact |
| [6. Plugins and a dynamic PATH](zsh.md) | a bigger hook: several downloads, files made from what exists |
| [7. Machines and profiles](profiles.md) | which modules and facts each machine gets |

For every key and rule, see the [reference](../modules.md).
