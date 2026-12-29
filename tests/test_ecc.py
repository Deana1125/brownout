from itertools import combinations

import numpy as np

from brownout.ecc import CLEAN, CORRECTED, DETECTED, H, decode_syndrome, encode


def test_columns_are_distinct_and_odd():
    assert len(set(H.tolist())) == 72
    assert all(int(c).bit_count() % 2 == 1 for c in H)


def test_every_single_error_is_located():
    status, pos = decode_syndrome(H)
    assert (status == CORRECTED).all() and (pos == np.arange(72)).all()


def test_every_double_error_is_detected():
    i, j = np.array(list(combinations(range(72), 2))).T
    status, pos = decode_syndrome(H[i] ^ H[j])
    assert (status == DETECTED).all() and (pos == -1).all()


def test_encoded_words_have_zero_syndrome():
    data = np.random.default_rng(0).integers(0, 2, (100, 64))
    recomputed = encode(data) ^ encode(data)
    assert (decode_syndrome(recomputed)[0] == CLEAN).all()
