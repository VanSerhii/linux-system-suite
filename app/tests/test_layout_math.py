import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from app.layout_math import split_widths


def test_sum_and_proportion():
    w = split_widths(1000, [100, 300, 600], 40, 10)
    assert sum(w) + 20 == 1000 and w[0] < w[1] < w[2]
    assert abs(w[2] / w[1] - 2) < 0.1


def test_tiny_blocks_get_minimum():
    w = split_widths(1000, [1, 1, 1000], 60, 6)
    assert w[0] >= 60 and w[1] >= 60 and sum(w) + 12 == 1000


def test_never_exceeds_space():
    for n in (1, 2, 7, 15):
        for total in (0, 50, 300, 1500):
            w = split_widths(total, [random.randint(1, 10 ** 6) for _ in range(n)], 56, 6)
            assert len(w) == n and all(x >= 0 for x in w)
            assert sum(w) + 6 * (n - 1) <= max(total, 6 * (n - 1))


def test_narrow_window_shrinks_equally():
    w = split_widths(200, [1, 1, 100, 100], 56, 6)     # 4*56 не помещается
    assert sum(w) + 18 == 200 and max(w) - min(w) <= 1


def test_empty():
    assert split_widths(500, [], 56, 6) == []
