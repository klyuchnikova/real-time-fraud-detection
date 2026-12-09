import json
import os
from functools import lru_cache

from game.engine import ADVENTURES
from game.store import insert_game
from storage.db import database
from telemetry.events import span


@lru_cache(maxsize=1)
def encoder():
    from pathlib import Path
    from tokenizers import Tokenizer
    from onnxruntime import InferenceSession, SessionOptions

    directory = Path(os.getenv("E5_PATH", "/models/e5"))
    options = SessionOptions()
    options.intra_op_num_threads = 2
    tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
    tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
    tokenizer.enable_truncation(max_length=512)
    return tokenizer, InferenceSession(
        str(directory / "model.onnx"),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )


def embed(texts):
    import numpy as np

    tokenizer, model = encoder()
    batch = tokenizer.encode_batch(texts)
    ids = np.asarray([x.ids for x in batch], dtype=np.int64)
    mask = np.asarray([x.attention_mask for x in batch], dtype=np.int64)
    data = {
        "input_ids": ids,
        "attention_mask": mask,
        "token_type_ids": np.zeros_like(ids),
    }
    hidden = model.run(None, {p.name: data[p.name] for p in model.get_inputs()})[0]
    pooled = (hidden * mask[..., None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
    return (pooled / np.linalg.norm(pooled, axis=1, keepdims=True)).tolist()


def index():
    for game in ADVENTURES.values():
        index_adventure(game)


def index_adventure(game):
    vectors = embed(["passage: " + c["text"] for c in game["chunks"]])
    with database() as c:
        insert_game(c, game)
        for chunk, vector in zip(game["chunks"], vectors, strict=True):
            c.execute(
                "INSERT INTO chunks VALUES (%s,%s,%s,%s,%s,%s,%s::vector) ON CONFLICT DO NOTHING",
                (
                    game["id"],
                    game["version"],
                    chunk["id"],
                    chunk["scene"],
                    chunk["requires"],
                    chunk["text"],
                    json.dumps(vector),
                ),
            )


def search(world, question):
    with span("retrieve_rules"):
        vector = embed(["query: " + question])[0]
        with database() as c:
            c.execute(
                "SELECT chunk_id,body FROM chunks WHERE adventure=%s AND revision=%s AND (scene IS NULL OR scene=%s) "
                "AND requires <@ %s::text[] ORDER BY embedding <=> %s::vector,chunk_id LIMIT 3",
                (
                    world["adventure"],
                    world["revision"],
                    world["state"]["scene"],
                    world["state"]["facts"],
                    json.dumps(vector),
                ),
            )
            return [dict(id=i, text=t) for i, t in c.fetchall()]
