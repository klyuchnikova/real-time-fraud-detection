import json
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np
import onnxruntime as ort

SAMPLE_RATE = 16000
MAX_SAMPLES = 20 * SAMPLE_RATE
inference_lock = Lock()


@lru_cache(maxsize=1)
def load():
    directory = Path("/models/golos")
    with np.load(directory / "frontend.npz") as frontend:
        window = np.pad(frontend["window"], (56, 56))
        filters = frontend["filters"]
    vocabulary = json.loads((directory / "vocab.json").read_text())
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    session = ort.InferenceSession(
        str(directory / "ctc.onnx"), options, providers=["CPUExecutionProvider"]
    )
    return session, vocabulary, window, filters


def transcribe(pcm):
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    if not 1600 <= audio.size <= MAX_SAMPLES:
        raise ValueError("audio_duration")
    if not np.any(audio):
        return ""
    with inference_lock:
        session, vocabulary, window, filters = load()
        audio[1:] -= 0.97 * audio[:-1]
        frames = np.lib.stride_tricks.sliding_window_view(
            np.pad(audio, (256, 256)), 512
        )[::160]
        power = np.abs(np.fft.rfft(frames * window)) ** 2
        mel = np.log(filters @ power.T.astype(np.float32) + 2**-24)
        n = len(audio) // 160
        valid = mel[:, :n]
        mel = (mel - valid.mean(axis=1, keepdims=True)) / (
            valid.std(axis=1, ddof=1, keepdims=True) + 1e-5
        )
        mel[:, n:] = 0
        ids, steps = session.run(
            None, {"mel": mel[None], "length": np.array([n], dtype=np.int64)}
        )
    path = ids[0, : int(steps[0])]
    tokens = path[np.r_[True, path[1:] != path[:-1]]]
    return (
        "".join(vocabulary[i] for i in tokens if i < len(vocabulary))
        .replace("▁", " ")
        .strip()
    )
