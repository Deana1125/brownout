"""The hardware and the Python fault model must read identical weights."""
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from brownout.ecc import encode
from brownout.faults import Scheme, apply_cell_errors

RTL = Path(__file__).parents[1] / "rtl"
pytestmark = pytest.mark.skipif(not shutil.which("iverilog"), reason="needs Icarus Verilog")


def build(tmp: Path, *args: str) -> Path:
    exe = tmp / "sim"
    subprocess.run(["iverilog", "-g2012", "-o", exe, *args], cwd=RTL, check=True)
    return exe


def test_codec_exhaustive(tmp_path):
    exe = build(tmp_path, "tb_secded.sv", "secded_72_64.sv")
    out = subprocess.run([exe], capture_output=True, text=True, check=True).stdout
    assert "singles=1440 doubles=51120 fails=0" in out


@pytest.mark.parametrize("top", [2, 4, 8])
def test_read_path_matches_fault_model(tmp_path, top):
    rng = np.random.default_rng(top)
    lines, per, words = 2000, 64 // top, top // 2
    raw = rng.integers(0, 256, lines * 32).astype(np.uint8)
    # Codeword bit i*top+b is weight i, bit 7-b.
    bits = np.stack([(raw >> (7 - b)) & 1 for b in range(top)], -1).reshape(-1, 64)
    check = encode(bits)
    # Up to four errors a word, so miscorrection of triples is compared too.
    err = np.argsort(rng.random((lines * words, 72)), 1)[:, :4]
    n = rng.integers(0, 5, lines * words)
    word = np.repeat(np.arange(lines * words), n)
    pos = np.concatenate([e[:c] for e, c in zip(err, n)])

    seen, seen_check = raw.copy(), check.copy()
    d = pos < 64
    np.bitwise_xor.at(seen, word[d] * per + pos[d] // top, (128 >> (pos[d] % top)).astype(np.uint8))
    np.bitwise_xor.at(seen_check, word[~d], (1 << (pos[~d] - 64)).astype(np.uint8))

    def hexline(row: np.ndarray) -> str:
        return bytes(row[::-1].tolist()).hex()  # byte 0 in the low bits

    vec = tmp_path / "vec.txt"
    vec.write_text("\n".join(f"{hexline(a)} {hexline(c)}" for a, c in
                             zip(seen.reshape(lines, 32), seen_check.reshape(lines, words))) + "\n")
    exe = build(tmp_path, f"-Ptb_guard.TOP={top}", "tb_guard.sv", "weight_guard.sv", "secded_72_64.sv")
    out = subprocess.run([exe, f"+vec={vec}"], capture_output=True, text=True, check=True).stdout
    got = [x for x in out.split("\n") if len(x) == 64]

    model = raw.copy()
    apply_cell_errors(model, word, pos, Scheme(top))
    assert got == [hexline(r) for r in model.reshape(lines, 32)]
