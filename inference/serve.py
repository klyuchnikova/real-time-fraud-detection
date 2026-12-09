import os
from pathlib import Path

device = os.getenv("LLAMA_DEVICE", "cpu")
runtime = Path("/models/runtime") / device
exe = next(runtime.rglob("llama-server"))
os.environ["LD_LIBRARY_PATH"] = ":".join(
    sorted({str(p.parent) for p in runtime.rglob("*.so*")})
)
model = next(Path("/models/beacon").glob("*00001-of-00002.gguf"))
os.execv(
    exe,
    [
        str(exe),
        "-m",
        str(model),
        "--host",
        "0.0.0.0",
        "--port",
        "8080",
        "-c",
        "4096",
        "-np",
        "1",
        "-ngl",
        "all" if device == "cuda" else "0",
        "-fa",
        "on",
        "--cache-ram",
        "0",
    ],
)
