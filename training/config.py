"""Training configuration validation and hardware safety guards for QLoRA/LoRA."""

from __future__ import annotations

from app.schemas.ai_lab import EnvironmentDiagnosticResponse, TrainingHyperparameters


def validate_hyperparameters_for_hardware(
    params: TrainingHyperparameters,
    env: EnvironmentDiagnosticResponse,
    training_method: str,
) -> list[str]:
    """Return hardware-bound safety warnings or blockers without altering user parameters."""
    issues: list[str] = []
    if not env.cuda_available:
        issues.append(
            "No CUDA-capable GPU detected. Local 8B QLoRA training requires a CUDA GPU "
            "(16+ GB VRAM recommended); CPU training is impractical for Qwen3 8B."
        )
    elif env.gpu_memory_gb is not None:
        if training_method == "LoRA" and env.gpu_memory_gb < 24.0:
            issues.append(
                f"Detected {env.gpu_memory_gb:.1f} GB VRAM; full 16-bit LoRA requires >= 24 GB. "
                "Switch to 4-bit QLoRA."
            )
        elif training_method == "QLoRA" and env.gpu_memory_gb < 12.0:
            issues.append(
                f"Detected {env.gpu_memory_gb:.1f} GB VRAM (< 12 GB minimum for Qwen3 8B QLoRA) "
                f"at batch_size={params.batch_size}, max_seq_length={params.max_seq_length}."
            )
        if params.batch_size > 4 and params.max_seq_length >= 2048 and env.gpu_memory_gb < 24.0:
            issues.append(
                f"batch_size={params.batch_size}, seq={params.max_seq_length} risks OOM on "
                f"{env.gpu_memory_gb:.1f} GB VRAM. Lower batch_size and use grad accumulation."
            )
    if env.missing_requirements:
        issues.append(f"Missing packages/resources: {', '.join(env.missing_requirements)}.")
    return issues
