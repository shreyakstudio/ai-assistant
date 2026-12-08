"""
Local text embeddings with FastEmbed.

An embedding is a list of 384 numbers that represents the meaning of a
text. Texts with similar meaning get similar numbers, so we can find
policy text related to a customer's message even when they use
different words.

The model (BAAI/bge-small-en-v1.5) runs on the local CPU. It is
downloaded once (about 65 MB) into the .fastembed_cache folder and then
works offline. No paid embedding service is used.
"""

import logging
import os
import threading
import time
from pathlib import Path

from models import EMBEDDING_DIMENSIONS

logger = logging.getLogger(__name__)

MODEL_NAME = "BAAI/bge-small-en-v1.5"

# EMBEDDING_CACHE_DIR can point to a persistent disk on a hosting
# platform, so the model is not downloaded again after every restart
CACHE_DIR = Path(
    os.getenv("EMBEDDING_CACHE_DIR")
    or Path(__file__).resolve().parent.parent / ".fastembed_cache"
)

# After a failed load, wait this long before trying (and possibly
# downloading) again, instead of retrying on every request
LOAD_RETRY_SECONDS = 60.0

# The model is loaded once per process (at startup by warm_up(), or on
# first use) and then kept in memory
_model = None
_last_failure = None
_load_lock = threading.Lock()
_clock = time.monotonic


class EmbeddingUnavailableError(Exception):
    """The embedding model could not be loaded or used."""


def _load_model():
    from fastembed import TextEmbedding

    return TextEmbedding(MODEL_NAME, cache_dir=str(CACHE_DIR))


def get_model():
    global _model, _last_failure

    if _model is not None:
        return _model

    # Only one thread loads the model; the others wait and reuse it
    with _load_lock:
        if _model is not None:
            return _model

        if (_last_failure is not None
                and _clock() - _last_failure < LOAD_RETRY_SECONDS):
            raise EmbeddingUnavailableError(
                f"The embedding model {MODEL_NAME} is not available."
            )

        try:
            _model = _load_model()
            _last_failure = None
        except Exception as error:
            _last_failure = _clock()
            logger.error("Could not load the embedding model: %s",
                         type(error).__name__)
            raise EmbeddingUnavailableError(
                f"Could not load the embedding model {MODEL_NAME}."
            ) from error

    return _model


def warm_up():
    """Load the model at startup. Failures are logged, never raised."""

    try:
        get_model()
        logger.info("Embedding model loaded.")
    except EmbeddingUnavailableError:
        logger.warning("Embedding model not loaded at startup; policy "
                       "lookup will be unavailable until it loads.")


def _to_list(vector) -> list[float]:
    values = [float(value) for value in vector]

    if len(values) != EMBEDDING_DIMENSIONS:
        raise EmbeddingUnavailableError(
            f"Expected {EMBEDDING_DIMENSIONS} dimensions, got {len(values)}."
        )

    return values


def embed_documents(texts: list[str]) -> list[list[float]]:
    """Embed policy text chunks (used when storing documents)."""

    try:
        return [_to_list(vector) for vector in get_model().embed(texts)]
    except EmbeddingUnavailableError:
        raise
    except Exception as error:
        raise EmbeddingUnavailableError("Embedding failed.") from error


def embed_query(text: str) -> list[float]:
    """
    Embed a customer's message (used when searching).

    query_embed() adds the search instruction that the BGE model
    expects for questions, which improves retrieval.
    """

    try:
        return _to_list(next(iter(get_model().query_embed(text))))
    except EmbeddingUnavailableError:
        raise
    except Exception as error:
        raise EmbeddingUnavailableError("Embedding failed.") from error
