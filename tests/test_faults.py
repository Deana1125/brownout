import numpy as np
import pytest

from brownout.faults import Scheme, _draws, apply_cell_errors, from_raw, read_back, to_raw

Q = np.random.default_rng(0).integers(-127, 128, (512, 512)).astype(np.int8)


@pytest.mark.parametrize("sm", [False, True])
def test_storage_round_trip(sm):
    assert (from_raw(to_raw(Q, sm), sm) == Q).all()


@pytest.mark.parametrize("p", [1e-3, 5e-2])
@pytest.mark.parametrize("sm", [False, True])
def test_unprotected_flip_rate_is_uniform_across_bits(p, sm):
    got = read_back(Q, p, Scheme(sign_mag=sm), np.random.default_rng(1))
    diff = to_raw(got, sm) ^ to_raw(Q, sm)
    for bit in range(8):
        rate = ((diff >> bit) & 1).mean()
        # sign-magnitude has one unusable code (-0), which reads back as 0
        assert rate == pytest.approx(p, abs=5 * np.sqrt(p / Q.size) + (p / 100 if sm else 0))


@pytest.mark.parametrize("top", [1, 2, 4, 8])
def test_single_errors_vanish_and_doubles_zero_the_word(top):
    per = 64 // top
    raw = to_raw(Q.reshape(-1)[:3 * per], False)
    clean = raw.copy()
    # word 0: one data error; word 1: two data errors; word 2: one check error
    apply_cell_errors(raw, np.array([0, 1, 1, 2]), np.array([5, 0, 63, 70]), Scheme(top))
    assert (raw[:per] == clean[:per]).all()
    assert (raw[per:2 * per] == 0).all()
    assert (raw[2 * per:] == clean[2 * per:]).all()


def test_protected_failure_rate_matches_binomial():
    p, s = 2e-3, Scheme(8, zero=False)
    q = np.random.default_rng(3).integers(-127, 128, 2_000_000).astype(np.int8)
    bad = (read_back(q, p, s, np.random.default_rng(4)) != q).reshape(-1, 8).any(1).mean()
    expect = 1 - (1 - p) ** 72 - 72 * p * (1 - p) ** 71
    assert bad == pytest.approx(expect, rel=0.1)


def test_same_seed_is_the_same_chip():
    a, b = (read_back(Q, 1e-3, Scheme(2), np.random.default_rng(7)) for _ in range(2))
    assert (a == b).all()


def test_overhead():
    assert Scheme(8).overhead == 0.125 and Scheme(2).overhead == 0.03125 and Scheme(0).overhead == 0


def test_lower_voltage_only_adds_failures():
    few, many = (_draws(np.random.default_rng(5), 1_000_000, p) for p in (1e-3, 4e-3))
    assert len(few) > 900 and np.isin(few, many).all()


def test_aimed_protection_leaves_other_columns_as_the_bare_chip():
    p, cols = 1e-3, np.array([3, 40, 41])
    bare = read_back(Q, p, Scheme(0), np.random.default_rng(9))
    aimed = read_back(Q, p, Scheme(1), np.random.default_rng(9), columns=cols)
    rest = np.setdiff1d(np.arange(Q.shape[1]), cols)
    assert (aimed[:, rest] == bare[:, rest]).all()
    assert (read_back(Q, p, Scheme(1), np.random.default_rng(9), columns=np.array([], int)) == bare).all()


def test_aimed_protection_repairs_top_bits_only_where_aimed():
    # At this rate two errors in one 72-bit word are rare, so nearly every top bit survives.
    p, q = 1e-4, np.random.default_rng(6).integers(-127, 128, (200_000, 4)).astype(np.int8)
    got = read_back(q, p, Scheme(1), np.random.default_rng(8), columns=np.array([2]))
    top = ((got ^ q).view(np.uint8) >> 7).sum(0)
    low = (((got ^ q).view(np.uint8) & 127) > 0).sum(0)
    assert top[2] <= 5 and (top[[0, 1, 3]] > 8).all() and (low > 80).all()
