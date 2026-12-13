import json
import os
import re
from functools import lru_cache
from pathlib import Path

from game.language import normalized
from game.engine import ADVENTURES
from game.store import insert_game
from storage.db import database
from telemetry.events import span


@lru_cache(maxsize=1)
def encoder():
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


@lru_cache(maxsize=1)
def room_objects():
    return json.loads(Path(__file__).with_name("backrooms_objects.json").read_text())


@lru_cache(maxsize=1)
def morphology():
    from pymorphy3 import MorphAnalyzer

    return MorphAnalyzer()


@lru_cache(maxsize=8192)
def noun(word):
    form = morphology().parse(word)[0]
    return form.normal_form if form.tag.POS == "NOUN" else None


def nouns(text):
    return {
        lemma
        for word in re.findall(r"[а-яa-z]+", normalized(text))
        if (lemma := noun(word))
    }


PERSONAL = frozenset(
    "саша курьер рука ладонь палец костяшка локоть плечо нога колено носок ладошка кулак "
    "кожа ухо нос щека спина лицо запястье ступня глаз голова взгляд вес слух "
    "звук запах ощупь прикосновение шаг цыпочки сила сторона место расстояние край".split()
)


def missing_objects(text, evidence):
    return nouns(text) - PERSONAL - nouns(" ".join(evidence))


def scene_objects(room, surfaces, inventory, hits):
    sources = {hit["id"]: hit["text"] for hit in hits}
    objects = {
        name: f"{name.capitalize()} — {detail}." for name, detail in surfaces.items()
    }
    objects.update(dict.fromkeys(inventory, "У героя с собой."))
    attempts = {}
    relevant = []
    for name, card in room_objects().get(room, {}).items():
        retrieved = sources.get(f"obj_{room}_{name}")
        if retrieved:
            relevant.append(retrieved)
        for target in card["targets"]:
            objects[target] = " ".join(
                filter(None, (objects.get(target), retrieved or card["text"]))
            )
        for attempt in card.get("attempts", []):
            attempts[attempt["label"]] = attempt
    return objects, attempts, relevant


def index_adventure(game):
    chunks = list(game["chunks"])
    if game["id"] == "backrooms" and game["version"] >= 5:
        chunks.extend(
            dict(
                id=f"obj_{room}_{name}",
                scene=room,
                requires=[],
                text=card["text"],
            )
            for room, entries in room_objects().items()
            for name, card in entries.items()
        )
    vectors = embed(["passage: " + c["text"] for c in chunks])
    with database() as c:
        insert_game(c, game)
        for chunk, vector in zip(chunks, vectors, strict=True):
            c.execute(
                "INSERT INTO chunks VALUES (%s,%s,%s,%s,%s,%s,%s::vector) "
                "ON CONFLICT (adventure,revision,chunk_id) DO UPDATE SET body=EXCLUDED.body, embedding=EXCLUDED.embedding",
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
