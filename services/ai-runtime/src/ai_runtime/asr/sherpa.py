"""sherpa-onnx based VAD + ASR implementations."""

from __future__ import annotations

import asyncio
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np

from ai_runtime.asr.base import SampleClock, TranscriptEvent
from ai_runtime.contracts.audio_frame import CANONICAL_SAMPLE_RATE, AudioChunk
from ai_runtime.diagnostics.metrics import Metrics

ModelKind = Literal["offline_transducer", "offline_nemo_transducer", "offline_moonshine_v2", "online_transducer"]


def default_models_dir() -> Path:
    env = os.environ.get("TELEPROMPTER_MODELS_DIR")
    if env:
        return Path(env)
    return Path.home() / "Library/Application Support/AITeleprompter/models"


@dataclass(frozen=True, slots=True)
class AsrModelSpec:
    name: str
    directory: str
    kind: ModelKind
    files: dict[str, str]
    languages: tuple[str, ...]
    extra: dict[str, Any] = field(default_factory=dict)

    def path(self, models_dir: Path) -> Path:
        return models_dir / "asr" / self.directory

    def missing_files(self, models_dir: Path) -> list[str]:
        root = self.path(models_dir)
        return [f for f in self.files.values() if not (root / f).is_file()]


_GIGAAM = {
    "encoder": "encoder.int8.onnx",
    "decoder": "decoder.onnx",
    "joiner": "joiner.onnx",
    "tokens": "tokens.txt",
}

_NEMO_INT8 = {
    "encoder": "encoder.int8.onnx",
    "decoder": "decoder.int8.onnx",
    "joiner": "joiner.int8.onnx",
    "tokens": "tokens.txt",
}

ASR_MODELS: dict[str, AsrModelSpec] = {
    spec.name: spec
    for spec in [
        AsrModelSpec(
            name="zipformer-en-streaming",
            directory="sherpa-onnx-streaming-zipformer-en-2023-06-26",
            kind="online_transducer",
            files={
                "encoder": "encoder-epoch-99-avg-1-chunk-16-left-128.int8.onnx",
                "decoder": "decoder-epoch-99-avg-1-chunk-16-left-128.onnx",
                "joiner": "joiner-epoch-99-avg-1-chunk-16-left-128.int8.onnx",
                "tokens": "tokens.txt",
            },
            languages=("en",),
        ),
        AsrModelSpec(
            name="parakeet-tdt-0.6b-v2",
            directory="sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8",
            kind="offline_nemo_transducer",
            files=_NEMO_INT8,
            languages=("en",),
        ),
        AsrModelSpec(
            name="parakeet-tdt-0.6b-v3",
            directory="sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
            kind="offline_nemo_transducer",
            files=_NEMO_INT8,
            languages=("en", "ru"),
        ),
        AsrModelSpec(
            name="moonshine-base-en",
            directory="sherpa-onnx-moonshine-base-en-quantized-2026-02-27",
            kind="offline_moonshine_v2",
            files={
                "encoder": "encoder_model.ort",
                "decoder": "decoder_model_merged.ort",
                "tokens": "tokens.txt",
            },
            languages=("en",),
        ),
        AsrModelSpec(
            name="gigaam-v3-ru",
            directory="sherpa-onnx-nemo-transducer-punct-giga-am-v3-russian-2025-12-16",
            kind="offline_nemo_transducer",
            files=_GIGAAM,
            languages=("ru",),
        ),
        AsrModelSpec(
            name="gigaam-v4-ru-en",
            directory="sherpa-onnx-nemo-transducer-punct-giga-am-v4-ru-en-2026-11-28",
            kind="offline_nemo_transducer",
            files=_GIGAAM,
            languages=("ru", "en"),
        ),
        AsrModelSpec(
            name="zipformer-ru-streaming-small",
            directory="sherpa-onnx-streaming-zipformer-small-ru-vosk-2025-08-16",
            kind="online_transducer",
            files={
                "encoder": "encoder.onnx",
                "decoder": "decoder.onnx",
                "joiner": "joiner.onnx",
                "tokens": "tokens.txt",
            },
            languages=("ru",),
        ),
    ]
}


class ModelNotFoundError(FileNotFoundError):
    pass


def _resolve(spec: AsrModelSpec, models_dir: Path) -> dict[str, str]:
    missing = spec.missing_files(models_dir)
    if missing:
        raise ModelNotFoundError(f"ASR model '{spec.name}' is missing files: {', '.join(missing)}")
    root = spec.path(models_dir)
    return {k: str(root / v) for k, v in spec.files.items()}


def create_offline_recognizer(spec: AsrModelSpec, models_dir: Path, num_threads: int = 2) -> Any:
    import sherpa_onnx

    f = _resolve(spec, models_dir)
    if spec.kind in ("offline_transducer", "offline_nemo_transducer"):
        return sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=f["encoder"],
            decoder=f["decoder"],
            joiner=f["joiner"],
            tokens=f["tokens"],
            num_threads=num_threads,
            model_type="nemo_transducer" if spec.kind == "offline_nemo_transducer" else "transducer",
        )
    if spec.kind == "offline_moonshine_v2":
        return sherpa_onnx.OfflineRecognizer.from_moonshine_v2(
            encoder=f["encoder"], decoder=f["decoder"], tokens=f["tokens"], num_threads=num_threads
        )
    raise ValueError(f"{spec.name} is not an offline model")


def create_online_recognizer(spec: AsrModelSpec, models_dir: Path, num_threads: int = 2) -> Any:
    import sherpa_onnx

    if spec.kind != "online_transducer":
        raise ValueError(f"{spec.name} is not a streaming model")
    f = _resolve(spec, models_dir)
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=f["tokens"],
        encoder=f["encoder"],
        decoder=f["decoder"],
        joiner=f["joiner"],
        num_threads=num_threads,
        enable_endpoint_detection=True,
        rule1_min_trailing_silence=2.0,
        rule2_min_trailing_silence=0.8,
        rule3_min_utterance_length=20.0,
    )


@dataclass(slots=True)
class VadConfig:
    threshold: float = 0.5
    min_silence_ms: int = 600
    min_speech_ms: int = 250
    max_speech_s: float = 20.0
    window_size: int = 512


def create_vad(models_dir: Path, config: VadConfig) -> Any:
    import sherpa_onnx

    model = models_dir / "vad" / "silero_vad.onnx"
    if not model.is_file():
        raise ModelNotFoundError(f"Silero VAD model not found at {model}")
    vad_config = sherpa_onnx.VadModelConfig(
        silero_vad=sherpa_onnx.SileroVadModelConfig(
            model=str(model),
            threshold=config.threshold,
            min_silence_duration=config.min_silence_ms / 1000,
            min_speech_duration=config.min_speech_ms / 1000,
            window_size=config.window_size,
            max_speech_duration=config.max_speech_s,
        ),
        sample_rate=CANONICAL_SAMPLE_RATE,
        num_threads=1,
    )
    return sherpa_onnx.VoiceActivityDetector(vad_config, buffer_size_in_seconds=60)


def _to_float32(chunk: AudioChunk) -> np.ndarray:
    return np.frombuffer(chunk.samples, dtype="<f4")


class VadOfflineRecognizer:
    """Silero VAD segments speech; an offline model decodes each finished segment.

    Partial transcripts are produced by re-decoding the in-progress segment at
    most every `partial_interval_ms` (0 disables partials).
    """

    def __init__(
        self,
        *,
        session_id: str,
        source: Literal["local", "remote"],
        offline_recognizer: Any,
        vad: Any,
        language: str | None,
        metrics: Metrics,
        executor: ThreadPoolExecutor,
        vad_config: VadConfig | None = None,
        partial_interval_ms: int = 1000,
        min_segment_ms: int = 300,
    ) -> None:
        self.session_id = session_id
        self.source = source
        self._recognizer = offline_recognizer
        self._vad = vad
        self._language = language
        self._metrics = metrics
        self._executor = executor
        self._window = (vad_config or VadConfig()).window_size
        self._partial_interval_ns = partial_interval_ms * 1_000_000
        self._min_segment_samples = min_segment_ms * CANONICAL_SAMPLE_RATE // 1000
        self._clock = SampleClock(CANONICAL_SAMPLE_RATE)
        self._pending = np.zeros(0, dtype=np.float32)
        self._last_partial_ns = 0
        self._last_partial_text = ""
        # VAD sample indices restart at 0 after vad.reset(); this maps them back.
        self._vad_base = 0

    async def start(self) -> None:
        return None

    async def process_audio(self, chunk: AudioChunk) -> list[TranscriptEvent]:
        self._clock.add_chunk(chunk.timestamp_ns, chunk.sample_count)
        samples = _to_float32(chunk)
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._process_sync, samples)

    def _process_sync(self, samples: np.ndarray) -> list[TranscriptEvent]:
        started = time.perf_counter()
        self._pending = np.concatenate([self._pending, samples])
        usable = len(self._pending) - len(self._pending) % self._window
        for i in range(0, usable, self._window):
            self._vad.accept_waveform(self._pending[i : i + self._window])
        self._pending = self._pending[usable:]
        events = self._drain_segments()
        if not events and self._partial_interval_ns and self._vad.is_speech_detected():
            partial = self._maybe_partial()
            if partial:
                events.append(partial)
        self._metrics.observe("asr_processing_duration_ms", (time.perf_counter() - started) * 1000)
        return events

    def _drain_segments(self) -> list[TranscriptEvent]:
        events: list[TranscriptEvent] = []
        while not self._vad.empty():
            segment = self._vad.front
            start_index = self._vad_base + segment.start
            seg_samples = np.asarray(segment.samples, dtype=np.float32)
            self._vad.pop()
            if len(seg_samples) < self._min_segment_samples:
                continue
            decode_started = time.perf_counter()
            text = self._decode(seg_samples)
            self._metrics.observe("asr_finalization_duration_ms", (time.perf_counter() - decode_started) * 1000)
            self._last_partial_text = ""
            self._last_partial_ns = 0
            if not text:
                continue
            self._metrics.inc("asr_transcripts_total", source=self.source)
            events.append(
                TranscriptEvent(
                    session_id=self.session_id,
                    source=self.source,
                    text=text,
                    start_timestamp_ns=self._clock.timestamp_at(start_index),
                    end_timestamp_ns=self._clock.timestamp_at(start_index + len(seg_samples)),
                    is_final=True,
                    confidence=None,
                    language=self._language,
                )
            )
        return events

    def _maybe_partial(self) -> TranscriptEvent | None:
        now = time.monotonic_ns()
        if now - self._last_partial_ns < self._partial_interval_ns:
            return None
        self._last_partial_ns = now
        current = np.asarray(self._vad.current_segment.samples, dtype=np.float32)
        if len(current) < self._min_segment_samples:
            return None
        start_index = self._vad_base + self._vad.current_segment.start
        text = self._decode(current)
        if not text or text == self._last_partial_text:
            return None
        self._last_partial_text = text
        return TranscriptEvent(
            session_id=self.session_id,
            source=self.source,
            text=text,
            start_timestamp_ns=self._clock.timestamp_at(start_index),
            end_timestamp_ns=self._clock.timestamp_at(start_index + len(current)),
            is_final=False,
            confidence=None,
            language=self._language,
        )

    def _decode(self, samples: np.ndarray) -> str:
        stream = self._recognizer.create_stream()
        stream.accept_waveform(CANONICAL_SAMPLE_RATE, samples)
        self._recognizer.decode_stream(stream)
        return stream.result.text.strip()

    async def flush(self) -> list[TranscriptEvent]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._flush_sync)

    def _flush_sync(self) -> list[TranscriptEvent]:
        if len(self._pending):
            padded = np.zeros(self._window, dtype=np.float32)
            padded[: len(self._pending)] = self._pending
            self._vad.accept_waveform(padded)
            self._pending = np.zeros(0, dtype=np.float32)
        self._vad.flush()
        events = self._drain_segments()
        self._vad.reset()
        self._vad_base = self._clock.total_samples
        return events

    async def close(self) -> None:
        self._vad.reset()
        self._clock.reset()
        self._vad_base = 0
        self._pending = np.zeros(0, dtype=np.float32)


class StreamingRecognizer:
    """Streaming transducer with built-in endpoint detection (true partials)."""

    def __init__(
        self,
        *,
        session_id: str,
        source: Literal["local", "remote"],
        online_recognizer: Any,
        language: str | None,
        metrics: Metrics,
        executor: ThreadPoolExecutor,
    ) -> None:
        self.session_id = session_id
        self.source = source
        self._recognizer = online_recognizer
        self._language = language
        self._metrics = metrics
        self._executor = executor
        self._clock = SampleClock(CANONICAL_SAMPLE_RATE)
        self._stream: Any = None
        self._segment_start = 0
        self._last_partial = ""

    async def start(self) -> None:
        self._stream = self._recognizer.create_stream()

    async def process_audio(self, chunk: AudioChunk) -> list[TranscriptEvent]:
        if self._stream is None:
            await self.start()
        self._clock.add_chunk(chunk.timestamp_ns, chunk.sample_count)
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._process_sync, _to_float32(chunk))

    def _process_sync(self, samples: np.ndarray) -> list[TranscriptEvent]:
        started = time.perf_counter()
        self._stream.accept_waveform(CANONICAL_SAMPLE_RATE, samples)
        while self._recognizer.is_ready(self._stream):
            self._recognizer.decode_stream(self._stream)
        events: list[TranscriptEvent] = []
        text = self._recognizer.get_result(self._stream).strip()
        if self._recognizer.is_endpoint(self._stream):
            if text:
                events.append(self._event(text, is_final=True))
                self._metrics.inc("asr_transcripts_total", source=self.source)
            self._recognizer.reset(self._stream)
            self._segment_start = self._clock.total_samples
            self._last_partial = ""
        elif text and text != self._last_partial:
            self._last_partial = text
            events.append(self._event(text, is_final=False))
        self._metrics.observe("asr_processing_duration_ms", (time.perf_counter() - started) * 1000)
        return events

    def _event(self, text: str, *, is_final: bool) -> TranscriptEvent:
        return TranscriptEvent(
            session_id=self.session_id,
            source=self.source,
            text=text,
            start_timestamp_ns=self._clock.timestamp_at(self._segment_start),
            end_timestamp_ns=self._clock.timestamp_at(self._clock.total_samples),
            is_final=is_final,
            confidence=None,
            language=self._language,
        )

    async def flush(self) -> list[TranscriptEvent]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._flush_sync)

    def _flush_sync(self) -> list[TranscriptEvent]:
        if self._stream is None:
            return []
        self._stream.accept_waveform(CANONICAL_SAMPLE_RATE, np.zeros(CANONICAL_SAMPLE_RATE // 2, dtype=np.float32))
        self._stream.input_finished()
        while self._recognizer.is_ready(self._stream):
            self._recognizer.decode_stream(self._stream)
        text = self._recognizer.get_result(self._stream).strip()
        self._stream = None
        return [self._event(text, is_final=True)] if text else []

    async def close(self) -> None:
        self._stream = None
        self._clock.reset()
