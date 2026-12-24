"""Centralized lazy loading for ML models used across Stepwise."""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from pathlib import Path

from stepwise.config import settings

log = logging.getLogger(__name__)

_whisper_model = None
_text_encoder = None
_clip_encoder = None
_cross_encoder = None

# Held while loading a query-time model, so a query that arrives during the
# start-up warm-up waits for that load instead of starting a second one.
_query_model_lock = threading.Lock()
_threads_set = False

CPU_MAX = Path("/sys/fs/cgroup/cpu.max")  # cgroup v2: "<quota> <period>" or "max <period>"


def cpu_threads(cpu_max: str | None, cpus_visible: int) -> int:
    """How many threads fit the CPUs this process may use.

    A container's CPU limit is a quota (cpu.max), which os.cpu_count() and
    PyTorch don't see: in a 1-CPU container on a 6-core machine they start
    6 threads, and the current re-ranker ran 4 times slower (docs/evaluation.md).
    """
    threads = cpus_visible
    if cpu_max:
        quota, _, period = cpu_max.strip().partition(" ")
        if quota != "max" and period:
            threads = min(threads, math.ceil(int(quota) / int(period)))
    return max(1, threads)


def _set_torch_threads() -> None:
    """Size PyTorch's thread pool to the CPU limit, unless OMP_NUM_THREADS says otherwise."""
    global _threads_set
    if _threads_set:
        return
    _threads_set = True
    if os.environ.get("OMP_NUM_THREADS"):
        return
    import torch

    try:
        cpu_max = CPU_MAX.read_text()
    except OSError:
        cpu_max = None  # not Linux, or no cgroup v2: no quota to respect
    visible = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    threads = cpu_threads(cpu_max, visible or 1)
    if threads != torch.get_num_threads():
        log.info("Using %d PyTorch threads for the CPU limit", threads)
        torch.set_num_threads(threads)


def get_whisper_model():
    """Shared Whisper model for YouTube and Drive transcription."""
    global _whisper_model
    if _whisper_model is None:
        import whisper

        log.info("Loading Whisper model (base)…")
        _whisper_model = whisper.load_model("base")
        log.info("Whisper model ready")
    return _whisper_model


def get_text_encoder():
    """Sentence-transformer for step text embeddings and ingest-time dedup."""
    global _text_encoder
    if _text_encoder is None:
        with _query_model_lock:
            if _text_encoder is None:
                from sentence_transformers import SentenceTransformer

                _set_torch_threads()
                log.info("Loading text encoder %s…", settings.embedding_model)
                _text_encoder = SentenceTransformer(settings.embedding_model)
                log.info("Text encoder ready")
    return _text_encoder


def get_clip_encoder():
    """CLIP encoder for screenshot embeddings at index time."""
    global _clip_encoder
    if _clip_encoder is None:
        from sentence_transformers import SentenceTransformer

        log.info("Loading CLIP encoder (clip-ViT-B-32)…")
        _clip_encoder = SentenceTransformer("clip-ViT-B-32")
        log.info("CLIP encoder ready")
    return _clip_encoder


def get_cross_encoder():
    """Cross-encoder for query-time re-ranking."""
    global _cross_encoder
    if _cross_encoder is None:
        with _query_model_lock:
            if _cross_encoder is None:
                from sentence_transformers import CrossEncoder

                _set_torch_threads()
                log.info("Loading cross-encoder…")
                _cross_encoder = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
                log.info("Cross-encoder ready")
    return _cross_encoder


def warm_query_models() -> None:
    """Load the two models every query uses, so the first query isn't slow.

    Run in a background thread at API start-up. On failure the models load on
    the first query instead, as they did before.
    """
    start = time.monotonic()
    try:
        get_text_encoder()
        get_cross_encoder()
    except Exception:
        log.exception("Could not preload the query models; the first query will load them")
        return
    log.info("Query models loaded in %.1fs", time.monotonic() - start)
