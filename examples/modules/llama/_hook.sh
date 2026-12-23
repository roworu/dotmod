REPO=ggml-org/llama.cpp
TAG=""  # empty builds the latest release. Set a tag like b13023 to pin one.
DEST=~/.local/share/llama.cpp

# The gpu of each machine, by profile name (DOTMOD_PROFILE). Metal is on by default on macos, so
# "none" is enough there.
case "$DOTMOD_PROFILE" in
    workstation) GPU=cuda ;;
    desktop) GPU=hip ;;
    *) GPU=none ;;
esac
BINARIES=(llama-server llama-cli)

install() {
    local flags tag work name
    case "$GPU" in
        none) flags=() ;;
        cuda) flags=(-DGGML_CUDA=ON) ;;
        hip)  # rocm builds with its own clang
            flags=(-DGGML_HIP=ON)
            export HIPCXX="$(hipconfig -l)/clang" HIP_PATH="$(hipconfig -R)" ;;
        vulkan) flags=(-DGGML_VULKAN=ON) ;;
        *) echo "unknown gpu '$GPU', use one of none, cuda, hip, vulkan" >&2; return 1 ;;
    esac
    tag=$TAG
    if [ -z "$tag" ]; then
        tag=$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" |
            sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p')
    fi

    work=$(mktemp -d)
    trap "rm -rf '$work'" EXIT
    mkdir "$work/src"
    curl -fsSL "https://github.com/$REPO/archive/refs/tags/$tag.tar.gz" |
        tar -xz -C "$work/src" --strip-components=1
    cmake -S "$work/src" -B "$work/build" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
        -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF "${flags[@]}"
    cmake --build "$work/build" -j "$(getconf _NPROCESSORS_ONLN)" --target "${BINARIES[@]}"
    mkdir -p "$DEST"
    for name in "${BINARIES[@]}"; do
        cp "$work/build/bin/$name" "$DEST/"
    done
}

uninstall() {
    rm -rf "$DEST"
    local dir
    dir=$(dirname "$DEST")
    while [ "$dir" != "$HOME" ] && rmdir "$dir" 2>/dev/null; do
        dir=$(dirname "$dir")
    done
}
