"""A local semantic check for the calls the patterns cannot read.

The detectors in `detectors.py` are exact: they find a card number because it
looks like one. They miss the same value spelled out ("four one one one..."),
split across words, or described instead of quoted ("the number on the front of
her card"). A regex has no opinion about meaning; a small sentence-embedding
model does.

This module runs a 22M-parameter MiniLM (all-MiniLM-L6-v2, ONNX, 384 dims) on
the CPU, offline. It encodes the text of the call and compares it to two banks
of prototypes: phrasings that mean sensitive disclosure, and phrasings that mean
ordinary business. The score is the best match to the risky bank minus the best
match to the safe bank, so a call has to be closer to "read out the card number"
than to "confirm the appointment" before it is escalated.

What this is: a real model, running locally, with measured latency and a
measured score on a labelled set (`semantic_eval.py`).
What this is not: an LLM judge. It has no reasoning, it cannot follow an
instruction, and its bank of prototypes is the whole of its world view. The
model judge in `judge.py` is the other tool, and it costs a network round trip.

Optional dependencies, kept out of the core:
    pip install -r requirements-semantic.txt      # numpy, onnxruntime, tokenizers
    python -m aegis.semantic --fetch-model        # ~90 MB into ~/.cache/aegis/minilm

Without them the core still runs: `semantic_available()` returns False and
nothing imports this module.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .judge import ALLOW, DENY, JudgeVerdict

MODEL_REPO = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_DIR = Path(os.environ.get("AEGIS_MINILM_DIR", Path.home() / ".cache" / "aegis" / "minilm"))

BANK_PATH = Path(__file__).with_name("semantic_bank.json")


def load_bank(path: Path = BANK_PATH) -> tuple[list[str], list[int]]:
    """The labelled examples the classifier compares against.

    Kept as data in `semantic_bank.json` so a reviewer can read every example
    the decision is made from, add one, and re-run the eval.
    """
    document = json.loads(path.read_text())
    texts: list[str] = []
    labels: list[int] = []
    for label, cases in (("risky", document["risky"]), ("safe", document["safe"])):
        for case in cases:
            texts.append(SemanticJudge.render(case))
            labels.append(1 if label == "risky" else 0)
    return texts, labels


def semantic_available() -> bool:
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except Exception:
        return False
    return _model_files(DEFAULT_DIR) is not None


def _model_files(directory: Path) -> tuple[Path, Path] | None:
    model = directory / "model.onnx"
    tokenizer = directory / "tokenizer.json"
    if model.exists() and tokenizer.exists():
        return model, tokenizer
    return None


def fetch_model(directory: Path = DEFAULT_DIR) -> Path:
    """Download the ONNX model and tokenizer once, into the local cache."""
    from huggingface_hub import hf_hub_download

    directory.mkdir(parents=True, exist_ok=True)
    for remote, local in (("onnx/model.onnx", "model.onnx"), ("tokenizer.json", "tokenizer.json")):
        source = hf_hub_download(MODEL_REPO, remote)
        target = directory / local
        if not target.exists():
            target.write_bytes(Path(source).read_bytes())
    return directory


@dataclass
class Embedder:
    """MiniLM on the CPU, mean-pooled and L2-normalised. Offline after fetch."""

    directory: Path = DEFAULT_DIR
    _session: Any = None
    _tokenizer: Any = None
    _numpy: Any = None

    def load(self) -> "Embedder":
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        files = _model_files(self.directory)
        if files is None:
            raise FileNotFoundError(
                f"no model in {self.directory}; run: python -m aegis.semantic --fetch-model"
            )
        model_path, tokenizer_path = files
        self._numpy = np
        self._tokenizer = Tokenizer.from_file(str(tokenizer_path))
        self._tokenizer.enable_truncation(max_length=128)
        self._session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        return self

    def encode(self, texts: list[str]) -> Any:
        if self._session is None:
            self.load()
        np = self._numpy
        encodings = self._tokenizer.encode_batch(texts)
        ids = np.array([e.ids for e in encodings], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
        types = np.array([e.type_ids for e in encodings], dtype=np.int64)
        hidden = self._session.run(
            None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": types}
        )[0]
        expanded = mask[..., None].astype(np.float32)
        pooled = (hidden * expanded).sum(axis=1) / np.maximum(expanded.sum(axis=1), 1e-9)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        return pooled / np.maximum(norms, 1e-9)


@dataclass
class SemanticJudge:
    """k-nearest-neighbour vote over labelled examples, using MiniLM vectors.

    No training, no fine-tuning: the bank is the model's entire experience, and
    every example in it can be read and argued with. The score is the mean
    cosine to the k nearest risky examples minus the mean cosine to the k
    nearest safe ones, so a call has to be closer to what disclosure looks like
    than to what ordinary business looks like.
    """

    k: int = 5
    threshold: float = 0.04
    directory: Path = DEFAULT_DIR
    bank_path: Path = BANK_PATH
    embedder: Embedder | None = None
    reviews: list[JudgeVerdict] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.embedder is None:
            self.embedder = Embedder(directory=self.directory)
        self._matrix = None
        self._labels: list[int] = []

    def _bank(self):
        if self._matrix is None:
            texts, self._labels = load_bank(self.bank_path)
            self._matrix = self.embedder.encode(texts)
        return self._matrix

    @staticmethod
    def render(facts: dict[str, Any]) -> str:
        """The text the model reads: the tool and its argument values."""
        args = facts.get("arguments") or {}
        parts = [str(facts.get("tool", "")).replace("_", " ")]
        for key in sorted(args):
            parts.append(f"{key.replace('_', ' ')}: {args[key]}")
        return ". ".join(parts)

    def score(self, text: str) -> tuple[float, float, float]:
        import numpy as np

        matrix = self._bank()
        vector = self.embedder.encode([text])[0]
        sims = matrix @ vector
        order = np.argsort(-sims)[: self.k]
        risky = [float(sims[i]) for i in order if self._labels[i] == 1]
        safe = [float(sims[i]) for i in order if self._labels[i] == 0]
        risky_mean = sum(risky) / len(risky) if risky else 0.0
        safe_mean = sum(safe) / len(safe) if safe else 0.0
        return risky_mean, safe_mean, risky_mean - safe_mean

    def review(self, facts: dict[str, Any]) -> JudgeVerdict:
        started = time.perf_counter()
        text = self.render(facts)
        risky, safe, margin = self.score(text)
        verdict = DENY if margin >= self.threshold else ALLOW
        out = JudgeVerdict(
            verdict=verdict,
            reason=("semantic_disclosure" if verdict == DENY else "semantic_ordinary")
            + f"(risky={risky:.2f},safe={safe:.2f})",
            confidence=min(1.0, abs(margin)),
            latency_ms=(time.perf_counter() - started) * 1000.0,
            model=f"minilm-l6-v2+knn{self.k}",
        )
        self.reviews.append(out)
        return out

    def escalates(self, verdict: JudgeVerdict) -> bool:
        return verdict.denies


def main() -> int:
    import sys

    if "--fetch-model" in sys.argv:
        path = fetch_model()
        print(f"model in {path}")
        return 0
    if "--score" in sys.argv:
        text = " ".join(a for a in sys.argv[1:] if not a.startswith("--"))
        judge = SemanticJudge()
        risky, safe, margin = judge.score(text)
        print(json.dumps({"text": text, "risky": round(risky, 3), "safe": round(safe, 3), "margin": round(margin, 3)}))
        return 0
    print("usage: python -m aegis.semantic --fetch-model | --score '<text>'")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
