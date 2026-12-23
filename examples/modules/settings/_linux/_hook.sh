# A hook in _linux/ runs only on linux. DOTMOD_MODULE_DIR is its folder, so _data/ is one up.
# A change in _data/ runs install() again.
DATA="$DOTMOD_MODULE_DIR/../_data/gnome.txt"

install() {
    local schema key value
    grep -v '^#' "$DATA" | while read -r schema key value; do
        [ -n "$schema" ] || continue
        gsettings set "$schema" "$key" "$value"
    done
}

uninstall() {
    local schema key value
    grep -v '^#' "$DATA" | while read -r schema key value; do
        [ -n "$schema" ] || continue
        gsettings reset "$schema" "$key" || true
    done
}
