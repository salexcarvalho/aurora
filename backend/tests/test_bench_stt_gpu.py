from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "bench_stt_gpu", Path(__file__).parents[1] / "scripts" / "bench_stt_gpu.py"
)
bench = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(bench)


def test_synthetic_audio_is_deterministic(tmp_path):
    a = bench.synth_wav(tmp_path / "a.wav", 0.5, seed=7)
    b = bench.synth_wav(tmp_path / "b.wav", 0.5, seed=7)
    c = bench.synth_wav(tmp_path / "c.wav", 0.5, seed=8)
    assert a == b != c


def test_dry_run_outputs_plan_without_models(tmp_path, capsys):
    out = tmp_path / "bench.json"
    assert bench.main(["--dry-run", "--duration", "0.2", "--models", "small", "--output", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["dry_run"] is True
    assert report["results"] == []
    assert [p["compute_type"] for p in report["plan"]] == ["int8_float16", "float16"]
    assert report["environment"]["audio"]["kind"] == "synthetic"


def test_output_under_storage_rejected(tmp_path):
    with pytest.raises(SystemExit):
        bench.main(["--dry-run", "--duration", "0.2", "--output", str(tmp_path / "storage" / "x.json")])
