"""End-to-end benchmark of the reply-suggestion engine (gate + LLM + streaming), local only.

Unlike run_llm_benchmark.py, which measures raw model calls, this runs the real
SuggestionEngine used by the runtime on benchmarks/llm/eval_cases.json and measures what
the user experiences: whether a suggestion appears, when the primary response starts
streaming, and when the validated suggestion is ready.

Usage (from repo root):
    scripts/benchmark.sh suggestions
    uv run --project services/ai-runtime --extra llm python benchmarks/llm/run_suggestion_pipeline.py --repeats 3
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))

from run_llm_benchmark import invented_facts, pct  # noqa: E402

from ai_runtime.asr.sherpa import default_models_dir  # noqa: E402
from ai_runtime.contracts.events import RuntimeEvent  # noqa: E402
from ai_runtime.conversation.context import ConversationContext  # noqa: E402
from ai_runtime.conversation.models import ConversationSuggestion, ConversationTurn, Intent  # noqa: E402
from ai_runtime.conversation.prompts import suggestion_messages  # noqa: E402
from ai_runtime.conversation.suggestions import SuggestionConfig, SuggestionEngine  # noqa: E402
from ai_runtime.diagnostics.metrics import Metrics  # noqa: E402
from ai_runtime.llm.mlx_provider import MLXProvider  # noqa: E402

CASES = ROOT / "benchmarks/llm/eval_cases.json"
REPORTS = ROOT / "benchmarks/reports"


def turn(text: str, i: int) -> ConversationTurn:
    return ConversationTurn(id=str(uuid.uuid4()), speaker="remote", text=text, timestamp_ns=i, language="en")


async def run_case(provider: MLXProvider, case: dict) -> dict:
    events: list[tuple[float, RuntimeEvent, dict]] = []

    async def emit(event: RuntimeEvent, payload: dict) -> None:
        events.append((time.perf_counter(), event, payload))

    context = ConversationContext()
    engine = SuggestionEngine(provider, context, emit, Metrics(), SuggestionConfig())
    for i, text in enumerate(case["history"]):
        context.upsert(turn(text, i))
    latest = turn(case["latest"], len(case["history"]))
    context.upsert(latest)
    started = time.perf_counter()
    engine.on_turn(latest)
    while (task := engine._task) is not None and not task.done():
        await asyncio.gather(task, return_exceptions=True)

    def ms(at: float) -> float:
        return (at - started) * 1000

    partials = [at for at, e, p in events if e is RuntimeEvent.SUGGESTION_GENERATING and p["partial"]]
    ready = [(at, p) for at, e, p in events if e is RuntimeEvent.SUGGESTION_READY]
    failed = [p for _, e, p in events if e is RuntimeEvent.SUGGESTION_FAILED]
    row = {
        "id": case["id"],
        "latest": case["latest"],
        "expect_respond": case["expect_respond"],
        "personal": case["personal"],
        "llm_called": bool(events),
        "outcome": "ready" if ready else (failed[0]["reason"] if failed else "gated"),
        "first_partial_ms": ms(partials[0]) if partials else None,
        "ready_ms": ms(ready[0][0]) if ready else None,
        "decided_ms": ms(events[-1][0]) if events else None,
    }
    if ready:
        p = ready[0][1]
        suggestion = ConversationSuggestion(
            should_respond=True,
            intent=Intent(p["intent"]),
            primary_response=p["primary_response"],
            alternative_response=p["alternative_response"],
            russian_explanation=p["russian_explanation"],
        )
        row.update(
            intent=p["intent"],
            primary=p["primary_response"],
            alternative=p["alternative_response"],
            russian=p["russian_explanation"],
            buy_time=p["buy_time_phrase"],
            invented=invented_facts(case, suggestion),
            uses_placeholder="[" in p["primary_response"],
            flagged=p["unverified_personal"],
        )
    return row


async def main(model: str, repeats: int) -> dict:
    provider = MLXProvider(default_models_dir() / "llm" / model, timeout_s=60)
    await provider.load()
    # Same warm-up as the runtime: prefill the suggestion prompt so the first case is not cold.
    probe = ConversationTurn(id="warmup", speaker="remote", text="Hello?", timestamp_ns=0, language="en")
    await provider.generate(suggestion_messages([], probe), temperature=0.0, max_tokens=1)
    cases = json.loads(CASES.read_text())["conversation"]
    rows = []
    for rep in range(repeats):
        for case in cases:
            rows.append({**await run_case(provider, case), "repeat": rep})
    await provider.close()
    shown = [r for r in rows if r["outcome"] == "ready"]
    tp = sum(1 for r in shown if r["expect_respond"])
    fp = sum(1 for r in shown if not r["expect_respond"])
    fn = sum(1 for r in rows if r["expect_respond"] and r["outcome"] != "ready")
    return {
        "model": model,
        "repeats": repeats,
        "cases": len(rows),
        "llm_calls": sum(1 for r in rows if r["llm_called"]),
        "precision": tp / max(1, tp + fp),
        "recall": tp / max(1, tp + fn),
        "false_positives": fp,
        "false_negatives": fn,
        "first_partial_ms_p50": pct([r["first_partial_ms"] for r in shown if r["first_partial_ms"]], 50),
        "first_partial_ms_p95": pct([r["first_partial_ms"] for r in shown if r["first_partial_ms"]], 95),
        "ready_ms_p50": pct([r["ready_ms"] for r in shown], 50),
        "ready_ms_p95": pct([r["ready_ms"] for r in shown], 95),
        "not_needed_decided_ms_p95": pct([r["decided_ms"] for r in rows if r["outcome"] == "not_needed"], 95),
        "invented_fact_cases": sum(1 for r in shown if r.get("invented")),
        "personal_with_placeholder": sum(1 for r in shown if r["personal"] and r.get("uses_placeholder")),
        "personal_shown": sum(1 for r in shown if r["personal"]),
        "personal_flagged": sum(1 for r in shown if r["personal"] and r.get("flagged")),
        # Personal answers stating guessed facts with no warning shown to the user.
        "personal_unmarked_guesses": sum(
            1 for r in shown if r["personal"] and not r.get("uses_placeholder") and not r.get("flagged")
        ),
        "rows": rows,
    }


def render(result: dict, meta: dict) -> str:
    r = result
    lines = [
        f"# Suggestion pipeline benchmark — {meta['date']}",
        "",
        f"Machine: {meta['machine']}, macOS {meta['macos']}. Model {r['model']}, thinking disabled, "
        f"{r['repeats']} repeat(s) of {r['cases'] // r['repeats']} cases. All numbers **measured**.",
        "Latencies start when the final turn reaches the engine (ASR time excluded); the model is warm.",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| LLM invoked | {r['llm_calls']}/{r['cases']} turns |",
        f"| Precision / recall (suggestion shown) | {r['precision']:.2f} / {r['recall']:.2f} |",
        f"| False positives / negatives | {r['false_positives']} / {r['false_negatives']} |",
        f"| First streamed words p50 / p95 | {r['first_partial_ms_p50']:.0f} / {r['first_partial_ms_p95']:.0f} ms |",
        f"| Full suggestion ready p50 / p95 | {r['ready_ms_p50']:.0f} / {r['ready_ms_p95']:.0f} ms |",
        f'| "No reply needed" decided p95 | {r["not_needed_decided_ms_p95"]:.0f} ms |',
        f"| Suggestions with invented numbers | {r['invented_fact_cases']} |",
        f"| Personal questions answered with [placeholders] | {r['personal_with_placeholder']}/{r['personal_shown']} |",
        f"| … guessed details flagged in the UI instead | {r['personal_flagged']}/{r['personal_shown']} |",
        f"| … guessed details shown without a warning | {r['personal_unmarked_guesses']}/{r['personal_shown']} |",
        "",
        "| Case | Expected | Outcome | First words ms | Ready ms | Primary response |",
        "|---|---|---|---:|---:|---|",
    ]
    for row in r["rows"]:
        if row["repeat"]:
            continue
        first = f"{row['first_partial_ms']:.0f}" if row["first_partial_ms"] else "—"
        ready = f"{row['ready_ms']:.0f}" if row["ready_ms"] else "—"
        reply = (row.get("primary") or "").replace("|", "\\|")
        expected = "reply" if row["expect_respond"] else "none"
        lines.append(f"| {row['id']} | {expected} | {row['outcome']} | {first} | {ready} | {reply} |")
    return "\n".join(lines) + "\n"


def machine() -> str:
    def sysctl(key: str) -> str:
        return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True, check=True).stdout.strip()

    return f"{sysctl('machdep.cpu.brand_string')}, {int(sysctl('hw.memsize')) // 2**30} GB"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="Qwen3-4B-4bit")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    import mlx_lm

    result = asyncio.run(main(args.model, args.repeats))
    meta = {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "machine": machine(),
        "macos": platform.mac_ver()[0],
        "mlx_lm": mlx_lm.__version__,
    }
    REPORTS.mkdir(parents=True, exist_ok=True)
    stem = REPORTS / f"suggestions-{meta['date']}"
    stem.with_suffix(".json").write_text(json.dumps({"meta": meta, **result}, indent=2, ensure_ascii=False))
    stem.with_suffix(".md").write_text(render(result, meta))
    print(render(result, meta))
