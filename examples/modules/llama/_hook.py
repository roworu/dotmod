import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

REPO = "ggml-org/llama.cpp"
TAG = None  # None builds the latest release. Set a tag like "b13023" to pin one.
DEST = Path.home() / ".local" / "share" / "llama.cpp"

# The gpu of each machine, by profile name (DOTMOD_PROFILE). Metal is on by default on macos, so
# "none" is enough there.
GPU = {"workstation": "cuda", "desktop": "hip"}.get(os.environ.get("DOTMOD_PROFILE", ""), "none")
GPU_FLAGS = {"none": [], "cuda": ["-DGGML_CUDA=ON"], "hip": ["-DGGML_HIP=ON"], "vulkan": ["-DGGML_VULKAN=ON"]}
BINARIES = ["llama-server", "llama-cli"]


def run(cmd: list, env: dict | None = None) -> None:
    subprocess.run([str(c) for c in cmd], check=True, env=env)


def hipconfig(flag: str) -> str:
    return subprocess.run(["hipconfig", flag], check=True, capture_output=True, text=True).stdout.strip()


def latest_tag() -> str:
    with urllib.request.urlopen(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=60) as resp:
        return json.load(resp)["tag_name"]


def install() -> None:
    if GPU not in GPU_FLAGS:
        raise SystemExit(f"unknown gpu {GPU!r}, use one of {', '.join(GPU_FLAGS)}")
    tag = TAG or latest_tag()
    with urllib.request.urlopen(f"https://github.com/{REPO}/archive/refs/tags/{tag}.tar.gz", timeout=60) as resp:
        data = resp.read()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            top = tf.getnames()[0].split("/")[0]  # github drops a leading "v" from the tag here
            tf.extractall(work, filter="data")
        src, build = work / top, work / "build"
        env = None
        if GPU == "hip":  # rocm builds with its own clang
            env = {**os.environ, "HIPCXX": f"{hipconfig('-l')}/clang", "HIP_PATH": hipconfig("-R")}
        run(["cmake", "-S", src, "-B", build, "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF",
             "-DLLAMA_OPENSSL=OFF", "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF", *GPU_FLAGS[GPU]],
            env)
        run(["cmake", "--build", build, "-j", os.cpu_count() or 1, "--target", *BINARIES])
        DEST.mkdir(parents=True, exist_ok=True)
        for name in BINARIES:
            shutil.copy(build / "bin" / name, DEST / name)


def uninstall() -> None:
    shutil.rmtree(DEST, ignore_errors=True)
    parent = DEST.parent
    while parent != Path.home() and parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent
