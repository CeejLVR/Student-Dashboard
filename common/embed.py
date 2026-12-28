"""Embeddings through a local Ollama server. Uses only the standard library.

Search works without this: when Ollama is not running, the keyword index is used.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

import numpy as np


class EmbedError(RuntimeError):
    pass


class OllamaEmbedder:
    def __init__(self, model: str, url: str = "http://localhost:11434", timeout: float = 120):
        self.model = model
        self.url = url.rstrip("/")
        self.timeout = timeout

    @classmethod
    def from_config(cls, cfg: dict) -> "OllamaEmbedder":
        m = cfg["models"]
        return cls(m["embedding"], m.get("ollama_url", "http://localhost:11434"), m.get("ollama_timeout_s", 120))

    def _request(self, path: str, payload: dict | None = None, timeout: float | None = None) -> dict:
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(self.url + path, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
            return json.loads(resp.read())

    def status(self) -> tuple[bool, str]:
        """(ready, message). Ready means the server answers and the model is pulled."""
        try:
            tags = self._request("/api/tags", timeout=2)
        except (urllib.error.URLError, OSError, ValueError) as e:
            return False, f"Ollama not reachable at {self.url} ({e.__class__.__name__})"
        names = {m.get("name", "") for m in tags.get("models", [])}
        if self.model in names or f"{self.model}:latest" in names:
            return True, f"Ollama ready with {self.model}"
        return False, f"Ollama is running but '{self.model}' is not pulled. Run: ollama pull {self.model}"

    def available(self) -> bool:
        return self.status()[0]

    def embed(self, texts: list[str]) -> np.ndarray:
        """Return an (n, dim) float32 array of L2-normalised vectors."""
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        try:
            out = self._request("/api/embed", {"model": self.model, "input": texts})
            vecs = out["embeddings"]
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise EmbedError(f"Ollama embed failed: HTTP {e.code}") from e
            # Older Ollama versions only have the single-text endpoint.
            vecs = [self._request("/api/embeddings", {"model": self.model, "prompt": t})["embedding"] for t in texts]
        except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
            raise EmbedError(f"Ollama embed failed: {e}") from e
        return normalise(np.asarray(vecs, dtype=np.float32))


def normalise(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (m / norms).astype(np.float32)


def to_blob(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)
