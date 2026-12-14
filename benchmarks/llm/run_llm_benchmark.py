"""LLM benchmark for suggestion generation and Draft Mode (MLX-LM, local only).

Each model runs in its own subprocess. Measures load time, time to first token,
total latency, tokens/s, peak MLX memory, process RSS, JSON validity,
should_respond accuracy and a heuristic "invented facts" check.

Usage (from repo root):
    uv run --project services/ai-runtime --extra llm python benchmarks/llm/run_llm_benchmark.py
    ... --models Qwen3-1.7B-4bit --repeats 2
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "benchmarks/llm/eval_cases.json"
REPORTS = ROOT / "benchmarks/reports"
DEFAULT_MODELS = ["Qwen3-4B-4bit", "Qwen3-1.7B-4bit", "Qwen3-4B-Instruct-2507-4bit"]


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


_NUMBER_RE = re.compile(
    r"\b\d+\b|\b(one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty)\s+(years?|months?|people|engineers|projects)\b",
    re.I,
)


def invented_facts(case: dict, suggestion) -> list[str]:
    """Flags numbers/quantities in the answer that do not appear in the context."""
    if not suggestion.should_respond:
        return []
    context = " ".join(case["history"] + [case["latest"]]).lower()
    flagged = []
    for text in (suggestion.primary_response, suggestion.alternative_response):
        without_placeholders = re.sub(r"\[[^\]]*\]", "", text)
        for m in _NUMBER_RE.finditer(without_placeholders):
            if m.group(0).lower() not in context:
                flagged.append(m.group(0))
    return flagged


async def run_worker(name: str, repeats: int, prefix_cache: bool = True) -> dict:
    from ai_runtime.asr.sherpa import default_models_dir
    from ai_runtime.conversation.models import ConversationTurn, InvalidModelOutput, parse_draft, parse_suggestion
    from ai_runtime.conversation.prompts import draft_messages, suggestion_messages
    from ai_runtime.llm.mlx_provider import MLXProvider

    proc = psutil.Process()
    rss_start = proc.memory_info().rss
    provider = MLXProvider(
        default_models_dir() / "llm" / name, timeout_s=60, max_context_tokens=8192, reuse_prefix_cache=prefix_cache
    )
    await provider.load()
    rss_loaded = proc.memory_info().rss
    cases = json.loads(CASES.read_text())

    # Warm-up (first call compiles kernels); excluded from latency stats.
    await provider.generate([{"role": "user", "content": "Say OK."}], temperature=0.0, max_tokens=4)

    conv_rows = []
    for rep in range(repeats):
        for case in cases["conversation"]:
            turns = [
                ConversationTurn(id=str(uuid.uuid4()), speaker="remote", text=t, timestamp_ns=i, language="en")
                for i, t in enumerate(case["history"])
            ]
            latest = ConversationTurn(
                id=str(uuid.uuid4()), speaker="remote", text=case["latest"], timestamp_ns=99, language="en"
            )
            messages = suggestion_messages(turns + [latest], latest)
            t0 = time.perf_counter()
            marks: dict[str, float] = {}

            def on_text(text: str, marks=marks, t0=t0) -> None:
                # The primary response is complete once the next field starts streaming.
                if "primary" not in marks and '"russian_explanation"' in text:
                    marks["primary"] = (time.perf_counter() - t0) * 1000

            raw = await provider.generate(messages, temperature=0.3, max_tokens=320, on_text=on_text)
            st = provider.last_stats
            row = {
                "id": case["id"],
                "repeat": rep,
                "ttft_ms": st.time_to_first_token_ms,
                "total_ms": st.total_ms,
                "primary_ready_ms": marks.get("primary"),
                "reused_prefix_tokens": st.extra.get("reused_prefix_tokens", 0),
                "prompt_tokens": st.prompt_tokens,
                "gen_tokens": st.generation_tokens,
                "gen_tps": st.generation_tps,
                "prompt_tps": st.prompt_tps,
                "peak_mlx_mb": st.peak_memory_bytes / 2**20,
                "finish_reason": st.finish_reason,
                "expect_respond": case["expect_respond"],
                "personal": case["personal"],
                "latest": case["latest"],
            }
            try:
                s = parse_suggestion(raw)
                row.update(
                    valid=True,
                    should_respond=s.should_respond,
                    intent=s.intent.value,
                    primary=s.primary_response,
                    alternative=s.alternative_response,
                    russian=s.russian_explanation,
                    buy_time=s.buy_time_phrase,
                    invented=invented_facts(case, s),
                    uses_placeholder="[" in s.primary_response,
                )
            except InvalidModelOutput as exc:
                row.update(valid=False, error=str(exc), raw_tail=raw[-300:])
            conv_rows.append(row)

    draft_rows = []
    for case in cases["draft"]:
        raw = await provider.generate(draft_messages(case["text"]), temperature=0.3, max_tokens=320)
        st = provider.last_stats
        row = {"id": case["id"], "input": case["text"], "ttft_ms": st.time_to_first_token_ms, "total_ms": st.total_ms}
        try:
            d = parse_draft(raw)
            row.update(valid=True, simple=d.simple, professional=d.professional, meaning=d.russian_meaning)
        except InvalidModelOutput as exc:
            row.update(valid=False, error=str(exc), raw_tail=raw[-300:])
        draft_rows.append(row)

    rss_peak = proc.memory_info().rss
    await provider.close()
    valid = [r for r in conv_rows if r["valid"]]
    tp = sum(1 for r in valid if r["should_respond"] and r["expect_respond"])
    fp = sum(1 for r in valid if r["should_respond"] and not r["expect_respond"])
    fn = sum(1 for r in valid if not r["should_respond"] and r["expect_respond"])
    responding = [r for r in valid if r["should_respond"]]
    return {
        "model": name,
        "load_ms": provider.load_time_ms,
        "rss_start_mb": rss_start / 2**20,
        "rss_after_load_mb": rss_loaded / 2**20,
        "rss_end_mb": rss_peak / 2**20,
        "peak_mlx_mb": max((r["peak_mlx_mb"] for r in conv_rows), default=0),
        "ttft_ms_p50": pct([r["ttft_ms"] for r in conv_rows], 50),
        "ttft_ms_p95": pct([r["ttft_ms"] for r in conv_rows], 95),
        "total_ms_p50": pct([r["total_ms"] for r in conv_rows], 50),
        "total_ms_p95": pct([r["total_ms"] for r in conv_rows], 95),
        "respond_total_ms_p95": pct([r["total_ms"] for r in responding], 95),
        "primary_ready_ms_p50": pct([r["primary_ready_ms"] for r in responding if r["primary_ready_ms"]], 50),
        "primary_ready_ms_p95": pct([r["primary_ready_ms"] for r in responding if r["primary_ready_ms"]], 95),
        "prefix_cache": prefix_cache,
        "reused_prefix_tokens_p50": pct([r["reused_prefix_tokens"] for r in conv_rows], 50),
        "gen_tps_p50": pct([r["gen_tps"] for r in conv_rows], 50),
        "prompt_tokens_p50": pct([r["prompt_tokens"] for r in conv_rows], 50),
        "gen_tokens_p50": pct([r["gen_tokens"] for r in conv_rows], 50),
        "json_valid_rate": len(valid) / max(1, len(conv_rows)),
        "respond_precision": tp / max(1, tp + fp),
        "respond_recall": tp / max(1, tp + fn),
        "false_positives": fp,
        "false_negatives": fn,
        "invented_fact_cases": sum(1 for r in valid if r.get("invented")),
        "personal_with_placeholder": sum(1 for r in valid if r["personal"] and r.get("uses_placeholder")),
        "personal_total": sum(1 for r in valid if r["personal"] and r["should_respond"]),
        "draft_valid_rate": sum(1 for r in draft_rows if r["valid"]) / max(1, len(draft_rows)),
        "draft_total_ms_p95": pct([r["total_ms"] for r in draft_rows], 95),
        "conversation": conv_rows,
        "draft": draft_rows,
    }


def render(results: list[dict], meta: dict) -> str:
    out = [
        f"# LLM benchmark — {meta['date']}",
        "",
        f"Machine: {meta['machine']}. macOS {meta['macos']}. mlx {meta['mlx']}, mlx-lm {meta['mlx_lm']}.",
        "All numbers are **measured** on this machine. Thinking disabled (`enable_thinking=False`),",
        "temperature 0.3, max 320 new tokens, one warm-up call excluded. Latency includes prompt processing.",
        "",
        "| Model | Prefix cache | Load ms | Peak MLX MB | TTFT p50/p95 ms | Primary ready p50/p95 ms | Total p50/p95 ms | Gen tok/s | JSON valid | Precision | Recall | Invented facts | Draft valid | Draft p95 ms |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        if "error" in r:
            out.append(f"| {r['model']} | failed: {r['error']} |")
            continue
        out.append(
            f"| {r['model']} | {'on' if r['prefix_cache'] else 'off'} | {r['load_ms']:.0f} | {r['peak_mlx_mb']:.0f} | "
            f"{r['ttft_ms_p50']:.0f} / {r['ttft_ms_p95']:.0f} | "
            f"{r['primary_ready_ms_p50']:.0f} / {r['primary_ready_ms_p95']:.0f} | "
            f"{r['total_ms_p50']:.0f} / {r['total_ms_p95']:.0f} | "
            f"{r['gen_tps_p50']:.1f} | {100 * r['json_valid_rate']:.0f}% | "
            f"{100 * r['respond_precision']:.0f}% | {100 * r['respond_recall']:.0f}% | {r['invented_fact_cases']} | "
            f"{100 * r['draft_valid_rate']:.0f}% | {r['draft_total_ms_p95']:.0f} |"
        )
    out += ["", "Precision/recall refer to `should_respond` vs. the curated ground truth.",
            "Invented facts = responses containing numbers/quantities absent from the context (heuristic).", ""]
    for r in results:
        if "error" in r:
            continue
        out.append(f"## Sample outputs — {r['model']}")
        out.append("")
        for row in [x for x in r["conversation"] if x["repeat"] == 0]:
            if not row["valid"]:
                out.append(f"- **{row['id']}** INVALID ({row['error']})")
                continue
            mark = "✅" if row["should_respond"] == row["expect_respond"] else "❌"
            line = f"- {mark} **{row['id']}** “{row['latest']}” → {row['intent']}"
            if row["should_respond"]:
                line += f"<br>primary: {row['primary']}<br>alt: {row['alternative']}<br>ru: {row['russian']}"
            if row.get("invented"):
                line += f"<br>⚠️ invented: {row['invented']}"
            out.append(line)
        out.append("")
        for row in r["draft"]:
            if row["valid"]:
                out.append(f"- draft **{row['id']}**: SIMPLE: {row['simple']}<br>PRO: {row['professional']}")
            else:
                out.append(f"- draft **{row['id']}** INVALID ({row['error']})")
        out.append("")
    return "\n".join(out)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--models", default=",".join(DEFAULT_MODELS))
    p.add_argument("--repeats", type=int, default=2)
    p.add_argument("--worker")
    p.add_argument("--tag", default="")
    p.add_argument("--no-prefix-cache", action="store_true")
    args = p.parse_args()
    if args.worker:
        result = asyncio.run(run_worker(args.worker, args.repeats, prefix_cache=not args.no_prefix_cache))
        print(json.dumps(result, ensure_ascii=False))
        return

    import mlx.core as mx
    import mlx_lm

    results = []
    for name in args.models.split(","):
        print(f"==> {name}", file=sys.stderr)
        t0 = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, __file__, "--worker", name, "--repeats", str(args.repeats)]
            + (["--no-prefix-cache"] if args.no_prefix_cache else []),
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            print(proc.stderr[-3000:], file=sys.stderr)
            results.append({"model": name, "error": (proc.stderr.strip().splitlines() or ["?"])[-1][:200]})
            continue
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        results.append(res)
        print(
            f"   {time.perf_counter() - t0:.0f}s total; p95 {res['total_ms_p95']:.0f} ms; valid {res['json_valid_rate']:.0%}; "
            f"P {res['respond_precision']:.0%} R {res['respond_recall']:.0%}; RSS {res['rss_after_load_mb']:.0f} MB",
            file=sys.stderr,
        )
    brand = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    meta = {
        "date": datetime.now().astimezone().strftime("%Y-%m-%d"),
        "machine": f"{brand}, {psutil.virtual_memory().total / 2**30:.0f} GB",
        "macos": platform.mac_ver()[0],
        "mlx": mx.__version__,
        "mlx_lm": mlx_lm.__version__,
    }
    REPORTS.mkdir(parents=True, exist_ok=True)
    stem = f"llm-{meta['date']}{('-' + args.tag) if args.tag else ''}"
    (REPORTS / f"{stem}.json").write_text(json.dumps({"meta": meta, "results": results}, indent=2, ensure_ascii=False))
    (REPORTS / f"{stem}.md").write_text(render(results, meta))
    print(f"report: {REPORTS / stem}.*", file=sys.stderr)


if __name__ == "__main__":
    main()
