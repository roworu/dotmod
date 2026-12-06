import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

TAG = "b13023"
URL = f"https://github.com/ggml-org/llama.cpp/archive/refs/tags/{TAG}.tar.gz"
SHA256 = "528c750dcc75e5a91e1249e7a3466f31120bb61cefbaa99023fc453cb86fa5bb"
DEST = Path.home() / ".local" / "share" / "llama.cpp"

# DOTMOD_GPU is the `gpu` fact. Metal is on by default on macos, so "none" is enough there.
GPU = os.environ.get("DOTMOD_GPU", "none")
GPU_FLAGS = {"none": [], "cuda": ["-DGGML_CUDA=ON"], "vulkan": ["-DGGML_VULKAN=ON"]}
BINARIES = ["llama-server", "llama-cli"]


def run(cmd: list) -> None:
    subprocess.run([str(c) for c in cmd], check=True)


def install() -> None:
    if GPU not in GPU_FLAGS:
        raise SystemExit(f"unknown gpu fact {GPU!r}, use one of {', '.join(GPU_FLAGS)}")
    with urllib.request.urlopen(URL, timeout=60) as resp:
        data = resp.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit(f"checksum mismatch for {URL}")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            tf.extractall(work, filter="data")
        src, build = work / f"llama.cpp-{TAG}", work / "build"
        run(["cmake", "-S", src, "-B", build, "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF",
             "-DLLAMA_OPENSSL=OFF", "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF", *GPU_FLAGS[GPU]])
        run(["cmake", "--build", build, "-j", os.cpu_count() or 1, "--target", *BINARIES])
        DEST.mkdir(parents=True)
        for name in BINARIES:
            shutil.copy(build / "bin" / name, DEST / name)


def uninstall() -> None:
    shutil.rmtree(DEST, ignore_errors=True)
    parent = DEST.parent
    while parent != Path.home() and parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent
