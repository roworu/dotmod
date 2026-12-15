# Install

=== "linux"

    ```
    curl -fsSL --create-dirs https://github.com/roworu/dotmod/releases/latest/download/dotmod-linux-x86_64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
    ```

=== "macos"

    ```
    curl -fsSL --create-dirs https://github.com/roworu/dotmod/releases/latest/download/dotmod-macos-arm64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
    ```

Run it again to update. `age` is bundled (set `DOTMOD_AGE` to use your own, >= 1.3.0). Hooks need
`python3` >= 3.11 on `PATH`.
