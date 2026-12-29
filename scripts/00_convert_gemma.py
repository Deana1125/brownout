"""Convert Google's public Gemma 3 checkpoint (gs://gemma-data) to a local
transformers folder. Weights are never redistributed by this repository; use is
subject to the Gemma Terms of Use: https://ai.google.dev/gemma/terms
"""
import argparse
import re
from pathlib import Path

import jax
import numpy as np
import orbax.checkpoint as ocp
import torch
from transformers import Gemma3ForCausalLM, Gemma3TextConfig

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("src", type=Path)
ap.add_argument("dst", type=Path)
a = ap.parse_args()

ckpt = ocp.PyTreeCheckpointer()
tree = ckpt.metadata(a.src.absolute()).item_metadata.tree
to_np = jax.tree_util.tree_map(lambda _: ocp.RestoreArgs(restore_type=np.ndarray), tree)
raw = ckpt.restore(a.src.absolute(), restore_args=to_np)

sd = {}
norms = {"pre_attention_norm": "input_layernorm", "post_attention_norm": "post_attention_layernorm",
         "pre_ffw_norm": "pre_feedforward_layernorm", "post_ffw_norm": "post_feedforward_layernorm",
         "attn/_query_norm": "self_attn.q_norm", "attn/_key_norm": "self_attn.k_norm"}
for key in list(raw):
    leaf = raw.pop(key)
    arr = np.asarray(next(iter(leaf.values())))  # bfloat16, reinterpreted without widening
    x = torch.from_numpy(arr.view(np.uint16).copy()).view(torch.bfloat16)
    m = re.match(r"transformer/layer_(\d+)/(.*)", key)
    if not m:
        sd["model.embed_tokens.weight" if "embedder" in key else "model.norm.weight"] = x
        continue
    pre, part = f"model.layers.{m[1]}.", m[2]
    if part in norms:
        sd[pre + norms[part] + ".weight"] = x
    elif part == "attn/q_einsum":  # (heads, d, head_dim)
        sd[pre + "self_attn.q_proj.weight"] = x.permute(0, 2, 1).reshape(-1, x.shape[1])
    elif part == "attn/kv_einsum":  # (2, kv_heads, d, head_dim)
        for i, n in enumerate("kv"):
            sd[pre + f"self_attn.{n}_proj.weight"] = x[i].permute(0, 2, 1).reshape(-1, x.shape[2])
    elif part == "attn/attn_vec_einsum":  # (heads, head_dim, d)
        sd[pre + "self_attn.o_proj.weight"] = x.reshape(-1, x.shape[2]).T
    elif part == "mlp/gating_einsum":  # (2, hidden, d)
        sd[pre + "mlp.gate_proj.weight"], sd[pre + "mlp.up_proj.weight"] = x[0], x[1]
    elif part == "mlp/linear":  # (hidden, d)
        sd[pre + "mlp.down_proj.weight"] = x.T
    else:
        raise KeyError(key)

layers = 1 + max(int(k.split(".")[2]) for k in sd if ".layers." in k)
vocab, d = sd["model.embed_tokens.weight"].shape
cfg = Gemma3TextConfig(
    vocab_size=vocab, hidden_size=d, num_hidden_layers=layers,
    intermediate_size=sd["model.layers.0.mlp.gate_proj.weight"].shape[0],
    num_attention_heads=4, num_key_value_heads=1, head_dim=256, query_pre_attn_scalar=256,
    sliding_window=512, max_position_embeddings=32768, tie_word_embeddings=True,
    layer_types=["full_attention" if (i + 1) % 6 == 0 else "sliding_attention" for i in range(layers)],
    rope_parameters={"full_attention": {"rope_type": "default", "rope_theta": 1e6},
                     "sliding_attention": {"rope_type": "default", "rope_theta": 1e4}})
sd = {k: v.contiguous() for k, v in sd.items()}
model = Gemma3ForCausalLM._from_config(cfg, dtype=torch.bfloat16)
missing, unexpected = model.load_state_dict(sd, strict=False)
assert not unexpected and set(missing) <= {"lm_head.weight"}, (missing, unexpected)
model.tie_weights()
model.save_pretrained(a.dst)
print("saved", a.dst, sum(p.numel() for p in model.parameters()) / 1e6, "M parameters")
