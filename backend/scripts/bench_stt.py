"""Benchmark de latência e WER do faster-whisper (CPU x GPU).

Uso (dentro da imagem do backend, ver docs/runbooks/stt-gpu.md):
    python bench_stt.py --samples /bench --model large-v3-turbo --device cuda \
        --compute-type float16 --label gpu-turbo-fp16

`--samples` precisa ter pares sNN.wav + refNN.txt (texto de referência).
Mede o carregamento do modelo à parte; a latência é a média de `--runs`
execuções por amostra depois de 1 aquecimento. Saída: uma linha JSON.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
import unicodedata
from pathlib import Path

_PUNCTUATION = re.compile(r"[^\w\s]", flags=re.UNICODE)


def normalize(text: str) -> list[str]:
    lowered = unicodedata.normalize("NFC", text).lower().replace("-", " ")
    return _PUNCTUATION.sub(" ", lowered).split()


def word_errors(reference: list[str], hypothesis: list[str]) -> int:
    """Distância de Levenshtein em palavras (substituições + inserções + remoções)."""
    previous = list(range(len(hypothesis) + 1))
    for i, ref_word in enumerate(reference, start=1):
        current = [i]
        for j, hyp_word in enumerate(hypothesis, start=1):
            cost = 0 if ref_word == hyp_word else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1]


def transcribe(model, path: Path, beam_size: int, initial_prompt: str | None) -> tuple[str, float]:
    started = time.perf_counter()
    segments, _info = model.transcribe(
        str(path),
        language="pt",
        beam_size=beam_size,
        vad_filter=True,
        condition_on_previous_text=False,
        initial_prompt=initial_prompt,
    )
    text = " ".join(segment.text.strip() for segment in segments)
    return text, time.perf_counter() - started


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--download-root", default="/app/storage/whisper")
    parser.add_argument("--beam-size", type=int, default=2)
    parser.add_argument(
        "--initial-prompt", default="", help="vocabulário (nomes próprios) como no LOCAL_STT_INITIAL_PROMPT"
    )
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--label", default="")
    args = parser.parse_args()

    from faster_whisper import WhisperModel

    started = time.perf_counter()
    model = WhisperModel(
        args.model,
        device=args.device,
        compute_type=args.compute_type,
        download_root=args.download_root,
    )
    load_seconds = time.perf_counter() - started

    prompt = args.initial_prompt or None
    samples = sorted(args.samples.glob("s*.wav"))
    transcribe(model, samples[0], args.beam_size, prompt)  # aquecimento (cuDNN/kernels)
    print(json.dumps({"event": "warmup_done"}), file=sys.stderr, flush=True)

    results = {}
    for audio in samples:
        reference = normalize(audio.with_name(audio.stem.replace("s", "ref", 1) + ".txt").read_text(encoding="utf-8"))
        timings: list[float] = []
        hypothesis_text = ""
        for _ in range(args.runs):
            hypothesis_text, elapsed = transcribe(model, audio, args.beam_size, prompt)
            timings.append(elapsed)
        errors = word_errors(reference, normalize(hypothesis_text))
        results[audio.stem] = {
            "latency_s": round(statistics.mean(timings), 3),
            "runs_s": [round(t, 3) for t in timings],
            "wer": round(errors / max(1, len(reference)), 4),
            "errors": errors,
            "ref_words": len(reference),
            "hypothesis": hypothesis_text,
        }
    print(
        json.dumps(
            {
                "label": args.label,
                "model": args.model,
                "device": args.device,
                "compute_type": args.compute_type,
                "initial_prompt": bool(prompt),
                "load_s": round(load_seconds, 2),
                "samples": results,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
