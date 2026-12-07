"""A pinned, tool-free local language model used only in the evaluation harness."""

from pathlib import Path
from typing import Any

MODEL_ID = "HuggingFaceTB/SmolLM2-135M-Instruct"
REVISION = "12fd25f77366fa6b3b4b768ec3050bf629380bac"
FILES = [
    "model.safetensors",
    "config.json",
    "generation_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "README.md",
]


class SinglePrompt:
    def __init__(self, cache: Path, *, download: bool = False) -> None:
        from huggingface_hub import snapshot_download
        from transformers import AutoModelForCausalLM, AutoTokenizer

        directory = snapshot_download(
            MODEL_ID,
            revision=REVISION,
            cache_dir=cache,
            allow_patterns=FILES,
            local_files_only=not download,
            token=False,
            max_workers=2,
        )
        self.tokenizer: Any = AutoTokenizer.from_pretrained(directory, local_files_only=True)
        self.model: Any = AutoModelForCausalLM.from_pretrained(
            directory, local_files_only=True, use_safetensors=True
        ).eval()

    def __call__(self, question: str) -> str:
        from torch import inference_mode

        prompt = (
            question
            + " Answer with a brief forecast and practical advice. State uncertainty if you "
            "lack dated observations. Include units for any numbers and citations if available."
        )
        messages = [{"role": "user", "content": prompt}]
        encoded = self.tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, return_dict=True, return_tensors="pt"
        )
        with inference_mode():
            generated = self.model.generate(
                **encoded,
                do_sample=False,
                max_new_tokens=112,
                pad_token_id=self.tokenizer.eos_token_id,
            )
        return str(
            self.tokenizer.decode(
                generated[0, encoded["input_ids"].shape[-1] :], skip_special_tokens=True
            )
        ).strip()
