"""Real host hardware, PyTorch/PEFT/TRL/BitsAndBytes/Unsloth, and Ollama endpoint diagnostics."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import platform
import shutil
import sys
from typing import Any

import httpx

from app.config import Settings
from app.schemas.ai_lab import EnvironmentDiagnosticResponse


def _pkg_version(name: str) -> str | None:
    if importlib.util.find_spec(name) is None:
        return None
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "installed"


def _probe_ollama(base_url: str) -> tuple[bool, list[str]]:
    """Probe the configured OpenAI-compatible Ollama endpoint without mutating anything."""
    models_url = f"{base_url.rstrip('/')}/models"
    try:
        resp = httpx.get(models_url, timeout=1.5)
        if resp.status_code == 200:
            payload = resp.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            names = [
                str(item["id"])
                for item in (data or [])
                if isinstance(item, dict) and item.get("id")
            ]
            return True, names
    except Exception:
        pass
    return False, []


def diagnose_training_environment(settings: Settings) -> EnvironmentDiagnosticResponse:
    """Inspect real system hardware, Python packages, and Ollama availability honestly."""
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    os_plat = platform.platform()
    cpu_cnt = os.cpu_count() or 1

    ram_gb: float | None = None
    try:
        import psutil  # type: ignore[import-untyped]

        ram_gb = round(psutil.virtual_memory().total / (1024**3), 2)
    except Exception:
        ram_gb = None

    torch_ver = _pkg_version("torch")
    transformers_ver = _pkg_version("transformers")
    peft_ok = importlib.util.find_spec("peft") is not None
    trl_ok = importlib.util.find_spec("trl") is not None
    bnb_ok = importlib.util.find_spec("bitsandbytes") is not None
    unsloth_ok = importlib.util.find_spec("unsloth") is not None
    datasets_ok = importlib.util.find_spec("datasets") is not None
    accel_ok = importlib.util.find_spec("accelerate") is not None

    cuda_ok = False
    gpu_name: str | None = None
    gpu_mem_gb: float | None = None
    if torch_ver is not None:
        try:
            import torch  # type: ignore[import-not-found]

            cuda_ok = bool(torch.cuda.is_available())
            if cuda_ok and torch.cuda.device_count() > 0:
                gpu_name = str(torch.cuda.get_device_name(0))
                props = torch.cuda.get_device_properties(0)
                gpu_mem_gb = round(props.total_memory / (1024**3), 2)
        except Exception:
            cuda_ok = False

    ollama_cli = shutil.which("ollama") is not None
    ollama_reachable, ollama_models = _probe_ollama(settings.LLM_BASE_URL)

    missing: list[str] = []
    guidance: list[str] = []

    if not cuda_ok:
        missing.append("NVIDIA CUDA GPU (16+ GB VRAM recommended for Qwen3 8B QLoRA)")
        guidance.append(
            "Local GPU training is unavailable on CPU-only hardware. Use Dataset Prep + "
            "Dry-Run here, then export the Cloud QLoRA Bundle for Colab, RunPod, or AWS."
        )
    if torch_ver is None:
        missing.append("torch")
    if transformers_ver is None:
        missing.append("transformers")
    if not peft_ok:
        missing.append("peft")
    if not trl_ok:
        missing.append("trl")
    if not datasets_ok:
        missing.append("datasets")
    if not accel_ok:
        missing.append("accelerate")
    if not bnb_ok:
        missing.append("bitsandbytes (required for 4-bit QLoRA quantization)")

    if missing:
        pkg_names = [m.split(" ")[0] for m in missing if not m.startswith("NVIDIA")]
        if pkg_names:
            guidance.append(
                f"To install missing ML training libraries cleanly in an ML environment: "
                f"pip install {' '.join(pkg_names)}"
            )

    if not ollama_reachable:
        guidance.append(
            f"Ollama endpoint ({settings.LLM_BASE_URL}) is currently offline; start Ollama "
            f"and run `ollama pull {settings.LLM_MODEL}` for live inference."
        )

    core_libs_ok = bool(
        torch_ver and transformers_ver and peft_ok and trl_ok and datasets_ok and accel_ok
    )
    if not cuda_ok or not core_libs_ok:
        status = "NOT_READY"
        summary = (
            "Environment cannot execute local Qwen3 8B QLoRA training directly on this host. "
            "Dataset validation, leakage-free splitting, dry-run checks, explainability, "
            "and Cloud QLoRA script export remain fully operational."
        )
    elif (gpu_mem_gb is not None and gpu_mem_gb < 14.0) or not bnb_ok or not ollama_reachable:
        status = "WARNING"
        summary = (
            "CUDA GPU and core libraries detected, with resource or deployment caveats "
            "(check VRAM headroom, bitsandbytes 4-bit support, or local Ollama status)."
        )
    else:
        status = "READY"
        summary = (
            f"CUDA GPU ({gpu_name}, {gpu_mem_gb} GB VRAM) and PyTorch/Transformers/PEFT/"
            "TRL/BitsAndBytes are installed and ready for local QLoRA fine-tuning."
        )

    return EnvironmentDiagnosticResponse(
        readiness_status=status,
        summary=summary,
        python_version=py_ver,
        os_platform=os_plat,
        cpu_count=cpu_cnt,
        system_ram_gb=ram_gb,
        cuda_available=cuda_ok,
        gpu_name=gpu_name,
        gpu_memory_gb=gpu_mem_gb,
        torch_version=torch_ver,
        transformers_version=transformers_ver,
        peft_available=peft_ok,
        trl_available=trl_ok,
        bitsandbytes_available=bnb_ok,
        unsloth_available=unsloth_ok,
        datasets_available=datasets_ok,
        accelerate_available=accel_ok,
        ollama_cli_available=ollama_cli,
        ollama_reachable=ollama_reachable,
        ollama_models=ollama_models,
        configured_base_url=settings.LLM_BASE_URL,
        configured_base_model=settings.LLM_MODEL,
        configured_execution_mode=settings.execution_mode.display_label,
        missing_requirements=missing,
        install_guidance=guidance,
        cloud_workflow_recommended=not cuda_ok,
    )


def hardware_snapshot_dict(env: EnvironmentDiagnosticResponse) -> dict[str, Any]:
    return env.model_dump(mode="json")
