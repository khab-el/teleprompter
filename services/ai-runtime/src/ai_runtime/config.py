from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ai_runtime.asr.sherpa import VadConfig, default_models_dir


@dataclass(slots=True)
class RuntimeConfig:
    models_dir: Path = field(default_factory=default_models_dir)
    # ASR model per audio source; None disables recognition for that source.
    remote_asr_model: str | None = "parakeet-tdt-0.6b-v2"
    local_asr_model: str | None = "gigaam-v3-ru"
    remote_language: str = "en"
    local_language: str = "ru"
    asr_threads: int = 2
    partial_interval_ms: int = 1000
    vad: VadConfig = field(default_factory=VadConfig)
    # ~10 s of 200 ms chunks per source before the oldest audio is dropped.
    audio_queue_max_chunks: int = 50
    audio_status_interval_s: float = 1.0
    health_interval_s: float = 5.0
