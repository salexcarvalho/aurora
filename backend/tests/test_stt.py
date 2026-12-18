from __future__ import annotations

from pathlib import Path

import pytest

from app.services import stt


def test_status_reports_missing_optional_engine(monkeypatch):
    monkeypatch.setattr(stt._settings, "local_stt_enabled", True)
    monkeypatch.setattr(stt, "_installed", lambda: False)

    result = stt.status()

    assert result["available"] is False
    assert result["engine"] == "unavailable"
    assert result["problems"]


def test_resolve_model_source_prefers_downloaded_snapshot(monkeypatch, tmp_path):
    snapshot = tmp_path / "models--Systran--faster-whisper-base" / "snapshots" / "revision-1"
    snapshot.mkdir(parents=True)
    (snapshot / "model.bin").write_bytes(b"model")
    (snapshot / "config.json").write_text("{}", encoding="utf-8")
    reference = snapshot.parents[1] / "refs" / "main"
    reference.parent.mkdir(parents=True)
    reference.write_text("revision-1", encoding="utf-8")
    monkeypatch.setattr(stt._settings, "local_stt_model", "base")
    monkeypatch.setattr(stt._settings, "local_stt_model_dir", str(tmp_path))

    assert stt._resolve_model_source() == str(snapshot)


@pytest.mark.asyncio
async def test_transcribe_deletes_temporary_audio(monkeypatch):
    monkeypatch.setattr(stt._settings, "local_stt_enabled", True)
    monkeypatch.setattr(stt._settings, "local_stt_max_audio_bytes", 1024)
    monkeypatch.setattr(stt, "_installed", lambda: True)

    async def fake_model():
        return object()

    seen_path: Path | None = None

    def fake_transcribe(_model, path: Path):
        nonlocal seen_path
        seen_path = path
        assert path.read_bytes() == b"audio"
        return stt.Transcription("olá aurora", "pt", 1.2)

    monkeypatch.setattr(stt, "_load_model", fake_model)
    monkeypatch.setattr(stt, "_transcribe_sync", fake_transcribe)

    result = await stt.transcribe(b"audio", suffix=".webm")

    assert result.text == "olá aurora"
    assert seen_path is not None and not seen_path.exists()


@pytest.mark.asyncio
async def test_stt_endpoint_rejects_unsupported_media_type(client):
    response = await client.post(
        "/api/stt/transcribe",
        content=b"not audio",
        headers={"Content-Type": "application/octet-stream"},
    )

    assert response.status_code == 415


@pytest.mark.asyncio
async def test_stt_endpoint_returns_normalized_transcription(client, monkeypatch):
    async def fake_transcribe(data: bytes, *, suffix: str):
        assert data == b"audio-block"
        assert suffix == ".webm"
        return stt.Transcription("abrir agenda", "pt", 0.8)

    monkeypatch.setattr(stt, "transcribe", fake_transcribe)
    response = await client.post(
        "/api/stt/transcribe",
        content=b"audio-block",
        headers={"Content-Type": "audio/webm;codecs=opus"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "text": "abrir agenda",
        "language": "pt",
        "duration_seconds": 0.8,
    }


# --- STT GPU (Tarefa D) -----------------------------------------------------


@pytest.fixture
def stt_runtime(monkeypatch, tmp_path):
    """Isola o estado global do módulo e instala um faster_whisper falso."""
    import sys
    import types

    created: list[dict] = []

    class FakeWhisperModel:
        def __init__(self, source, **kwargs):
            if kwargs["device"] == "cuda" and created_fail["cuda"]:
                raise RuntimeError("CUDA out of memory")
            created.append({"source": source, **kwargs})

    created_fail = {"cuda": False}
    fake_module = types.ModuleType("faster_whisper")
    fake_module.WhisperModel = FakeWhisperModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)
    monkeypatch.setattr(stt._settings, "local_stt_enabled", True)
    monkeypatch.setattr(stt._settings, "local_stt_model", "tiny")
    monkeypatch.setattr(stt._settings, "local_stt_model_dir", str(tmp_path))
    monkeypatch.setattr(stt._settings, "local_stt_compute_type", "")
    monkeypatch.setattr(stt._settings, "local_stt_cuda_fallback_cpu", True)
    monkeypatch.setattr(stt, "_installed", lambda: True)
    monkeypatch.setattr(stt, "_model", None)
    monkeypatch.setattr(stt, "_model_key", None)
    monkeypatch.setattr(stt, "_effective_runtime", None)
    monkeypatch.setattr(stt, "_fallback_reason", None)
    monkeypatch.setattr(stt, "_gpu_cache", None)
    monkeypatch.setattr(stt, "_latencies", stt.deque(maxlen=stt._LATENCY_WINDOW))
    return types.SimpleNamespace(created=created, fail=created_fail)


def test_auto_falls_back_to_cpu_when_cuda_unavailable(monkeypatch, stt_runtime, caplog):
    monkeypatch.setattr(stt._settings, "local_stt_device", "auto")
    monkeypatch.setattr(stt, "_cuda_unavailable_reason", lambda: "nenhuma GPU CUDA visível ao backend")

    with caplog.at_level("WARNING"):
        stt._load_model_sync()

    assert [c["device"] for c in stt_runtime.created] == ["cpu"]
    assert stt_runtime.created[0]["compute_type"] == "int8"
    assert stt._effective_runtime == ("cpu", "int8")
    assert "stt_cuda_unavailable" in caplog.text
    assert stt.status()["fallback_reason"] == "nenhuma GPU CUDA visível ao backend"


def test_auto_uses_cuda_with_float16_by_default(monkeypatch, stt_runtime):
    monkeypatch.setattr(stt._settings, "local_stt_device", "auto")
    monkeypatch.setattr(stt, "_cuda_unavailable_reason", lambda: None)

    stt._load_model_sync()

    assert [(c["device"], c["compute_type"]) for c in stt_runtime.created] == [("cuda", "float16")]
    assert stt._fallback_reason is None


def test_auto_falls_back_to_cpu_when_gpu_load_fails(monkeypatch, stt_runtime):
    monkeypatch.setattr(stt._settings, "local_stt_device", "auto")
    monkeypatch.setattr(stt, "_cuda_unavailable_reason", lambda: None)
    stt_runtime.fail["cuda"] = True

    stt._load_model_sync()

    assert [c["device"] for c in stt_runtime.created] == ["cpu"]
    assert "out of memory" in (stt._fallback_reason or "")


def test_explicit_cuda_failure_falls_back_to_cpu_and_logs_error(monkeypatch, stt_runtime, caplog):
    monkeypatch.setattr(stt._settings, "local_stt_device", "cuda")
    monkeypatch.setattr(stt, "_cuda_unavailable_reason", lambda: "bibliotecas CUDA ausentes")

    with caplog.at_level("ERROR"):
        stt._load_model_sync()

    assert [c["device"] for c in stt_runtime.created] == ["cpu"]
    assert any(record.levelname == "ERROR" for record in caplog.records)


def test_explicit_cuda_failure_raises_when_fallback_disabled(monkeypatch, stt_runtime):
    monkeypatch.setattr(stt._settings, "local_stt_device", "cuda")
    monkeypatch.setattr(stt._settings, "local_stt_cuda_fallback_cpu", False)
    monkeypatch.setattr(stt, "_cuda_unavailable_reason", lambda: "bibliotecas CUDA ausentes")

    with pytest.raises(stt.STTUnavailable):
        stt._load_model_sync()
    assert stt_runtime.created == []


def test_cpu_device_never_probes_cuda(monkeypatch, stt_runtime):
    monkeypatch.setattr(stt._settings, "local_stt_device", "cpu")

    def boom():
        raise AssertionError("não deveria testar CUDA")

    monkeypatch.setattr(stt, "_cuda_unavailable_reason", boom)

    stt._load_model_sync()

    assert [(c["device"], c["compute_type"]) for c in stt_runtime.created] == [("cpu", "int8")]


@pytest.mark.parametrize(
    ("device", "configured", "expected"),
    [
        ("cuda", "", "float16"),
        ("cuda", "auto", "float16"),
        ("cpu", "", "int8"),
        ("cpu", "default", "int8"),
        ("cuda", "int8_float16", "int8_float16"),
        ("cuda", "FLOAT32", "float32"),
        ("cpu", "float32", "float32"),
        ("cpu", "float16", "int8"),
    ],
)
def test_compute_type_defaults_per_device(monkeypatch, device, configured, expected):
    monkeypatch.setattr(stt._settings, "local_stt_compute_type", configured)

    assert stt._resolve_compute_type(device) == expected


def test_cuda_probe_reports_missing_libraries(monkeypatch):
    import sys
    import types

    fake_ct2 = types.ModuleType("ctranslate2")
    fake_ct2.get_cuda_device_count = lambda: 1
    monkeypatch.setitem(sys.modules, "ctranslate2", fake_ct2)
    monkeypatch.setattr(stt, "_missing_cuda_libs", lambda: ["libcudnn_ops.so.9"])

    reason = stt._cuda_unavailable_reason()

    assert reason is not None and "libcudnn_ops.so.9" in reason


def test_cuda_probe_reports_no_gpu(monkeypatch):
    import sys
    import types

    fake_ct2 = types.ModuleType("ctranslate2")
    fake_ct2.get_cuda_device_count = lambda: 0
    monkeypatch.setitem(sys.modules, "ctranslate2", fake_ct2)

    assert "nenhuma GPU" in (stt._cuda_unavailable_reason() or "")


def test_status_reports_runtime_gpu_and_latency(monkeypatch, stt_runtime):
    monkeypatch.setattr(stt._settings, "local_stt_device", "auto")
    monkeypatch.setattr(stt, "_cuda_unavailable_reason", lambda: None)
    gpu = {"name": "NVIDIA GeForce RTX 4050 Laptop GPU", "vram_total_mb": 6141, "vram_used_mb": 1395}
    monkeypatch.setattr(stt, "_query_gpu_nvml", lambda: gpu)
    stt._load_model_sync()
    stt._record_latency(0.5)
    stt._record_latency(1.5)

    result = stt.status()

    assert result["device"] == "cuda"
    assert result["device_requested"] == "auto"
    assert result["compute_type"] == "float16"
    assert result["model"] == "tiny"
    assert result["gpu"] == gpu
    assert result["avg_transcribe_ms"] == 1000.0
    assert result["transcribe_samples"] == 2
    assert result["model_loaded"] is True


def test_status_without_gpu_tools_returns_null_gpu(monkeypatch, stt_runtime):
    monkeypatch.setattr(stt, "_query_gpu_nvml", lambda: None)
    monkeypatch.setattr(stt.shutil, "which", lambda _name: None)
    monkeypatch.setattr(stt._settings, "local_stt_device", "cpu")

    result = stt.status()

    assert result["gpu"] is None
    assert result["avg_transcribe_ms"] is None
    assert result["device"] == "cpu"


def test_status_predicts_cpu_before_load_when_cuda_unavailable(monkeypatch, stt_runtime):
    monkeypatch.setattr(stt._settings, "local_stt_device", "auto")
    monkeypatch.setattr(stt, "_cuda_unavailable_reason", lambda: "nenhuma GPU CUDA visível ao backend")
    monkeypatch.setattr(stt, "_gpu_info", lambda: None)

    result = stt.status()

    assert (result["device"], result["compute_type"], result["model_loaded"]) == ("cpu", "int8", False)


def test_query_gpu_smi_parses_output(monkeypatch):
    monkeypatch.setattr(stt.shutil, "which", lambda _name: "/usr/bin/nvidia-smi")

    class Done:
        returncode = 0
        stdout = "NVIDIA GeForce RTX 4050 Laptop GPU, 6141, 1395\n"

    monkeypatch.setattr(stt.subprocess, "run", lambda *_a, **_k: Done())

    assert stt._query_gpu_smi() == {
        "name": "NVIDIA GeForce RTX 4050 Laptop GPU",
        "vram_total_mb": 6141,
        "vram_used_mb": 1395,
    }


def test_query_gpu_smi_never_raises(monkeypatch):
    import subprocess

    monkeypatch.setattr(stt.shutil, "which", lambda _name: "/usr/bin/nvidia-smi")

    def timeout(*_a, **_k):
        raise subprocess.TimeoutExpired("nvidia-smi", 2)

    monkeypatch.setattr(stt.subprocess, "run", timeout)

    assert stt._query_gpu_smi() is None


def test_latency_average_keeps_only_last_20(stt_runtime):
    for _ in range(5):
        stt._record_latency(100.0)
    for _ in range(20):
        stt._record_latency(1.0)

    avg_ms, samples = stt._latency_stats()

    assert samples == 20
    assert avg_ms == 1000.0


def test_transcribe_sync_records_latency(monkeypatch, stt_runtime, tmp_path):
    class Segment:
        text = " olá "

    class Info:
        duration = 1.0
        language = "pt"

    class FakeModel:
        def transcribe(self, _path, **_kwargs):
            return iter([Segment()]), Info()

    audio = tmp_path / "a.wav"
    audio.write_bytes(b"x")

    result = stt._transcribe_sync(FakeModel(), audio)

    assert result.text == "olá"
    assert stt._latency_stats()[1] == 1


@pytest.mark.asyncio
async def test_stt_status_endpoint_exposes_new_fields(client, monkeypatch):
    payload = {
        "enabled": True,
        "available": True,
        "engine": "faster-whisper",
        "model": "large-v3-turbo",
        "model_source": "large-v3-turbo",
        "device": "cuda",
        "device_requested": "cuda",
        "compute_type": "float16",
        "language": "pt",
        "model_loaded": True,
        "max_audio_bytes": 1024,
        "max_concurrency": 1,
        "beam_size": 2,
        "gpu": {"name": "RTX 4050", "vram_total_mb": 6141, "vram_used_mb": 3000},
        "avg_transcribe_ms": 420.5,
        "transcribe_samples": 3,
        "fallback_reason": None,
        "problems": [],
    }
    monkeypatch.setattr(stt, "status", lambda: payload)

    response = await client.get("/api/stt/status")

    assert response.status_code == 200
    body = response.json()
    assert body["device"] == "cuda"
    assert body["gpu"]["vram_total_mb"] == 6141
    assert body["avg_transcribe_ms"] == 420.5
    assert body["transcribe_samples"] == 3


def test_resolve_model_source_uses_faster_whisper_repository_map(monkeypatch, tmp_path):
    import sys
    import types

    fake_utils = types.ModuleType("faster_whisper.utils")
    fake_utils._MODELS = {"large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo"}
    monkeypatch.setitem(sys.modules, "faster_whisper.utils", fake_utils)
    snapshot = tmp_path / "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo" / "snapshots" / "rev"
    snapshot.mkdir(parents=True)
    (snapshot / "model.bin").write_bytes(b"model")
    (snapshot / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(stt._settings, "local_stt_model", "large-v3-turbo")
    monkeypatch.setattr(stt._settings, "local_stt_model_dir", str(tmp_path))

    assert stt._resolve_model_source() == str(snapshot)


@pytest.mark.asyncio
async def test_warmup_loads_model_and_runs_short_inference(monkeypatch):
    monkeypatch.setattr(stt._settings, "local_stt_enabled", True)
    monkeypatch.setattr(stt._settings, "local_stt_warmup", True)
    monkeypatch.setattr(stt, "_installed", lambda: True)
    seen: list[object] = []

    async def fake_load():
        return "modelo"

    monkeypatch.setattr(stt, "_load_model", fake_load)
    monkeypatch.setattr(stt, "_warmup_inference_sync", lambda model: seen.append(model))

    assert await stt.warmup() is True
    assert seen == ["modelo"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enabled", "warmup_flag", "installed"),
    [(False, True, True), (True, False, True), (True, True, False)],
)
async def test_warmup_skipped_when_disabled(monkeypatch, enabled, warmup_flag, installed):
    monkeypatch.setattr(stt._settings, "local_stt_enabled", enabled)
    monkeypatch.setattr(stt._settings, "local_stt_warmup", warmup_flag)
    monkeypatch.setattr(stt, "_installed", lambda: installed)
    calls: list[str] = []

    async def fake_load():
        calls.append("load")

    monkeypatch.setattr(stt, "_load_model", fake_load)

    assert await stt.warmup() is False
    assert calls == []


@pytest.mark.asyncio
async def test_warmup_failure_only_logs_warning(monkeypatch, caplog):
    monkeypatch.setattr(stt._settings, "local_stt_enabled", True)
    monkeypatch.setattr(stt._settings, "local_stt_warmup", True)
    monkeypatch.setattr(stt, "_installed", lambda: True)

    async def broken_load():
        raise RuntimeError("segredo-do-caminho /tmp/audio.wav")

    monkeypatch.setattr(stt, "_load_model", broken_load)

    with caplog.at_level("WARNING", logger=stt.logger.name):
        assert await stt.warmup() is False

    assert any(record.getMessage() == "stt_warmup_failed" for record in caplog.records)
    assert "segredo-do-caminho" not in caplog.text


def test_warmup_inference_consumes_segments_without_vad():
    pytest.importorskip("numpy")
    captured: dict = {}

    class FakeModel:
        def transcribe(self, audio, **kwargs):
            captured["samples"] = len(audio)
            captured["kwargs"] = kwargs
            return iter(["seg"]), object()

    stt._warmup_inference_sync(FakeModel())

    assert captured["samples"] == stt._WARMUP_SAMPLES
    assert captured["kwargs"]["vad_filter"] is False
    assert captured["kwargs"]["beam_size"] == 1


def test_instantiate_model_passes_cpu_threads(monkeypatch):
    monkeypatch.setattr(stt._settings, "local_stt_cpu_threads", 6)
    received: dict = {}

    def fake_cls(source, **kwargs):
        received.update(kwargs)
        return object()

    stt._instantiate_model(fake_cls, "base", "cpu", "int8")

    assert received["cpu_threads"] == 6


@pytest.mark.asyncio
async def test_boot_voice_warmup_calls_stt_and_swallows_errors(monkeypatch):
    from app import main

    calls: list[str] = []

    async def stt_warmup():
        calls.append("stt")
        raise RuntimeError("falha")

    monkeypatch.setattr(main.stt_service, "warmup", stt_warmup)

    await main._warm_voice_services()

    assert calls == ["stt"]


def test_collapse_repeats_colapsa_loop_do_whisper():
    assert stt.collapse_repeats("Abra Abra Abra Abra Abra Abra Abra") == "Abra"
    assert stt.collapse_repeats("abra, Abra! abra o navegador") == "abra, o navegador"
    assert stt.collapse_repeats("abra o navegador navegador navegador") == "abra o navegador"
    assert stt.collapse_repeats("abra o google abra o google abra o google e feche") == "abra o google e feche"


def test_collapse_repeats_preserva_fala_normal():
    assert stt.collapse_repeats("não, não precisa") == "não, não precisa"
    assert stt.collapse_repeats("um dois três um dois") == "um dois três um dois"
    assert stt.collapse_repeats("") == ""


def test_transcribe_sync_aplica_protecoes_anti_loop(monkeypatch, stt_runtime, tmp_path):
    captured = {}

    class Segment:
        text = "Abra Abra Abra Abra"

    class Info:
        duration = 1.0
        language = "pt"

    class FakeModel:
        def transcribe(self, _path, **kwargs):
            captured.update(kwargs)
            return iter([Segment()]), Info()

    audio = tmp_path / "a.wav"
    audio.write_bytes(b"x")

    result = stt._transcribe_sync(FakeModel(), audio)

    assert result.text == "Abra"
    assert captured["compression_ratio_threshold"] == stt._settings.local_stt_compression_ratio_threshold
    assert captured["repetition_penalty"] > 1.0
    assert captured["no_repeat_ngram_size"] >= 3
    assert captured["temperature"][0] == 0.0 and len(captured["temperature"]) > 1
    assert captured["word_timestamps"] is True and captured["hallucination_silence_threshold"] > 0


def test_anti_loop_sem_silencio_nao_liga_word_timestamps(monkeypatch):
    monkeypatch.setattr(stt._settings, "local_stt_hallucination_silence_seconds", 0.0)
    options = stt._anti_loop_options()
    assert options["word_timestamps"] is False and options["hallucination_silence_threshold"] is None


@pytest.mark.asyncio
async def test_boot_claude_cli_warmup_does_not_block_nor_fail_boot(monkeypatch):
    import asyncio

    from app import main

    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_warmup():
        started.set()
        await release.wait()
        raise RuntimeError("CLI ausente")

    monkeypatch.setattr(main.claude_cli, "warmup", slow_warmup)

    task = asyncio.create_task(main._warm_claude_cli())  # lifespan só agenda a task: não espera
    await asyncio.wait_for(started.wait(), timeout=1)
    assert not task.done()

    release.set()
    await task  # erro engolido (return_exceptions): boot nunca falha
