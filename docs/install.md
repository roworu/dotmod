# Install

=== "linux"

    ```
    curl -fsSL --create-dirs https://github.com/roworu/dotmod/releases/latest/download/dotmod-linux-x86_64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
    ```

=== "macos"

    ```
    curl -fsSL --create-dirs https://github.com/roworu/dotmod/releases/latest/download/dotmod-macos-arm64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
    ```

Run the same command again to update. Check the result with `dotmod --version`.

## age

`age` is bundled in the binary. To use your own, set `DOTMOD_AGE=/path/to/age`. It must be >= 1.3.0,
and dotmod looks for `age-keygen` next to it.

## Sandbox

Sandboxed hooks also need `bwrap` (linux). To check, run `dotmod doctor` inside a repo. Without
`bwrap`, hooks run with the [tracing fallback](hooks.md).
