# A hook in _macos/ runs only on macos. DOTMOD_MODULE_DIR is its folder, so _data/ is one up.
# A change in _data/ runs install() again.
DATA="$DOTMOD_MODULE_DIR/../_data/macos.txt"

install() {
    local domain key value
    grep -v '^#' "$DATA" | while read -r domain key value; do
        [ -n "$domain" ] || continue
        defaults write "$domain" "$key" $value  # unquoted: "-bool true" is two words
    done
    echo "log out, or run \`killall Dock Finder\`, to see the new settings" >> "$DOTMOD_NOTES"
}

uninstall() {
    local domain key value
    grep -v '^#' "$DATA" | while read -r domain key value; do
        [ -n "$domain" ] || continue
        defaults delete "$domain" "$key" || true
    done
}
