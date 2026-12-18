"""Benchmark reproduzível de latência, RTF e pico de VRAM do faster-whisper (RTX 4050 6 GiB).

Usa SOMENTE áudio sintético determinístico (semente fixa); nunca lê áudio real.
Como o áudio sintético não é fala, o texto não é avaliado (sem WER): o que se mede
é custo computacional (latência, RTF = tempo / duração do áudio, VRAM).

Exemplos:
    python bench_stt_gpu.py --dry-run
    python bench_stt_gpu.py --models small,medium,large-v3-turbo \
        --compute-types int8_float16,float16 --duration 30 --runs 3 --seed 1234 \
        --output ~/aurora-bench/rtx4050.json

`--dry-run` não carrega modelo nem exige GPU: valida a matriz, gera o áudio e imprime o plano.
A saída (stdout ou --output) nunca pode ficar sob `storage/`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import random
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

SCHEMA_VERSION = 1
SAMPLE_RATE = 16000
DEFAULT_MODELS = "small,medium,large-v3-turbo"
DEFAULT_COMPUTE_TYPES = "int8_float16,float16"
_VRAM_POLL_S = 0.05


def synth_wav(path: Path, duration_s: float, seed: int) -> str:
    """Gera um WAV mono 16 kHz com tons modulados + ruído (PRNG com semente). Devolve o sha256."""
    rng = random.Random(seed)  # noqa: S311 - reprodutibilidade, não criptografia
    formants = [rng.uniform(120, 200), rng.uniform(500, 900), rng.uniform(1200, 2400)]
    syllable_hz = rng.uniform(3.0, 5.0)
    frames = bytearray()
    for n in range(int(duration_s * SAMPLE_RATE)):
        t = n / SAMPLE_RATE
        envelope = max(0.0, math.sin(2 * math.pi * syllable_hz * t)) ** 2
        tone = sum(math.sin(2 * math.pi * f * t) / (i + 1) for i, f in enumerate(formants))
        sample = 0.25 * envelope * tone + rng.uniform(-0.01, 0.01)
        frames += struct.pack("<h", int(max(-1.0, min(1.0, sample)) * 32767))
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(bytes(frames))
    return hashlib.sha256(bytes(frames)).hexdigest()


def nvidia_smi(fields: str) -> list[str] | None:
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return None
    try:
        out = subprocess.run(  # noqa: S603 - binário resolvido por which, args fixos
            [exe, f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return None
    first = out.splitlines()[0] if out else ""
    return [p.strip() for p in first.split(",")] if first else None


def gpu_info() -> dict | None:
    row = nvidia_smi("name,memory.total,driver_version")
    if not row or len(row) < 3:
        return None
    return {"name": row[0], "vram_total_mb": _to_int(row[1]), "driver": row[2]}


def _to_int(value: str) -> int | None:
    return int(value) if value.isdigit() else None


def vram_used_mb() -> int | None:
    row = nvidia_smi("memory.used")
    return _to_int(row[0]) if row else None


class VramSampler:
    """Amostra memory.used da GPU em thread; reporta pico e linha de base (MiB)."""

    def __init__(self) -> None:
        self.baseline = vram_used_mb()
        self.peak = self.baseline
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            used = vram_used_mb()
            if used is not None and (self.peak is None or used > self.peak):
                self.peak = used
            self._stop.wait(_VRAM_POLL_S)

    def __enter__(self) -> VramSampler:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=2)

    def summary(self) -> dict:
        delta = None if self.peak is None or self.baseline is None else self.peak - self.baseline
        return {"baseline_mb": self.baseline, "peak_mb": self.peak, "peak_delta_mb": delta}


def parse_list(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def ensure_safe_output(path: Path | None) -> Path | None:
    if path is None:
        return None
    resolved = path.expanduser().resolve()
    if "storage" in resolved.parts:
        raise SystemExit("--output não pode ficar sob storage/ (dados locais/ignorados).")
    return resolved


def environment(args: argparse.Namespace, audio_sha: str) -> dict:
    try:
        import faster_whisper

        fw_version = getattr(faster_whisper, "__version__", "unknown")
    except ImportError:
        fw_version = None
    return {
        "schema_version": SCHEMA_VERSION,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "faster_whisper": fw_version,
        "gpu": gpu_info(),
        "seed": args.seed,
        "audio": {"kind": "synthetic", "duration_s": args.duration, "sample_rate": SAMPLE_RATE, "sha256": audio_sha},
        "params": {"runs": args.runs, "beam_size": args.beam_size, "language": args.language, "vad_filter": False},
    }


def run_case(wav_path: Path, model_name: str, compute_type: str, args: argparse.Namespace) -> dict:
    """Mede uma combinação modelo x compute_type. Falhas (ex.: OOM) viram `error`, não abortam a matriz."""
    from faster_whisper import WhisperModel

    case: dict = {"model": model_name, "compute_type": compute_type, "device": args.device}
    try:
        with VramSampler() as vram:
            started = time.perf_counter()
            model = WhisperModel(model_name, device=args.device, compute_type=compute_type)
            case["load_s"] = round(time.perf_counter() - started, 3)
            timings = _time_runs(model, wav_path, args)
        del model
    except Exception as exc:  # noqa: BLE001 - OOM/CUDA/modelo ausente: registra e segue
        case["error"] = type(exc).__name__
        return case
    mean = statistics.mean(timings)
    case.update(
        {
            "latency_s": {
                "mean": round(mean, 3),
                "min": round(min(timings), 3),
                "runs": [round(t, 3) for t in timings],
            },
            "rtf": round(mean / args.duration, 4),
            "vram": vram.summary(),
        }
    )
    return case


def _time_runs(model, wav_path: Path, args: argparse.Namespace) -> list[float]:
    def once() -> float:
        started = time.perf_counter()
        segments, _info = model.transcribe(
            str(wav_path),
            language=args.language,
            beam_size=args.beam_size,
            vad_filter=False,
            condition_on_previous_text=False,
        )
        for _segment in segments:  # o gerador é preguiçoso: consumir mede o decode real
            pass
        return time.perf_counter() - started

    once()  # aquecimento (kernels/cuDNN), descartado
    return [once() for _ in range(args.runs)]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", default=DEFAULT_MODELS, help="lista separada por vírgula")
    parser.add_argument("--compute-types", default=DEFAULT_COMPUTE_TYPES, help="lista separada por vírgula")
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--duration", type=float, default=30.0, help="duração do áudio sintético (s)")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--beam-size", type=int, default=2)
    parser.add_argument("--language", default="pt")
    parser.add_argument("--seed", type=int, default=1234)
    parser.add_argument("--output", type=Path, default=None, help="arquivo JSON (fora de storage/); padrão stdout")
    parser.add_argument("--label", default="")
    parser.add_argument("--dry-run", action="store_true", help="não carrega modelos; não exige GPU")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.duration <= 0 or args.runs < 1:
        raise SystemExit("--duration deve ser > 0 e --runs >= 1.")
    output = ensure_safe_output(args.output)
    models, compute_types = parse_list(args.models), parse_list(args.compute_types)
    with tempfile.TemporaryDirectory(prefix="aurora-bench-") as tmp:
        wav_path = Path(tmp) / "synthetic.wav"
        audio_sha = synth_wav(wav_path, args.duration, args.seed)
        report = {"label": args.label, "dry_run": args.dry_run, "environment": environment(args, audio_sha)}
        if args.dry_run:
            report["plan"] = [{"model": m, "compute_type": c} for m in models for c in compute_types]
            report["results"] = []
            report["note"] = "dry-run: nenhum modelo carregado; sem medições."
        else:
            report["results"] = [run_case(wav_path, m, c, args) for m in models for c in compute_types]
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if output is None:
        print(text)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n", encoding="utf-8")
        print(f"escrito: {output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
