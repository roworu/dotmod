BIN=~/.local/bin

install() {
    # every_apply in module.toml runs this on each apply, so it must be quick when there is nothing new.
    if [ -x "$BIN/uv" ]; then
        "$BIN/uv" self update
        return
    fi
    # UV_NO_MODIFY_PATH keeps the installer out of your shell files: zsh puts ~/.local/bin on PATH.
    curl -LsSf https://astral.sh/uv/install.sh | UV_NO_MODIFY_PATH=1 sh
}

uninstall() {
    if [ -x "$BIN/uv" ]; then
        "$BIN/uv" cache clean || true
    fi
    rm -f "$BIN/uv" "$BIN/uvx"
    rm -rf ~/.local/share/uv
}
