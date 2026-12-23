ZSH_DIR=~/.zsh
PLUGINS=$ZSH_DIR/plugins
PATHS_FILE=$ZSH_DIR/paths.zsh
PLUGINS_FILE=$ZSH_DIR/plugins.zsh

# Put on PATH, in this order, but only the ones that exist when the hook runs.
PATH_DIRS=(
    ~/.local/bin
    /opt/homebrew/bin  # brew on apple silicon
    /opt/homebrew/sbin
    /home/linuxbrew/.linuxbrew/bin  # brew on linux
)

# "name url sha256 file-to-source". zsh-syntax-highlighting must be sourced last.
PLUGIN_LIST=(
    "zsh-autosuggestions https://github.com/zsh-users/zsh-autosuggestions/archive/refs/tags/v0.7.1.tar.gz 0df7affff21cd87ed298e6a3970ed08a1dd66a6efa676454ee5b091ad503badf zsh-autosuggestions.zsh"
    "zsh-syntax-highlighting https://github.com/zsh-users/zsh-syntax-highlighting/archive/refs/tags/0.8.0.tar.gz 5981c19ebaab027e356fe1ee5284f7a021b89d4405cc53dc84b476c3aee9cc32 zsh-syntax-highlighting.zsh"
)

sha256() {
    if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1
}

# fetch URL SHA256 DEST: download a github tarball, check it, extract it without its top folder.
fetch() {
    curl -fsSL "$1" -o "$TMP/plugin.tar.gz"
    if [ "$(sha256 "$TMP/plugin.tar.gz")" != "$2" ]; then
        echo "checksum mismatch for $1" >&2
        return 1
    fi
    mkdir -p "$3"
    tar -xzf "$TMP/plugin.tar.gz" -C "$3" --strip-components=1
}

write_paths() {
    local dirs=() dir
    for dir in "${PATH_DIRS[@]}"; do
        if [ -d "$dir" ]; then dirs+=("$dir"); fi
    done
    if [ ${#dirs[@]} -gt 0 ]; then
        local IFS=:
        echo "export PATH=\"${dirs[*]}:\$PATH\"" > "$PATHS_FILE"
    else
        echo "# no extra PATH entries" > "$PATHS_FILE"
    fi
}

install_plugins() {
    local plugin name url sha256 entry lines=""
    for plugin in "${PLUGIN_LIST[@]}"; do
        read -r name url sha256 entry <<< "$plugin"
        fetch "$url" "$sha256" "$PLUGINS/$name"
        lines+="source \"\$HOME/.zsh/plugins/$name/$entry\""$'\n'
    done
    printf %s "$lines" > "$PLUGINS_FILE"
}

install() {
    TMP=$(mktemp -d)
    trap "rm -rf '$TMP'" EXIT
    mkdir -p "$ZSH_DIR"
    write_paths
    install_plugins
    # Hook output is hidden on a terminal. A line in $DOTMOD_NOTES is shown at the end of apply.
    if [[ "$SHELL" != */zsh ]]; then
        echo "zsh is not your login shell: run \`chsh -s \$(command -v zsh)\`" >> "$DOTMOD_NOTES"
    fi
}

uninstall() {
    rm -f "$PLUGINS_FILE" "$PATHS_FILE"
    rm -rf "$PLUGINS"
    rmdir "$ZSH_DIR" 2>/dev/null || true
}
