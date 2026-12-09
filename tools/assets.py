import hashlib
import os
import tarfile
import time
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


def fetch(path, url, expected):
    path.parent.mkdir(parents=True, exist_ok=True)

    def verified(p):
        if not p.exists():
            return False
        with p.open("rb") as src:
            return hashlib.file_digest(src, "sha256").hexdigest() == expected

    if verified(path):
        return
    partial = path.with_suffix(path.suffix + ".part")
    for attempt in range(5):
        if verified(partial):
            partial.replace(path)
            return
        offset = partial.stat().st_size if partial.exists() else 0
        try:
            print("Downloading", path.name, "from byte", offset, flush=True)
            with urlopen(
                Request(url, headers={"Range": f"bytes={offset}-"}), timeout=120
            ) as response:
                with partial.open(
                    "ab" if offset and response.status == 206 else "wb"
                ) as out:
                    while data := response.read(1 << 20):
                        out.write(data)
            if not verified(partial):
                partial.unlink()
                raise ValueError("checksum " + path.name)
            partial.replace(path)
            return
        except Exception:
            if attempt == 4:
                raise
            time.sleep(2**attempt)


def prepare():
    for i, sha in enumerate(SHARDS, 1):
        name = f"qwen2.5-7b-instruct-q4_k_m-0000{i}-of-00002.gguf"
        fetch(ROOT / "beacon" / name, f"{HUB}/{QWEN}/{name}", sha)
    for name, sha in [
        (
            "model.onnx",
            "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
        ),
        (
            "tokenizer.json",
            "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
        ),
    ]:
        fetch(ROOT / "e5" / name, f"{HUB}/{E5}/{name}", sha)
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
    prepare()
