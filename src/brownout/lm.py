"""Run Gemma 3 with its weights held in simulated low-voltage SRAM."""

from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import torch

from .faults import Scheme, read_back

EOS = [1, 106]


def cpu_dtype() -> torch.dtype:
    """bfloat16 where the CPU has instructions for it, float32 where it would be emulated.

    The stored int8 weights and their errors are the same either way.
    """
    info = Path("/proc/cpuinfo")
    return torch.bfloat16 if info.exists() and "amx_bf16" in info.read_text() else torch.float32


class SramModel:
    """Every weight matrix, embedding table included, lives in int8 SRAM.

    Norm scales (0.01% of parameters) stay in reliable storage.
    """

    def __init__(self, folder: Path, tokenizer: Path):
        import sentencepiece as spm
        from transformers import Gemma3ForCausalLM

        self.tok = spm.SentencePieceProcessor(str(tokenizer))
        self.model = Gemma3ForCausalLM.from_pretrained(folder, dtype=cpu_dtype()).eval()
        self.store = []
        for name, p in self.model.named_parameters():
            if p.ndim != 2:
                continue
            w = p.data.float()
            scale = w.abs().amax(1, keepdim=True).clamp_min(1e-12) / 127
            self.store.append((name, p, torch.round(w / scale).to(torch.int8).numpy(), scale))
        self.weights = sum(q.size for _, _, q, _ in self.store)

    def power_on(self, p: float, scheme: Scheme = Scheme(), seed: int = 0, aim: dict[str, np.ndarray | None] | None = None) -> None:
        """Load the weights through SRAM whose cells fail with probability p.

        aim limits the protection: it maps a matrix name to the columns to
        protect, or to None for the whole matrix. Matrices left out are bare.
        """
        def load(job: tuple) -> None:
            i, (name, param, q, scale) = job
            here, columns = (scheme, None) if aim is None else (scheme, aim[name]) if name in aim else (Scheme(0, scheme.sign_mag), None)
            seen = read_back(q, p, here, np.random.default_rng([seed, i]), columns)
            param.data.copy_(torch.from_numpy(seen).to(param.dtype).mul_(scale.to(param.dtype)))

        with ThreadPoolExecutor(3) as ex:
            list(ex.map(load, enumerate(self.store)))

    def chat_ids(self, text: str) -> list[int]:
        return [2] + self.tok.encode(f"<start_of_turn>user\n{text}<end_of_turn>\n<start_of_turn>model\n")

    @torch.inference_mode()
    def perplexity(self, ids: torch.Tensor) -> float:
        hidden = self.model.model(ids).last_hidden_state[:, :-1]
        # One row at a time: the full logit tensor would take 8 GB.
        nll = torch.stack([torch.nn.functional.cross_entropy(self.model.lm_head(h).float(), t)
                           for h, t in zip(hidden, ids[:, 1:])]).mean()
        return math.exp(min(float(torch.nan_to_num(nll, nan=50.0)), 50.0))

    @torch.inference_mode()
    def generate(self, prompts: list[str], max_new_tokens: int) -> list[str]:
        seqs = [self.chat_ids(p) for p in prompts]
        n = max(map(len, seqs))
        ids = torch.tensor([[0] * (n - len(s)) + s for s in seqs])
        mask = torch.tensor([[0] * (n - len(s)) + [1] * len(s) for s in seqs])
        out = self.model.generate(input_ids=ids, attention_mask=mask, max_new_tokens=max_new_tokens,
                                  do_sample=False, eos_token_id=EOS, pad_token_id=0)
        texts = []
        for row in out[:, n:].tolist():
            for stop in (*EOS, 0):
                if stop in row:
                    row = row[:row.index(stop)]
            texts.append(self.tok.decode(row))
        return texts


def abstracts(m: SramModel, corpus: Path, rows: int = 16, length: int = 256) -> torch.Tensor:
    """First SciFact abstracts long enough to fill a row, each starting with <bos>."""
    out = []
    with corpus.open() as f:
        for line in f:
            d = json.loads(line)
            ids = m.tok.encode(d["title"] + " " + " ".join(d["abstract"]))
            if len(ids) >= length - 1:
                out.append([2] + ids[:length - 1])
            if len(out) == rows:
                return torch.tensor(out)
    raise ValueError("corpus too small")
