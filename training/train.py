"""Standalone QLoRA/LoRA fine-tuning CLI worker and Cloud Training script exporter."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any


def render_cloud_qlora_script(
    *,
    base_model: str,
    output_model_name: str,
    training_method: str,
    hyperparameters: dict[str, Any],
) -> str:
    """Return a clean, self-contained QLoRA training script for cloud GPU environments."""
    hp = hyperparameters
    hf_base = "Qwen/Qwen3-8B" if "qwen3" in base_model.lower() else base_model
    return f'''"""TruthGuard QLoRA Cloud Fine-Tuning Script ({training_method}).

Run on a Linux/CUDA GPU host (16+ GB VRAM, e.g. Colab A100/T4, RunPod, Lambda):
  pip install torch transformers peft trl bitsandbytes datasets accelerate
  python train_truthguard_qlora.py --train train.jsonl --out ./artifacts/{output_model_name}
"""

import argparse
import json
from pathlib import Path
import torch
from datasets import load_dataset
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, TrainingArguments
from trl import SFTTrainer

BASE_MODEL = "{hf_base}"

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", required=True)
    parser.add_argument("--val", required=False)
    parser.add_argument("--out", default="./artifacts/{output_model_name}")
    args = parser.parse_args()

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU required for Qwen3 8B QLoRA training.")

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
    ) if "{training_method}" == "QLoRA" else None

    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL,
        quantization_config=bnb_config,
        device_map="auto",
        trust_remote_code=True,
    )
    if bnb_config is not None:
        model = prepare_model_for_kbit_training(model)

    lora_config = LoraConfig(
        r={hp.get("lora_rank", 16)},
        lora_alpha={hp.get("lora_alpha", 32)},
        lora_dropout={hp.get("lora_dropout", 0.05)},
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
    )
    model = get_peft_model(model, lora_config)

    data_files = {{"train": args.train}}
    if args.val and Path(args.val).exists() and Path(args.val).stat().st_size > 0:
        data_files["validation"] = args.val
    dataset = load_dataset("json", data_files=data_files)

    def format_chat(example):
        return {{"text": tokenizer.apply_chat_template(example["messages"], tokenize=False)}}

    dataset = dataset.map(format_chat)

    train_args = TrainingArguments(
        output_dir=args.out,
        num_train_epochs={hp.get("num_epochs", 3)},
        per_device_train_batch_size={hp.get("batch_size", 2)},
        gradient_accumulation_steps={hp.get("gradient_accumulation_steps", 8)},
        learning_rate={hp.get("learning_rate", 2e-4)},
        warmup_ratio={hp.get("warmup_ratio", 0.05)},
        weight_decay={hp.get("weight_decay", 0.01)},
        logging_steps=5,
        save_steps={hp.get("save_steps", 50)},
        eval_strategy="steps" if "validation" in dataset else "no",
        eval_steps={hp.get("eval_steps", 25)},
        bf16=torch.cuda.is_bf16_supported(),
        fp16=not torch.cuda.is_bf16_supported(),
        seed={hp.get("seed", 42)},
        report_to="none",
    )

    trainer = SFTTrainer(
        model=model,
        args=train_args,
        train_dataset=dataset["train"],
        eval_dataset=dataset.get("validation"),
        max_seq_length={hp.get("max_seq_length", 2048)},
        dataset_text_field="text",
    )
    trainer.train()
    trainer.save_model(args.out)
    tokenizer.save_pretrained(args.out)
    print(json.dumps({{"status": "completed", "artifact_dir": args.out}}))

if __name__ == "__main__":
    main()
'''


def _run_worker(config_path: Path) -> int:
    """Execute actual HF Transformers + PEFT + TRL QLoRA training in isolated worker process."""
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    status_path = Path(cfg["status_path"])
    metrics_path = Path(cfg["metrics_path"])
    logs_path = Path(cfg["logs_path"])
    cancel_flag = Path(cfg["cancel_flag"])
    artifact_dir = Path(cfg["artifact_dir"])
    artifact_dir.mkdir(parents=True, exist_ok=True)

    def log_event(level: str, message: str) -> None:
        entry = {"ts": time.time(), "level": level, "message": message}
        with logs_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def write_status(payload: dict[str, Any]) -> None:
        status_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    try:
        import torch  # type: ignore[import-not-found]
        from datasets import load_dataset  # type: ignore[import-not-found]
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training  # type: ignore[import-not-found]
        from transformers import (  # type: ignore[import-not-found]
            AutoModelForCausalLM,
            AutoTokenizer,
            BitsAndBytesConfig,
            TrainerCallback,
            TrainingArguments,
        )
        from trl import SFTTrainer  # type: ignore[import-not-found]
    except Exception as exc:
        msg = f"Required ML packages unavailable in worker: {exc}"
        log_event("ERROR", msg)
        write_status({"status": "FAILED", "error_message": msg})
        return 2

    if not torch.cuda.is_available():
        msg = "CUDA GPU not available on worker host. Qwen3 8B training aborted safely."
        log_event("ERROR", msg)
        write_status({"status": "FAILED", "error_message": msg})
        return 3

    hp = cfg["hyperparameters"]
    base_model = cfg["hf_base_model"]
    log_event("INFO", f"Loading tokenizer and {base_model} for {cfg['training_method']}...")

    tokenizer = AutoTokenizer.from_pretrained(base_model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    bnb_config = (
        BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.bfloat16
            if torch.cuda.is_bf16_supported()
            else torch.float16,
        )
        if cfg["training_method"] == "QLoRA"
        else None
    )

    model = AutoModelForCausalLM.from_pretrained(
        base_model,
        quantization_config=bnb_config,
        device_map="auto",
        trust_remote_code=True,
    )
    if bnb_config is not None:
        model = prepare_model_for_kbit_training(model)

    lora_cfg = LoraConfig(
        r=int(hp["lora_rank"]),
        lora_alpha=int(hp["lora_alpha"]),
        lora_dropout=float(hp["lora_dropout"]),
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
    )
    model = get_peft_model(model, lora_cfg)

    data_files = {"train": cfg["train_path"]}
    if (
        cfg.get("val_path")
        and Path(cfg["val_path"]).exists()
        and Path(cfg["val_path"]).stat().st_size > 0
    ):
        data_files["validation"] = cfg["val_path"]
    ds = load_dataset("json", data_files=data_files)
    ds = ds.map(lambda ex: {"text": tokenizer.apply_chat_template(ex["messages"], tokenize=False)})

    start_time = time.monotonic()

    class ProgressCallback(TrainerCallback):
        def on_log(self, args, state, control, logs=None, **kwargs):
            if cancel_flag.exists():
                control.should_training_stop = True
                log_event("WARNING", "Cancellation flag detected; stopping safely.")
                return
            if not logs:
                return
            vram_mb = (
                round(torch.cuda.max_memory_allocated(0) / (1024 * 1024), 1)
                if torch.cuda.is_available()
                else None
            )
            elapsed = round(time.monotonic() - start_time, 2)
            eta = (
                round(
                    elapsed * (state.max_steps - state.global_step) / max(1, state.global_step), 2
                )
                if state.global_step > 0 and state.max_steps > state.global_step
                else None
            )
            pt = {
                "epoch": int(round(state.epoch or 0)),
                "step": int(state.global_step),
                "total_steps": int(state.max_steps),
                "training_loss": logs.get("loss"),
                "validation_loss": logs.get("eval_loss"),
                "learning_rate": logs.get("learning_rate"),
                "gpu_memory_mb": vram_mb,
                "elapsed_seconds": elapsed,
                "eta_seconds": eta,
            }
            with metrics_path.open("a", encoding="utf-8") as mf:
                mf.write(json.dumps(pt) + "\n")
            write_status({"status": "RUNNING", **pt})

    train_args = TrainingArguments(
        output_dir=str(artifact_dir),
        num_train_epochs=int(hp["num_epochs"]),
        per_device_train_batch_size=int(hp["batch_size"]),
        gradient_accumulation_steps=int(hp["gradient_accumulation_steps"]),
        learning_rate=float(hp["learning_rate"]),
        warmup_ratio=float(hp["warmup_ratio"]),
        weight_decay=float(hp["weight_decay"]),
        logging_steps=1,
        save_steps=int(hp["save_steps"]),
        eval_strategy="steps" if "validation" in ds else "no",
        eval_steps=int(hp["eval_steps"]),
        bf16=torch.cuda.is_bf16_supported(),
        fp16=not torch.cuda.is_bf16_supported(),
        seed=int(hp["seed"]),
        report_to="none",
    )
    trainer = SFTTrainer(
        model=model,
        args=train_args,
        train_dataset=ds["train"],
        eval_dataset=ds.get("validation"),
        max_seq_length=int(hp["max_seq_length"]),
        dataset_text_field="text",
        callbacks=[ProgressCallback()],
    )
    trainer.train()
    if cancel_flag.exists():
        write_status(
            {"status": "CANCELLED", "elapsed_seconds": round(time.monotonic() - start_time, 2)}
        )
        return 0

    trainer.save_model(str(artifact_dir))
    tokenizer.save_pretrained(str(artifact_dir))
    log_event("INFO", f"Saved trained LoRA adapter artifacts to {artifact_dir}")
    write_status(
        {"status": "COMPLETED", "elapsed_seconds": round(time.monotonic() - start_time, 2)}
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="TruthGuard QLoRA Worker")
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    return _run_worker(Path(args.config))


if __name__ == "__main__":
    sys.exit(main())
