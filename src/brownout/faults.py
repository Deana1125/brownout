"""Store int8 weights in faulty SRAM and read them back.

A cell that fails read stability falls to the state its own mismatch prefers,
so an error stays in place for the whole run: one random seed is one chip.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import poisson

from .ecc import CODE_BITS, DATA_BITS, DETECTED, H, decode_syndrome


@dataclass(frozen=True)
class Scheme:
    """How a weight byte is stored.

    top: how many of the top bits of each weight sit under SECDED (0 to 8).
    sign_mag: sign-magnitude instead of two's complement.
    zero: on a detected double error, zero the weights in that codeword.
    """
    top: int = 0
    sign_mag: bool = False
    zero: bool = True

    @property
    def overhead(self) -> float:
        """Extra bits stored per weight bit."""
        return self.top / 8 * (CODE_BITS - DATA_BITS) / DATA_BITS

    @property
    def name(self) -> str:
        enc = "sm" if self.sign_mag else "tc"
        return f"{enc}-top{self.top}" + ("" if self.zero or not self.top else "-nozero")


def to_raw(q: np.ndarray, sign_mag: bool) -> np.ndarray:
    if not sign_mag:
        return q.view(np.uint8).copy()
    return np.where(q < 0, 128, 0).astype(np.uint8) | np.abs(q).astype(np.uint8)


def from_raw(raw: np.ndarray, sign_mag: bool) -> np.ndarray:
    if not sign_mag:
        return raw.view(np.int8)
    mag = (raw & 127).astype(np.int8)
    return np.where(raw & 128, -mag, mag)


def _draws(rng: np.random.Generator, n: int, p: float) -> np.ndarray:
    """Positions of failing cells among n, unsorted and possibly repeated.

    A Poisson(-n ln(1-p)) number of draws with replacement leaves every cell hit
    at least once with probability exactly p, independently of the others.
    Raising p on the same rng seed only adds failures: a chip that loses a cell
    at 0.70 V has also lost it at 0.65 V.
    """
    count_rng, place_rng = rng.spawn(2)
    m = int(poisson.ppf(count_rng.random(), -n * np.log1p(-p)))
    return place_rng.integers(n, size=m)


def _distinct(x: np.ndarray) -> np.ndarray:
    x = np.sort(x)
    return x[np.r_[True, x[1:] != x[:-1]]] if len(x) else x


def read_back(q: np.ndarray, p: float, scheme: Scheme, rng: np.random.Generator, columns: np.ndarray | None = None) -> np.ndarray:
    """int8 weights as the datapath sees them at per-cell error probability p.

    With columns, only those columns of the matrix are protected and the rest
    are stored bare. The bare cells fail exactly as on the unprotected chip.
    """
    if p <= 0:
        return q.copy()
    if columns is not None:
        bare = Scheme(0, scheme.sign_mag)
        if not scheme.top or not len(columns):
            return read_back(q, p, bare, rng)
        raw = to_raw(read_back(q, p, bare, rng), scheme.sign_mag)
        # Put back the top bits of the chosen columns, then store them under the code.
        part = raw[:, columns]
        top = np.uint8(0xFF << (8 - scheme.top) & 0xFF)
        part = (part & ~top | to_raw(q[:, columns], scheme.sign_mag) & top).reshape(-1)
        _protected(part, p, scheme, rng)
        raw[:, columns] = part.reshape(len(q), -1)
        return from_raw(raw, scheme.sign_mag)
    raw = to_raw(q.reshape(-1), scheme.sign_mag)
    n = raw.size
    for bit in range(8 - scheme.top):
        # Fancy-index assignment touches a repeated position once, as intended.
        raw[_draws(rng, n, p)] ^= np.uint8(1 << bit)
    if scheme.top:
        _protected(raw, p, scheme, rng)
    return from_raw(raw, scheme.sign_mag).reshape(q.shape)


def _protected(raw: np.ndarray, p: float, scheme: Scheme, rng: np.random.Generator) -> None:
    if DATA_BITS % scheme.top:
        raise ValueError("top must divide 64")
    words = -(-raw.size // (DATA_BITS // scheme.top))
    cells = _distinct(_draws(rng, words * CODE_BITS, p))
    apply_cell_errors(raw, cells // CODE_BITS, cells % CODE_BITS, scheme)


def apply_cell_errors(raw: np.ndarray, word: np.ndarray, pos: np.ndarray, scheme: Scheme) -> None:
    """Fail the given cells and run the decoder, updating raw in place.

    word must be sorted and (word, pos) pairs distinct. Position 0 to 63 is a
    protected data bit, 64 to 71 a check bit. rtl/weight_guard.sv does the same
    job in hardware and tests/test_rtl.py holds the two to identical output.
    """
    k, per_word = scheme.top, DATA_BITS // scheme.top
    starts = np.flatnonzero(np.r_[True, word[1:] != word[:-1]]) if len(word) else np.empty(0, int)
    counts = np.diff(np.r_[starts, len(word)])
    multi = counts >= 2  # single errors are always repaired
    if not multi.any():
        return
    keep = np.repeat(multi, counts)
    word, pos = word[keep], pos[keep]
    starts = np.r_[0, np.cumsum(counts[multi])[:-1]]
    ids = word[starts]
    status, fix = decode_syndrome(np.bitwise_xor.reduceat(H[pos], starts))

    def flip(w: np.ndarray, b: np.ndarray) -> None:
        w, b = w[b < DATA_BITS], b[b < DATA_BITS]
        idx = w * per_word + b // k
        ok = idx < raw.size
        # Several bits of one weight can flip, so accumulate rather than index.
        np.bitwise_xor.at(raw, idx[ok], (128 >> (b[ok] % k)).astype(np.uint8))

    flip(word, pos)
    did = fix >= 0
    flip(ids[did], fix[did])
    if scheme.zero:
        lost = ids[status == DETECTED]
        idx = (lost[:, None] * per_word + np.arange(per_word)).reshape(-1)
        raw[idx[idx < raw.size]] = 0
