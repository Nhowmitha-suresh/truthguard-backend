"""Validated LoRA merge, GGUF/Modelfile export, and Ollama deployment helpers."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from app.config import Settings


def render_modelfile(model_source_path: str, *, base_model: str = "qwen3:8b") -> str:
    """Generate a TruthGuard Modelfile preserving Qwen3 formatting and low temperature."""
    return (
        f"FROM {model_source_path}\n\n"
        "PARAMETER temperature 0.0\n"
        "PARAMETER num_ctx 4096\n"
        'SYSTEM """You are TruthGuard, a grounded legal and policy verification assistant. '
        "Only cite supplied evidence, respect dates and authority scope, and abstain when "
        'uncertain."""\n'
    )


def prepare_ollama_export(
    settings: Settings,
    *,
    artifact_dir: Path,
    ollama_tag: str,
    base_model: str,
) -> tuple[Path, bool, str]:
    """Validate artifacts, write Modelfile, and register in Ollama if merged weights exist.

    Hugging Face LoRA adapters cannot be passed directly to Ollama `FROM` without merging to
    Safetensors/GGUF first. This helper checks explicitly before invoking `ollama create`.
    """
    export_dir = artifact_dir / "ollama_export"
    export_dir.mkdir(parents=True, exist_ok=True)
    modelfile_path = export_dir / "Modelfile"

    gguf_files = list(artifact_dir.glob("*.gguf")) + list(export_dir.glob("*.gguf"))
    merged_dir = artifact_dir / "merged_model"

    if gguf_files:
        source_ref = str(gguf_files[0])
    elif merged_dir.exists() and any(merged_dir.glob("*.safetensors")):
        source_ref = str(merged_dir)
    else:
        # Write Modelfile template pointing to required GGUF/merged path for documentation,
        # but fail-closed on automatic Ollama registration.
        modelfile_path.write_text(
            render_modelfile("./merged_model.gguf", base_model=base_model),
            encoding="utf-8",
        )
        return (
            modelfile_path,
            False,
            "Merged Safetensors or GGUF weights not found in artifact directory. "
            "Merge LoRA weights with the base model and convert to GGUF before `ollama create`.",
        )

    modelfile_path.write_text(
        render_modelfile(source_ref, base_model=base_model),
        encoding="utf-8",
    )

    if shutil.which("ollama") is None:
        return (
            modelfile_path,
            False,
            "Ollama CLI is not installed on this host. Modelfile generated for manual deployment.",
        )

    proc = subprocess.run(
        ["ollama", "create", ollama_tag, "-f", str(modelfile_path)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        return (
            modelfile_path,
            False,
            f"ollama create failed: {proc.stderr.strip() or proc.stdout.strip()}",
        )
    return modelfile_path, True, f"Model '{ollama_tag}' registered cleanly in Ollama."
