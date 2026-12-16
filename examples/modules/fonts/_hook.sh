# The same hook in bash: _hook.sh with an install and an optional uninstall function.
# dotmod runs it with bash under `set -e`, so any failing command fails the hook.
# If a module has both _hook.py and _hook.sh, _hook.py wins: keep the one you like.

# Pin the exact release and its checksum, so the file cannot change without you knowing.
URL=https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip
SHA256=6f6376c6ed2960ea8a963cd7387ec9d76e3f629125bc33d1fdcd7eb7012f7bbf

# Each os keeps user fonts in a different folder.
if [ "$(uname)" = Darwin ]; then FONTS=~/Library/Fonts; else FONTS=~/.local/share/fonts; fi
# Use our own subfolder, so uninstall can delete it without touching your other fonts.
DEST=$FONTS/JetBrainsMono

sha256() {
    if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1
}

install() {
    # Download into a temp folder, removed when the hook ends.
    local tmp
    tmp=$(mktemp -d)
    trap "rm -rf '$tmp'" EXIT
    curl -fsSL "$URL" -o "$tmp/font.zip"

    # Stop before writing anything if the file is not the one we expect.
    if [ "$(sha256 "$tmp/font.zip")" != "$SHA256" ]; then
        echo "checksum mismatch for $URL" >&2
        return 1
    fi

    # Make the folder, then copy the .ttf files out of the zip (-j drops their folders).
    mkdir -p "$DEST"
    unzip -joq "$tmp/font.zip" 'fonts/ttf/*.ttf' -d "$DEST"
}

uninstall() {
    # Delete our folder with every font in it. rm -rf is fine if it is already gone.
    rm -rf "$DEST"

    # Remove the folders above ours that install may have created, while they are empty.
    local dir=$FONTS
    while [ "$dir" != "$HOME" ] && rmdir "$dir" 2>/dev/null; do
        dir=$(dirname "$dir")
    done
}
