from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ai_runtime.asr.sherpa import VadConfig, default_models_dir
from ai_runtime.conversation.aggregator import AggregatorConfig
from ai_runtime.conversation.context import ContextConfig
from ai_runtime.conversation.suggestions import SuggestionConfig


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
    # Recognizers loaded as soon as a session starts (others load on first audio).
    preload_sources: tuple[str, ...] = ("remote",)
    aggregator: AggregatorConfig = field(default_factory=AggregatorConfig)
    context: ContextConfig = field(default_factory=ContextConfig)
    # "llm" uses the local LLM when its model is installed, otherwise falls back to truncation.
    summarizer: Literal["llm", "truncate"] = "llm"
    llm_model: str | None = "Qwen3-4B-4bit"
    llm_timeout_s: float = 30.0
    # Reply suggestions need the LLM; with llm_model=None they are disabled silently.
    suggestions: SuggestionConfig = field(default_factory=SuggestionConfig)
    history_db: Path | None = None  # None -> default_history_path()

    def llm_model_path(self) -> Path | None:
        if self.llm_model is None:
            return None
        return self.models_dir / "llm" / self.llm_model
