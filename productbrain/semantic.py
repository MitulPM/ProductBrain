"""Offline learned MiniLM embeddings with a versioned SQLite vector cache."""

import hashlib
import math
import os
import sqlite3
import struct
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from typing import Protocol

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
DIMENSIONS = 384
MODEL_DIR_ENV = "PRODUCTBRAIN_EMBEDDINGS_DIR"
MODEL_FILES = {
    "model.onnx": (90_405_214, "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452"),
    "tokenizer.json": (466_247, "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
}
MODEL_KEY = f"{MODEL_ID}@{MODEL_REVISION}:onnx-fp32-mean-l2-256-v1"
BATCH_SIZE = 24


class SemanticUnavailable(RuntimeError):
    """Expected configuration, model, or index failure safe to expose to clients."""


class Embedder(Protocol):
    model_key: str
    model_id: str
    model_revision: str
    dimensions: int

    def encode(self, values: list[str]) -> list[list[float]]: ...


def _artifact(directory: Path, name: str) -> bytes:
    size, digest = MODEL_FILES[name]
    try:
        with (directory / name).open("rb") as artifact:
            data = artifact.read(size + 1)
    except OSError as error:
        raise SemanticUnavailable(f"The local embedding snapshot is missing {name}.") from error
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise SemanticUnavailable(f"The local embedding snapshot failed the integrity check for {name}.")
    return data


class MiniLM:
    model_key = MODEL_KEY
    model_id = MODEL_ID
    model_revision = MODEL_REVISION
    dimensions = DIMENSIONS

    def __init__(self, directory: Path):
        try:
            import numpy
            import onnxruntime
            from tokenizers import Tokenizer
        except ImportError as error:
            raise SemanticUnavailable("Install the optional semantic dependencies before using learned retrieval.") from error
        model = _artifact(directory, "model.onnx")
        tokenizer = _artifact(directory, "tokenizer.json")
        self.numpy = numpy
        try:
            self.tokenizer = Tokenizer.from_str(tokenizer.decode("utf-8"))
            self.tokenizer.enable_truncation(max_length=256)
            self.tokenizer.enable_padding()
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = 2
            options.inter_op_num_threads = 1
            self.session = onnxruntime.InferenceSession(
                model, options, providers=["CPUExecutionProvider"]
            )
        except Exception as error:
            raise SemanticUnavailable("The local embedding snapshot could not be loaded.") from error

    def encode(self, values: list[str]) -> list[list[float]]:
        try:
            tokens = self.tokenizer.encode_batch(values)
            mask = self.numpy.asarray([item.attention_mask for item in tokens], dtype="int64")
            features = {
                "input_ids": self.numpy.asarray([item.ids for item in tokens], dtype="int64"),
                "attention_mask": mask,
                "token_type_ids": self.numpy.asarray([item.type_ids for item in tokens], dtype="int64"),
            }
            (hidden,) = self.session.run(["last_hidden_state"], features)
            pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
            return pooled.tolist()
        except Exception as error:
            raise SemanticUnavailable("The local model could not encode the embedding batch.") from error


@lru_cache(maxsize=2)
def _load(directory: Path) -> MiniLM:
    return MiniLM(directory)


def configured_embedder() -> Embedder:
    directory = os.environ.get(MODEL_DIR_ENV)
    if not directory:
        raise SemanticUnavailable(f"Set {MODEL_DIR_ENV} to the pinned local embedding snapshot.")
    return _load(Path(directory).expanduser().resolve())


def status():
    """Report availability prerequisites without loading or exposing local paths."""
    directory = os.environ.get(MODEL_DIR_ENV)
    if not directory:
        state = "unconfigured"
    elif all(find_spec(name) for name in ("numpy", "onnxruntime", "tokenizers")) and all(
        (Path(directory).expanduser() / name).is_file() for name in MODEL_FILES
    ):
        state = "configured"
    else:
        state = "unavailable"
    return {"status": state, "configured": state == "configured", "model_id": MODEL_ID,
            "model_revision": MODEL_REVISION, "dimensions": DIMENSIONS, "network_used": False}


def _normalized(vector, dimensions):
    if len(vector) != dimensions:
        raise SemanticUnavailable("Unexpected vector dimensions from the embedding model.")
    norm = math.hypot(*vector)
    if not norm or not math.isfinite(norm):
        raise SemanticUnavailable("The embedding model returned a zero or invalid vector.")
    return tuple(value / norm for value in vector)


def _encode(embedder, values, codec):
    vectors = embedder.encode(values)
    if len(vectors) != len(values):
        raise SemanticUnavailable("The embedding model returned the wrong batch size.")
    # Round both fresh and cached vectors to the same representation.
    return [codec.unpack(codec.pack(*_normalized(vector, embedder.dimensions)))
            for vector in vectors]


def _document(row):
    return "\n".join((row["title"], row["text"], *sorted(row["entities"].values())))


def rank(path, rows, question, embedder=None, *, rebuild=False):
    """Rank eligible rows with exact normalized dot product and fill missing cache entries.

    Rebuild bypasses cached vectors for the supplied eligible scope. The versioned
    cache is derived state and no canonical evidence is modified.
    """
    embedder = embedder if embedder is not None else configured_embedder()
    codec = struct.Struct(f"<{embedder.dimensions}f")
    documents = [(row["version_id"], _document(row)) for row in rows]
    vectors = {}
    misses = []
    try:
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("PRAGMA foreign_keys = ON")
            # Validate migration even on an empty scope.
            connection.execute("SELECT 1 FROM embeddings LIMIT 1")
            for version, document in documents:
                digest = hashlib.sha256(document.encode()).hexdigest()
                cached = None if rebuild else connection.execute(
                    """SELECT vector FROM embeddings WHERE model_key = ? AND version_id = ?
                    AND content_hash = ? AND dimensions = ?""",
                    (embedder.model_key, version, digest, embedder.dimensions),
                ).fetchone()
                if cached and isinstance(cached[0], bytes) and len(cached[0]) == codec.size:
                    vector = codec.unpack(cached[0])
                    if math.isclose(math.hypot(*vector), 1, rel_tol=1e-5):
                        vectors[version] = vector
                        continue
                misses.append((version, document, digest))

            writes = []
            for start in range(0, len(misses), BATCH_SIZE):
                batch = misses[start:start + BATCH_SIZE]
                embeddings = _encode(embedder, [document for _, document, _ in batch], codec)
                computed_at = datetime.now(timezone.utc).isoformat()
                for (version, _, digest), vector in zip(batch, embeddings):
                    vectors[version] = vector
                    writes.append((embedder.model_key, version, embedder.dimensions,
                                   codec.pack(*vector), digest, computed_at))

            (query,) = _encode(embedder, [question], codec)
            connection.executemany(
                """INSERT INTO embeddings (model_key, version_id, dimensions, vector, content_hash, computed_at)
                VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(model_key, version_id) DO UPDATE SET
                dimensions = excluded.dimensions, vector = excluded.vector,
                content_hash = excluded.content_hash, computed_at = excluded.computed_at""",
                writes,
            )
    except sqlite3.OperationalError as error:
        if "no such table: embeddings" in str(error):
            raise SemanticUnavailable("The embedding index requires the explicit SQLite migration.") from error
        raise SemanticUnavailable("The local embedding index is unavailable.") from error
    except sqlite3.DatabaseError as error:
        raise SemanticUnavailable("The local embedding index is unavailable.") from error

    scores = {version: max(-1.0, min(1.0, math.fsum(a * b for a, b in zip(query, vector))))
              for version, vector in vectors.items()}
    return scores, {
        "model_id": embedder.model_id,
        "model_revision": embedder.model_revision,
        "model_key": embedder.model_key,
        "encoder": embedder.model_key,
        "dimensions": embedder.dimensions,
        "cache_hits": len(documents) - len(misses),
        "cache_misses": len(misses),
        "index_status": "snapshot",
        "network_used": False,
    }
