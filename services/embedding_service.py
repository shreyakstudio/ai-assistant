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

from pathlib import Path

from models import EMBEDDING_DIMENSIONS


MODEL_NAME = "BAAI/bge-small-en-v1.5"

CACHE_DIR = Path(__file__).resolve().parent.parent / ".fastembed_cache"

# The model is loaded the first time it is needed, not at import time
_model = None


class EmbeddingUnavailableError(Exception):
    """The embedding model could not be loaded or used."""


def get_model():
    global _model

    if _model is None:
        try:
            from fastembed import TextEmbedding

            _model = TextEmbedding(MODEL_NAME, cache_dir=str(CACHE_DIR))
        except Exception as error:
            raise EmbeddingUnavailableError(
                f"Could not load the embedding model {MODEL_NAME}."
            ) from error

    return _model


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
