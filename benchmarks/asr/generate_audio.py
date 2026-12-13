"""Synthesizes the ASR benchmark audio locally with macOS `say` + `afconvert`.

Output: benchmarks/audio/generated/<lang>/<voice>-<rate>/<id>.wav (16 kHz mono int16)
plus manifest.json. Generated audio is git-ignored.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "benchmarks/asr/dataset.json"
OUT = ROOT / "benchmarks/audio/generated"


def synth(text: str, voice: str, rate: int, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        aiff = Path(tmp) / "out.aiff"
        subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(aiff), text], check=True)
        subprocess.run(
            ["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(target)],
            check=True,
        )


def main() -> None:
    dataset = json.loads(DATASET.read_text())
    manifest = []
    for lang in ("english", "russian"):
        for v in dataset["voices"][lang]:
            for rate in v["rates"]:
                for item in dataset[lang]:
                    target = OUT / lang / f"{v['voice']}-{rate}" / f"{item['id']}.wav"
                    if not target.exists():
                        synth(item["text"], v["voice"], rate, target)
                    manifest.append(
                        {
                            "path": str(target.relative_to(ROOT)),
                            "language": "en" if lang == "english" else "ru",
                            "voice": v["voice"],
                            "accent": v["accent"],
                            "rate_wpm": rate,
                            "category": item["category"],
                            "id": item["id"],
                            "text": item["text"],
                        }
                    )
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    print(f"{len(manifest)} utterances -> {OUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
