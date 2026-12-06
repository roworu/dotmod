# Download a font

**You learn:** how a hook works (your first one), how to download a file safely, and why a module needs
`network = true`.

!!! tip "Ready to use"
    Download [`examples/modules/fonts`](https://github.com/roworu/dotmod/tree/main/examples/modules/fonts) into your repo and enable it.

    ```
    curl -fsSL https://github.com/roworu/dotmod/archive/main.tar.gz | tar -xz -C ~/dotfiles/modules --strip-components=3 dotmod-main/examples/modules/fonts
    dotmod --repo ~/dotfiles enable fonts
    ```

A font is not a file in your repo. It lives on a release page, and a hook can fetch it. The module
has two files and nothing to link:

```
modules/fonts
├── module.toml
└── _hook.py
```

## `module.toml`

```toml
--8<-- "examples/modules/fonts/module.toml"
```

- `network = true` lets the hook use the network. Without it, the sandbox has none, and the download
  fails.
- `platforms` skips the module on windows, with a note.

## `_hook.py`

```python
--8<-- "examples/modules/fonts/_hook.py"
```

A hook is two plain functions: `install()` makes the change, and `uninstall()` undoes exactly that.
The comments in the file explain each step.

1. `install()` downloads the zip and checks its SHA-256. If the checksum differs, it stops and writes
   nothing.
2. It unpacks the `.ttf` files into `~/.local/share/fonts/JetBrainsMono` (`~/Library/Fonts` on
   macos).
3. `uninstall()` deletes that folder. Then it removes the parent folders that `install()` may have
   made, but only while they are empty and never above `$HOME`.

dotmod checks that `uninstall()` removes every path `install()` made. A path left behind is reported
as a `leftover`. See [hooks](../hooks.md).

## Try it

```
dotmod hook fonts check
```

`check` runs `install()` then `uninstall()` over an empty temporary home. It downloads the zip for
real. The home must end up empty.

Then apply it:

```
dotmod apply
```

A second `apply` does not download again. dotmod re-runs a hook only when its source or facts change.

## Upgrade the font

Edit `URL` and `SHA256` in `_hook.py`. The source changed, so the next `apply` runs the old
`uninstall()` and then the new `install()`.

To get the new checksum:

```
curl -fsSL <new url> | sha256sum
```

## Make it your own

- Change `URL`, `SHA256` and the `fonts/ttf/` filter to match another font's zip.
- A module runs one hook. For a second font, make a second module, or loop over a list of fonts in
  one hook. The [zsh example](zsh.md) shows a list.

## Next

A hook that uses a [fact](llama.md) can behave differently on each machine.
