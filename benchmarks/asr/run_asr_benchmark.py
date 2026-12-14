"""ASR benchmark: accuracy (WER), speed (RTF), finalization latency and memory.

Each model runs in its own subprocess so memory numbers are isolated.
Audio goes through the production recognizer classes in 200 ms chunks,
exactly as it would arrive from the macOS client.

Usage (from repo root):
    uv run --project services/ai-runtime --extra asr python benchmarks/asr/run_asr_benchmark.py
    ... --models parakeet-tdt-0.6b-v2,gigaam-v3-ru
    ... --soak-minutes 60 --models parakeet-tdt-0.6b-v2
    ... --manifest ~/teleprompter-recordings/manifest.json --tag real   # your own local recordings

A custom manifest is a JSON list of {"path", "text", "language"} (+ optional "id", "voice",
"accent", "rate_wpm", "category"); paths may be absolute or relative to the manifest.
WAV files must be 16 kHz mono 16-bit (`afconvert -f WAVE -d LEI16@16000 -c 1 in.m4a out.wav`).
Keep real recordings outside the repository.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import re
import resource
import subprocess
import sys
import time
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np
import psutil

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "benchmarks/audio/generated/manifest.json"
REPORTS = ROOT / "benchmarks/reports"
CHUNK_MS = 200
SR = 16000
LEAD_S = 0.3
TRAIL_S = 1.5


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    return data.astype(np.float32) / 32768.0


def speech_end_sample(samples: np.ndarray, threshold: float = 0.01) -> int:
    idx = np.nonzero(np.abs(samples) > threshold)[0]
    return int(idx[-1]) if len(idx) else len(samples)


_NUM_WORDS = {"2": "два", "5": "пяти"}


def normalize(text: str) -> list[str]:
    text = text.lower().replace("ё", "е")
    text = re.sub(r"[-–—/]", " ", text)
    text = re.sub(r"[^\w\s']", " ", text)
    words = [w.strip("'") for w in text.split()]
    return [_NUM_WORDS.get(w, w) for w in words if w]


def word_errors(ref: list[str], hyp: list[str]) -> int:
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1]


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * p / 100
    lo = int(k)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def make_recognizer(name: str, source: str, executor: ThreadPoolExecutor):
    from ai_runtime.asr.sherpa import (
        ASR_MODELS,
        StreamingRecognizer,
        VadConfig,
        VadOfflineRecognizer,
        create_offline_recognizer,
        create_online_recognizer,
        create_vad,
        default_models_dir,
    )
    from ai_runtime.diagnostics.metrics import Metrics

    spec = ASR_MODELS[name]
    models_dir = default_models_dir()
    metrics = Metrics()
    if spec.kind == "online_transducer":
        rec = create_online_recognizer(spec, models_dir, num_threads=2)

        def factory():
            return StreamingRecognizer(
                session_id=str(uuid.uuid4()),
                source=source,
                online_recognizer=rec,
                language=spec.languages[0],
                metrics=metrics,
                executor=executor,
            )

        return spec, factory, "endpoint rule2 0.8 s"
    rec = create_offline_recognizer(spec, models_dir, num_threads=2)
    vad_config = VadConfig()

    def factory():
        return VadOfflineRecognizer(
            session_id=str(uuid.uuid4()),
            source=source,
            offline_recognizer=rec,
            vad=create_vad(models_dir, vad_config),
            language=spec.languages[0],
            metrics=metrics,
            executor=executor,
            vad_config=vad_config,
            partial_interval_ms=0,
        )

    return spec, factory, f"VAD min_silence {vad_config.min_silence_ms} ms"


async def run_utterance(factory, samples: np.ndarray):
    from ai_runtime.contracts.audio_frame import AudioChunk

    lead = np.zeros(int(LEAD_S * SR), dtype=np.float32)
    trail = np.zeros(int(TRAIL_S * SR), dtype=np.float32)
    audio = np.concatenate([lead, samples, trail])
    speech_end = len(lead) + speech_end_sample(samples)
    rec = factory()
    await rec.start()
    step = SR * CHUNK_MS // 1000
    finals: list[str] = []
    first_final_latency_ms: float | None = None
    compute_s = 0.0
    for seq, off in enumerate(range(0, len(audio), step)):
        piece = audio[off : off + step]
        chunk = AudioChunk("bench", "remote", seq, off * 1_000_000_000 // SR, SR, 1, piece.astype("<f4").tobytes(), 0)
        t0 = time.perf_counter()
        events = await rec.process_audio(chunk)
        dt = time.perf_counter() - t0
        compute_s += dt
        for e in events:
            if e.is_final:
                finals.append(e.text)
                if first_final_latency_ms is None:
                    # Audio time between end of speech and the chunk that produced the
                    # final, plus the compute time of that chunk (simulated real time).
                    chunk_end = off + len(piece)
                    first_final_latency_ms = max(0, chunk_end - speech_end) * 1000 / SR + dt * 1000
    t0 = time.perf_counter()
    for e in await rec.flush():
        if e.is_final:
            finals.append(e.text)
    compute_s += time.perf_counter() - t0
    await rec.close()
    return " ".join(finals), compute_s, len(audio) / SR, first_final_latency_ms


def load_manifest(path: Path) -> list[dict]:
    items = json.loads(path.read_text())
    out = []
    for i, m in enumerate(items):
        audio = Path(m["path"]).expanduser()
        if not audio.is_absolute():
            audio = (path.parent / audio).resolve()
        out.append(
            {
                "id": m.get("id", f"rec-{i:03d}"),
                "language": m["language"],
                "voice": m.get("voice", "real"),
                "accent": m.get("accent", "unknown"),
                "rate_wpm": m.get("rate_wpm", 0),
                "category": m.get("category", "real"),
                "text": m["text"],
                "abs_path": str(audio),
            }
        )
    return out


def audio_path(m: dict) -> Path:
    return Path(m["abs_path"]) if "abs_path" in m else ROOT / m["path"]


def worker(name: str, soak_minutes: float, manifest_path: Path) -> dict:
    proc = psutil.Process()
    rss_start = proc.memory_info().rss
    cpu_start = proc.cpu_times()
    wall_start = time.perf_counter()
    executor = ThreadPoolExecutor(max_workers=1)
    t0 = time.perf_counter()
    spec, factory, endpointing = make_recognizer(name, "remote", executor)
    load_ms = (time.perf_counter() - t0) * 1000
    rss_loaded = proc.memory_info().rss
    entries = load_manifest(manifest_path) if manifest_path != MANIFEST else json.loads(MANIFEST.read_text())
    manifest = [m for m in entries if m["language"] in spec.languages]

    if soak_minutes:
        return asyncio.run(soak(name, factory, manifest, soak_minutes, rss_loaded))

    rows = []
    rss_peak = rss_loaded

    async def run_all():
        nonlocal rss_peak
        for m in manifest:
            samples = read_wav(audio_path(m))
            hyp, compute_s, audio_s, latency_ms = await run_utterance(factory, samples)
            ref_w, hyp_w = normalize(m["text"]), normalize(hyp)
            rows.append(
                {
                    **{k: m[k] for k in ("id", "language", "voice", "accent", "rate_wpm", "category")},
                    "ref_words": len(ref_w),
                    "errors": word_errors(ref_w, hyp_w),
                    "hypothesis": hyp,
                    "reference": m["text"],
                    "compute_s": compute_s,
                    "audio_s": audio_s,
                    "finalization_ms": latency_ms,
                }
            )
            rss_peak = max(rss_peak, proc.memory_info().rss)

    asyncio.run(run_all())
    cpu_end = proc.cpu_times()
    wall = time.perf_counter() - wall_start
    lat = [r["finalization_ms"] for r in rows if r["finalization_ms"] is not None]
    return {
        "model": name,
        "kind": spec.kind,
        "languages": list(spec.languages),
        "endpointing": endpointing,
        "load_ms": load_ms,
        "rss_start_mb": rss_start / 2**20,
        "rss_after_load_mb": rss_loaded / 2**20,
        "rss_peak_mb": max(rss_peak, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) / 2**20,
        "cpu_percent_avg": 100 * ((cpu_end.user - cpu_start.user) + (cpu_end.system - cpu_start.system)) / wall,
        "rtf": sum(r["compute_s"] for r in rows) / sum(r["audio_s"] for r in rows),
        "finalization_ms_p50": pct(lat, 50),
        "finalization_ms_p95": pct(lat, 95),
        "missing_finals": sum(1 for r in rows if r["finalization_ms"] is None),
        "rows": rows,
    }


async def soak(name, factory, manifest, minutes, rss_loaded):
    proc = psutil.Process()
    target_audio_s = minutes * 60
    audio_done = 0.0
    compute = 0.0
    samples_rss = []
    errors = 0
    files = [read_wav(audio_path(m)) for m in manifest]
    i = 0
    next_sample = 0.0
    while audio_done < target_audio_s:
        try:
            _, c, a, _ = await run_utterance(factory, files[i % len(files)])
        except Exception:  # noqa: BLE001
            errors += 1
            c, a = 0.0, 0.0
        compute += c
        audio_done += a
        i += 1
        if audio_done >= next_sample:
            samples_rss.append((round(audio_done), proc.memory_info().rss / 2**20))
            next_sample += 60
    rss_values = [r for _, r in samples_rss]
    return {
        "model": name,
        "soak_audio_minutes": audio_done / 60,
        "soak_wall_s": compute,
        "utterances": i,
        "errors": errors,
        "rss_after_load_mb": rss_loaded / 2**20,
        "rss_first_mb": rss_values[0],
        "rss_last_mb": rss_values[-1],
        "rss_max_mb": max(rss_values),
        "rss_growth_last_half_mb": rss_values[-1] - rss_values[len(rss_values) // 2],
        "rss_series": samples_rss,
    }


def summarize_groups(rows: list[dict], key: str) -> dict[str, float]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(str(r[key]), []).append(r)
    return {k: 100 * sum(r["errors"] for r in v) / max(1, sum(r["ref_words"] for r in v)) for k, v in groups.items()}


def render_markdown(results: list[dict], meta: dict) -> str:
    lines = [
        f"# ASR benchmark — {meta['date']}",
        "",
        f"Machine: {meta['machine']}. macOS {meta['macos']}. Python {meta['python']}. sherpa-onnx {meta['sherpa_onnx']}.",
        "All numbers below are **measured** on this machine with synthetic TTS audio (macOS `say`),",
        "fed through the production recognizer classes in 200 ms chunks. CPU execution, 2 threads.",
        "",
        "Finalization = audio time from end of speech to the chunk that produced the final transcript",
        "+ compute time of that chunk (simulated real time; excludes IPC).",
        "",
        "| Model | Lang | WER EN | WER RU | RTF | Final p50 ms | Final p95 ms | Load ms | RSS after load MB | Peak RSS MB | CPU % |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        if "error" in r:
            lines.append(f"| {r['model']} | — | failed: {r['error']} |")
            continue
        by_lang = summarize_groups(r["rows"], "language")
        lines.append(
            f"| {r['model']} | {','.join(r['languages'])} | {by_lang.get('en', float('nan')):.1f}% | "
            f"{by_lang.get('ru', float('nan')):.1f}% | {r['rtf']:.3f} | {r['finalization_ms_p50']:.0f} | "
            f"{r['finalization_ms_p95']:.0f} | {r['load_ms']:.0f} | {r['rss_after_load_mb']:.0f} | "
            f"{r['rss_peak_mb']:.0f} | {r['cpu_percent_avg']:.0f} |"
        )
    lines += ["", "## WER by accent / category / speaking rate", ""]
    for r in results:
        if "error" in r:
            continue
        lines.append(f"### {r['model']}")
        for key in ("accent", "category", "rate_wpm"):
            parts = ", ".join(f"{k}: {v:.1f}%" for k, v in sorted(summarize_groups(r["rows"], key).items()))
            lines.append(f"- by {key}: {parts}")
        worst = sorted(r["rows"], key=lambda x: x["errors"] / max(1, x["ref_words"]), reverse=True)[:3]
        for w in worst:
            if w["errors"]:
                lines.append(f"  - worst `{w['id']}` ({w['voice']}-{w['rate_wpm']}): “{w['hypothesis']}”")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    from ai_runtime.asr.sherpa import ASR_MODELS

    p = argparse.ArgumentParser()
    p.add_argument("--models", default=",".join(ASR_MODELS))
    p.add_argument("--worker")
    p.add_argument("--soak-minutes", type=float, default=0.0)
    p.add_argument("--tag", default="")
    p.add_argument("--manifest", type=Path, default=MANIFEST)
    args = p.parse_args()
    manifest = args.manifest.expanduser().resolve()

    if args.worker:
        print(json.dumps(worker(args.worker, args.soak_minutes, manifest)))
        return

    import sherpa_onnx

    results = []
    for name in args.models.split(","):
        print(f"==> {name}", file=sys.stderr)
        cmd = [
            sys.executable, __file__, "--worker", name,
            "--soak-minutes", str(args.soak_minutes), "--manifest", str(manifest),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print(proc.stderr[-2000:], file=sys.stderr)
            results.append({"model": name, "error": proc.stderr.strip().splitlines()[-1][:200]})
            continue
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        results.append(res)
        if args.soak_minutes:
            print(json.dumps({k: v for k, v in res.items() if k != "rss_series"}), file=sys.stderr)
        else:
            print(
                f"   RTF {res['rtf']:.3f}  final p95 {res['finalization_ms_p95']:.0f} ms  "
                f"peak RSS {res['rss_peak_mb']:.0f} MB",
                file=sys.stderr,
            )

    meta = {
        "date": datetime.now().astimezone().strftime("%Y-%m-%d"),
        "machine": f"{platform.machine()} {subprocess.run(['sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True).stdout.strip()}, "
        f"{psutil.virtual_memory().total / 2**30:.0f} GB",
        "macos": platform.mac_ver()[0],
        "python": platform.python_version(),
        "sherpa_onnx": sherpa_onnx.__version__,
    }
    REPORTS.mkdir(parents=True, exist_ok=True)
    kind = "asr-soak" if args.soak_minutes else "asr"
    stem = f"{kind}-{meta['date']}{('-' + args.tag) if args.tag else ''}"
    (REPORTS / f"{stem}.json").write_text(json.dumps({"meta": meta, "results": results}, indent=2, ensure_ascii=False))
    if not args.soak_minutes:
        (REPORTS / f"{stem}.md").write_text(render_markdown(results, meta))
    print(f"report: {REPORTS / stem}.*", file=sys.stderr)


if __name__ == "__main__":
    main()
