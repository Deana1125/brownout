"""Hsiao (72,64) SECDED code. The same H matrix generates rtl/secded_72_64.sv."""

from __future__ import annotations

from itertools import combinations

import numpy as np

CODE_BITS, DATA_BITS = 72, 64


def columns() -> np.ndarray:
    """Syndrome of a flip at each of the 72 positions: 64 data, then 8 check.

    Every column has odd weight, so a double error always gives an even-weight,
    nonzero syndrome that cannot be mistaken for a single error.
    """
    w3 = [sum(1 << i for i in c) for c in combinations(range(8), 3)]
    w5 = [sum(1 << i for i in c) for c in combinations(range(8), 5)]
    # Take the eight weight-5 columns that keep the row weights balanced.
    picked = [0b00011111 << s | 0b00011111 >> (8 - s) for s in range(8)]
    picked = [p & 0xFF for p in picked]
    assert all(p in w5 for p in picked) and len(set(picked)) == 8
    return np.array(w3 + picked + [1 << i for i in range(8)], dtype=np.uint8)


H = columns()
_LOOKUP = np.full(256, -1, dtype=np.int16)
_LOOKUP[H] = np.arange(CODE_BITS)

CLEAN, CORRECTED, DETECTED = 0, 1, 2


def encode(data: np.ndarray) -> np.ndarray:
    """Check byte for each row of 64 data bits (LSB first)."""
    return np.bitwise_xor.reduce(np.where(data.astype(bool), H[:64], 0).astype(np.uint8), axis=-1)


def decode_syndrome(syn: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return (status, position flipped by the decoder or -1)."""
    pos = _LOOKUP[syn]
    status = np.where(syn == 0, CLEAN, np.where(pos >= 0, CORRECTED, DETECTED))
    return status, np.where(status == CORRECTED, pos, -1)
