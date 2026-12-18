"""Reconhecimento de fala local opcional com faster-whisper.

O módulo não importa nem carrega o modelo na importação. O carregamento acontece em
background no startup (`warmup`, controlado por LOCAL_STT_WARMUP) ou, no pior caso, no
primeiro uso; o modelo é um singleton reutilizado entre requisições.
"""

from __future__ import annotations

import asyncio
import ctypes
import importlib.util
import logging
import shutil
import subprocess
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from app.config import get_settings

_settings = get_settings()
logger = logging.getLogger(__name__)
_model = None
_model_key: tuple[str, str, str, str] | None = None
_model_lock = asyncio.Lock()
_transcription_semaphore = asyncio.Semaphore(max(1, _settings.local_stt_max_concurrency))

# Device/compute type efetivos do modelo carregado (podem diferir do configurado
# quando "auto" ou "cuda" caem para CPU).
_effective_runtime: tuple[str, str] | None = None
_fallback_reason: str | None = None

# Duração (s) das últimas transcrições; escrito em thread de worker, lido no status.
_LATENCY_WINDOW = 20
_latencies: deque[float] = deque(maxlen=_LATENCY_WINDOW)
_latencies_lock = threading.Lock()

_GPU_ONLY_COMPUTE_TYPES = frozenset({"float16", "bfloat16", "int8_float16", "int8_bfloat16"})
_AUTO_COMPUTE_TYPES = frozenset({"", "auto", "default"})
# ctranslate2 4.x exige CUDA 12 + cuDNN 9. Faltando uma delas, o carregamento pode
# abortar o processo em código nativo; por isso testamos antes de pedir "cuda".
_CUDA_LIBS = ("libcublas.so.12", "libcudnn_ops.so.9")
_GPU_QUERY_TIMEOUT_SECONDS = 2.0
_WARMUP_SAMPLES = 16000  # 1 s de silêncio a 16 kHz
_GPU_CACHE_TTL_SECONDS = 5.0
_gpu_cache: tuple[float, dict | None] | None = None
_gpu_cache_lock = threading.Lock()
# Reexecução com temperatura maior quando a decodificação falha nos limiares (compressão/log-prob).
_FALLBACK_TEMPERATURES = (0.0, 0.2, 0.4, 0.6)
_MAX_REPEAT_BLOCK = 3
_MIN_REPEATS = 3


class STTUnavailable(RuntimeError):
    pass


class STTTimeout(RuntimeError):
    pass


class STTInvalidAudio(RuntimeError):
    pass


@dataclass(frozen=True)
class Transcription:
    text: str
    language: str
    duration_seconds: float


def _installed() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def _requested_device() -> str:
    value = (_settings.local_stt_device or "auto").strip().lower()
    if value not in {"auto", "cuda", "cpu"}:
        logger.warning("stt_device_invalid", extra={"value": value, "using": "auto"})
        return "auto"
    return value


def _missing_cuda_libs() -> list[str]:
    missing: list[str] = []
    for name in _CUDA_LIBS:
        try:
            ctypes.CDLL(name)
        except OSError:
            missing.append(name)
    return missing


def _cuda_unavailable_reason() -> str | None:
    """None quando a GPU CUDA pode ser usada; senão o motivo legível."""
    try:
        import ctranslate2

        device_count = int(ctranslate2.get_cuda_device_count())
    except Exception as exc:  # noqa: BLE001 - ctranslate2 ausente ou sem CUDA
        return f"ctranslate2 sem suporte CUDA ({type(exc).__name__})"
    if device_count < 1:
        return "nenhuma GPU CUDA visível ao backend"
    missing = _missing_cuda_libs()
    if missing:
        return f"bibliotecas CUDA ausentes: {', '.join(missing)} (veja LD_LIBRARY_PATH)"
    return None


def _resolve_compute_type(device: str) -> str:
    """float16 em cuda, int8 em cpu; valor explícito é respeitado."""
    explicit = (_settings.local_stt_compute_type or "").strip().lower()
    if explicit in _AUTO_COMPUTE_TYPES:
        return "float16" if device == "cuda" else "int8"
    if device == "cpu" and explicit in _GPU_ONLY_COMPUTE_TYPES:
        logger.warning("stt_compute_type_gpu_only", extra={"compute_type": explicit, "using": "int8"})
        return "int8"
    return explicit


def _predicted_runtime() -> tuple[str, str]:
    """Device/compute type que o próximo carregamento tende a usar (sem carregar)."""
    requested = _requested_device()
    if requested == "cpu" or not _installed():
        device = requested if requested != "auto" else "cpu"
    else:
        device = "cuda" if _cuda_unavailable_reason() is None else "cpu"
    return device, _resolve_compute_type(device)


def _query_gpu_nvml() -> dict | None:
    try:
        import pynvml
    except ImportError:
        return None
    try:
        pynvml.nvmlInit()
        try:
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            memory = pynvml.nvmlDeviceGetMemoryInfo(handle)
            name = pynvml.nvmlDeviceGetName(handle)
        finally:
            pynvml.nvmlShutdown()
    except Exception:  # noqa: BLE001 - NVML indisponível não pode derrubar o status
        return None
    return {
        "name": name.decode() if isinstance(name, bytes) else str(name),
        "vram_total_mb": int(memory.total // (1024 * 1024)),
        "vram_used_mb": int(memory.used // (1024 * 1024)),
    }


def _query_gpu_smi() -> dict | None:
    binary = shutil.which("nvidia-smi")
    if binary is None:
        return None
    try:
        completed = subprocess.run(  # noqa: S603 - binário resolvido por which, args fixos
            [binary, "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits", "-i", "0"],
            capture_output=True,
            text=True,
            timeout=_GPU_QUERY_TIMEOUT_SECONDS,
            check=False,
        )
        if completed.returncode != 0:
            return None
        name, total, used = [part.strip() for part in completed.stdout.splitlines()[0].split(",")]
        return {"name": name, "vram_total_mb": int(float(total)), "vram_used_mb": int(float(used))}
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def _gpu_info() -> dict | None:
    """Nome e VRAM da GPU 0 (pynvml, senão nvidia-smi, senão None); cache curto."""
    global _gpu_cache
    now = time.monotonic()
    with _gpu_cache_lock:
        if _gpu_cache is not None and now - _gpu_cache[0] < _GPU_CACHE_TTL_SECONDS:
            return _gpu_cache[1]
    info = _query_gpu_nvml() or _query_gpu_smi()
    with _gpu_cache_lock:
        _gpu_cache = (now, info)
    return info


def _record_latency(seconds: float) -> None:
    with _latencies_lock:
        _latencies.append(max(0.0, float(seconds)))


def _latency_stats() -> tuple[float | None, int]:
    with _latencies_lock:
        samples = list(_latencies)
    if not samples:
        return None, 0
    return round(sum(samples) / len(samples) * 1000, 1), len(samples)


def status() -> dict:
    problems: list[str] = []
    installed = _installed()
    if _settings.local_stt_enabled and not installed:
        problems.append("Extra faster-whisper não instalado na imagem do backend.")
    device, compute_type = _effective_runtime or _predicted_runtime()
    avg_ms, samples = _latency_stats()
    return {
        "enabled": _settings.local_stt_enabled,
        "available": bool(_settings.local_stt_enabled and installed),
        "engine": "faster-whisper" if installed else "unavailable",
        "model": _settings.local_stt_model,
        "model_source": str(_resolve_model_source()),
        "device": device,
        "device_requested": _requested_device(),
        "compute_type": compute_type,
        "language": _settings.local_stt_language,
        "model_loaded": _model is not None,
        "max_audio_bytes": _settings.local_stt_max_audio_bytes,
        "max_concurrency": max(1, _settings.local_stt_max_concurrency),
        "beam_size": _settings.local_stt_beam_size,
        "gpu": _gpu_info() if _settings.local_stt_enabled else None,
        "avg_transcribe_ms": avg_ms,
        "transcribe_samples": samples,
        "fallback_reason": _fallback_reason,
        "problems": problems,
    }


def _model_config() -> tuple[str, str, str, str]:
    return (
        _settings.local_stt_model,
        _settings.local_stt_device,
        _settings.local_stt_compute_type,
        str(_settings.local_stt_model_path),
    )


def _model_repository(model_name: str) -> str:
    """Repositório HF do modelo (ex.: large-v3-turbo vive em mobiuslabsgmbh, não em Systran)."""
    if "/" in model_name:
        return model_name
    try:
        from faster_whisper.utils import _MODELS

        mapped = _MODELS.get(model_name)
    except ImportError:
        mapped = None
    return mapped or f"Systran/faster-whisper-{model_name}"


def _resolve_model_source() -> str:
    """Usa o snapshot já baixado para não consultar o Hugging Face no boot."""
    configured = Path(_settings.local_stt_model).expanduser()
    if configured.is_dir():
        return str(configured)

    model_name = _settings.local_stt_model.strip()
    repository = _model_repository(model_name)
    cache_root = _settings.local_stt_model_path / f"models--{repository.replace('/', '--')}"
    reference = cache_root / "refs" / "main"
    if reference.is_file():
        revision = reference.read_text(encoding="utf-8").strip()
        snapshot = cache_root / "snapshots" / revision
        if (snapshot / "model.bin").is_file() and (snapshot / "config.json").is_file():
            return str(snapshot)

    snapshots = cache_root / "snapshots"
    if snapshots.is_dir():
        for snapshot in sorted(snapshots.iterdir(), reverse=True):
            if (snapshot / "model.bin").is_file() and (snapshot / "config.json").is_file():
                return str(snapshot)
    return model_name


def _instantiate_model(model_cls, source: str, device: str, compute_type: str):
    model_dir = _settings.local_stt_model_path
    return model_cls(
        source,
        device=device,
        compute_type=compute_type,
        download_root=str(model_dir),
        cpu_threads=_settings.local_stt_cpu_threads,
        local_files_only=source != _settings.local_stt_model,
    )


def _try_load_on_gpu(model_cls, source: str) -> tuple[object | None, str, str | None]:
    """Tenta carregar em cuda. Retorna (modelo|None, compute_type, motivo_da_falha)."""
    reason = _cuda_unavailable_reason()
    if reason is not None:
        return None, "", reason
    compute_type = _resolve_compute_type("cuda")
    try:
        return _instantiate_model(model_cls, source, "cuda", compute_type), compute_type, None
    except Exception as exc:  # noqa: BLE001 - OOM/driver/libs: cai para CPU
        return None, compute_type, f"falha ao carregar o modelo na GPU: {exc}"


def _handle_gpu_fallback(requested: str, reason: str | None) -> None:
    """auto: warning e segue em CPU. cuda explícito: erro no log e, se configurado, 503."""
    if requested == "cuda":
        logger.error("stt_cuda_unavailable", extra={"reason": reason, "fallback": "cpu"})
        if not _settings.local_stt_cuda_fallback_cpu:
            raise STTUnavailable(f"STT na GPU indisponível: {reason}")
        return
    logger.warning("stt_cuda_unavailable", extra={"reason": reason, "fallback": "cpu"})


def _load_model_sync():
    global _model, _model_key, _effective_runtime, _fallback_reason
    key = _model_config()
    if _model is not None and _model_key == key:
        return _model
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise STTUnavailable("STT local não está instalado no backend.") from exc
    _settings.local_stt_model_path.mkdir(parents=True, exist_ok=True)
    source = _resolve_model_source()
    requested = _requested_device()
    model, device, reason = None, "cpu", None
    compute_type = _resolve_compute_type("cpu")
    if requested != "cpu":
        model, gpu_compute_type, reason = _try_load_on_gpu(WhisperModel, source)
        if model is None:
            _handle_gpu_fallback(requested, reason)
        else:
            device, compute_type = "cuda", gpu_compute_type
    if model is None:
        model = _instantiate_model(WhisperModel, source, "cpu", compute_type)
    _model, _model_key = model, key
    _effective_runtime, _fallback_reason = (device, compute_type), reason
    logger.info(
        "stt_model_loaded", extra={"model": _settings.local_stt_model, "device": device, "compute_type": compute_type}
    )
    return _model


async def _load_model():
    async with _model_lock:
        return await asyncio.to_thread(_load_model_sync)


def _warmup_inference_sync(model) -> None:
    """Uma inferência curta sobre áudio silencioso para aquecer o encoder/decoder (sem VAD)."""
    import numpy as np

    silence = np.zeros(_WARMUP_SAMPLES, dtype=np.float32)
    segments, _info = model.transcribe(
        silence,
        language=_settings.local_stt_language or None,
        beam_size=1,
        vad_filter=False,
        condition_on_previous_text=False,
    )
    for _segment in segments:
        pass


async def warmup() -> bool:
    """Pré-carrega o modelo e aquece a inferência. Nunca propaga erro: só loga warning."""
    if not _settings.local_stt_enabled or not _settings.local_stt_warmup or not _installed():
        return False
    started = time.perf_counter()
    try:
        model = await _load_model()
        await asyncio.to_thread(_warmup_inference_sync, model)
    except Exception as exc:  # noqa: BLE001 - warm-up é best-effort; o primeiro uso real recarrega
        logger.warning("stt_warmup_failed", extra={"error_type": type(exc).__name__})
        return False
    logger.info("stt_warmup_done", extra={"elapsed_ms": round((time.perf_counter() - started) * 1000)})
    return True


def _anti_loop_options() -> dict:
    """Proteções do faster-whisper (1.2.x) contra loop/alucinação em áudio curto ou cortado."""
    silence = _settings.local_stt_hallucination_silence_seconds
    return {
        "temperature": _FALLBACK_TEMPERATURES,
        "compression_ratio_threshold": _settings.local_stt_compression_ratio_threshold,
        "log_prob_threshold": -1.0,
        "no_speech_threshold": 0.6,
        "repetition_penalty": _settings.local_stt_repetition_penalty,
        "no_repeat_ngram_size": _settings.local_stt_no_repeat_ngram_size,
        # hallucination_silence_threshold só age com timestamps por palavra.
        "word_timestamps": silence > 0,
        "hallucination_silence_threshold": silence if silence > 0 else None,
    }


def _word_key(word: str) -> str:
    return "".join(ch for ch in word.casefold() if ch.isalnum())


def _repeat_count(keys: list[str], start: int, size: int) -> int:
    """Quantas vezes seguidas o bloco `keys[start:start+size]` aparece a partir de `start`."""
    block = keys[start : start + size]
    count = 1
    while keys[start + count * size : start + (count + 1) * size] == block:
        count += 1
    return count


def collapse_repeats(text: str) -> str:
    """Colapsa palavra (ou trecho de até 3 palavras) repetida 3+ vezes seguidas numa só ocorrência.

    Ex.: "Abra Abra Abra Abra" -> "Abra". Repetição dupla ("não, não") é fala legítima e fica.
    """
    words = text.split()
    keys = [_word_key(word) for word in words]
    out: list[str] = []
    index = 0
    while index < len(words):
        step, size = 1, 1
        for candidate in range(1, _MAX_REPEAT_BLOCK + 1):
            repeats = _repeat_count(keys, index, candidate)
            if keys[index] and repeats >= _MIN_REPEATS:
                size, step = candidate, repeats * candidate
                break
        out.extend(words[index : index + size])
        index += step
    return " ".join(out)


def _transcribe_sync(model, path: Path) -> Transcription:
    started = time.perf_counter()
    try:
        segments, info = model.transcribe(
            str(path),
            language=_settings.local_stt_language or None,
            beam_size=_settings.local_stt_beam_size,
            vad_filter=_settings.local_stt_vad_enabled,
            vad_parameters={
                "threshold": _settings.local_stt_vad_threshold,
                "min_silence_duration_ms": _settings.local_stt_vad_min_silence_ms,
                "speech_pad_ms": _settings.local_stt_vad_speech_pad_ms,
            }
            if _settings.local_stt_vad_enabled
            else None,
            condition_on_previous_text=False,
            initial_prompt=_settings.local_stt_initial_prompt or None,
            **_anti_loop_options(),
        )
        text = collapse_repeats(
            " ".join(str(segment.text).strip() for segment in segments if str(segment.text).strip())
        )
        duration = float(getattr(info, "duration", 0.0) or 0.0)
        if not text and duration > 0.5 and _settings.local_stt_vad_enabled:
            # Sintoma de microfone fraco: chegou audio, o VAD comeu tudo. Sem
            # este aviso o sintoma aparece so como "o Aurora nao me ouve".
            logger.warning(
                "stt_vad_discarded_everything",
                extra={
                    "duration_seconds": round(duration, 2),
                    "vad_threshold": _settings.local_stt_vad_threshold,
                    "hint": "aumente o ganho do microfone ou baixe LOCAL_STT_VAD_THRESHOLD",
                },
            )
    except Exception as exc:  # noqa: BLE001 - erro externo convertido sem áudio/path
        raise STTInvalidAudio("Não foi possível reconhecer este bloco de áudio.") from exc
    _record_latency(time.perf_counter() - started)
    return Transcription(
        text=" ".join(text.split())[:2000],
        language=str(getattr(info, "language", None) or _settings.local_stt_language or "unknown")[:20],
        duration_seconds=max(0.0, float(getattr(info, "duration", 0.0) or 0.0)),
    )


async def transcribe(data: bytes, *, suffix: str) -> Transcription:
    if not _settings.local_stt_enabled:
        raise STTUnavailable("STT local está desabilitado.")
    if not _installed():
        raise STTUnavailable("STT local não está instalado no backend.")
    if not data:
        raise STTInvalidAudio("O bloco de áudio está vazio.")
    if len(data) > _settings.local_stt_max_audio_bytes:
        raise STTInvalidAudio("O bloco de áudio excede o limite configurado.")

    model = await _load_model()
    with tempfile.NamedTemporaryFile(prefix="aurora-stt-", suffix=suffix, delete=False) as tmp:
        tmp.write(data)
        path = Path(tmp.name)

    await _transcription_semaphore.acquire()
    task = asyncio.create_task(asyncio.to_thread(_transcribe_sync, model, path))
    deferred_cleanup = False
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=_settings.local_stt_timeout_seconds)
    except asyncio.TimeoutError as exc:
        deferred_cleanup = True

        def cleanup_when_finished(_task: asyncio.Task) -> None:
            path.unlink(missing_ok=True)
            _transcription_semaphore.release()

        task.add_done_callback(cleanup_when_finished)
        raise STTTimeout("O reconhecimento local excedeu o tempo limite.") from exc
    finally:
        if not deferred_cleanup:
            path.unlink(missing_ok=True)
            _transcription_semaphore.release()
