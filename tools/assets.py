import argparse
import hashlib
import os
import shutil
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(os.getenv("MODEL_DIR", "/models"))
GPU = os.getenv("LLAMA_DEVICE", "cpu") == "cuda"
QWEN = "Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/bb5d59e06d9551d752d08b292a50eb208b07ab1f"
E5 = "intfloat/multilingual-e5-small/resolve/614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx"
HUB = os.getenv("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
SHARDS = [
    "dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db",
    "539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a",
]
ENGINE_BASE = "https://github.com/ggml-org/llama.cpp/releases/download/b13077"


def verified(path, expected):
    if not path.is_file():
        return False
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest() == expected


def download(path, url, start=0, end=None):
    for attempt in range(8):
        length = path.stat().st_size if path.exists() else 0
        offset = start + length
        if end is not None and offset == end:
            return
        last = "" if end is None else end - 1
        try:
            req = Request(url, headers={"Range": f"bytes={offset}-{last}"})
            with urlopen(req, timeout=60) as response:
                if response.status == 206:
                    bounds = response.headers["Content-Range"].split("/")[0]
                    if not bounds.startswith(f"bytes {offset}-") or (
                        end is not None and bounds != f"bytes {offset}-{last}"
                    ):
                        raise ValueError(f"Unexpected range {bounds}")
                    mode = "ab"
                elif end is None:
                    mode = "wb"
                else:
                    raise ValueError("Range request unsupported")
                with path.open(mode) as out:
                    while block := response.read(65536):
                        out.write(block)
            if end is not None and path.stat().st_size != end - start:
                raise OSError("Short response")
            return
        except Exception as error:
            if attempt == 7:
                raise
            print(path.name, type(error).__name__, flush=True)
            time.sleep(min(2**attempt, 30))


def fetch(path, url, expected, size=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if verified(path, expected):
        return
    partial = path.with_suffix(path.suffix + ".part")
    if verified(partial, expected):
        partial.replace(path)
        return
    print("Downloading", path.name, flush=True)
    if size is None:
        download(partial, url)
        parts = []
    else:
        directory = path.parent / "direct"
        directory.mkdir(exist_ok=True)
        chunk = 4_000_000
        parts = []
        with ThreadPoolExecutor(
            max_workers=int(os.getenv("DOWNLOAD_WORKERS", "6"))
        ) as pool:
            jobs = []
            for start in range(0, size, chunk):
                part = directory / f"{path.name}.{start:010d}"
                parts.append(part)
                jobs.append(
                    pool.submit(download, part, url, start, min(start + chunk, size))
                )
            for job in jobs:
                job.result()
        with partial.open("wb") as out:
            for part in parts:
                with part.open("rb") as src:
                    shutil.copyfileobj(src, out)
    if not verified(partial, expected):
        for corrupt in [partial, *parts]:
            corrupt.unlink(missing_ok=True)
        raise ValueError("checksum " + path.name)
    partial.replace(path)
    for part in parts:
        part.unlink()


def prepare(weights_only=False):
    for name, sha, size in [
        (
            "model.onnx",
            "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
            470268510,
        ),
        (
            "tokenizer.json",
            "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
            17082730,
        ),
    ]:
        fetch(ROOT / "e5" / name, f"{HUB}/{E5}/{name}", sha, size)
    for i, (sha, size) in enumerate(
        zip(SHARDS, (3993201344, 689872288), strict=True), 1
    ):
        name = f"qwen2.5-7b-instruct-q4_k_m-0000{i}-of-00002.gguf"
        fetch(ROOT / "beacon" / name, f"{HUB}/{QWEN}/{name}", sha, size)
    if weights_only:
        return
    packages = [
        (
            "llama-b13077-bin-ubuntu-x64",
            "51ed6dd1371e96aaa678a8ed68cb182c30ff3ad26484110b75b21b1defe40033",
        )
    ]
    if GPU:
        packages = [
            (
                "llama-b13077-bin-ubuntu-cuda-12.8-x64",
                "e9433b0e57bccae9555d17a923643f4a0cb71d16ceaccc9c6c7b3aa44b56995a",
            ),
            (
                "cudart-llama-b13077-bin-ubuntu-cuda-12.8-x64",
                "8a0b14a23e983a3407f355e94e05386ae74c903fb5603d98fc72a5491d86e6db",
            ),
        ]
    for name, sha in packages:
        archive = ROOT / "runtime" / name / (name + ".tar.gz")
        fetch(archive, f"{ENGINE_BASE}/{archive.name}", sha)
        with tarfile.open(archive) as tar:
            tar.extractall(ROOT / "runtime" / ("cuda" if GPU else "cpu"), filter="data")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--weights-only", action="store_true")
    prepare(parser.parse_args().weights_only)
