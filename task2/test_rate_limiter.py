import random
import time

from rate_limiter import rejected, rejected_per_client


# ---------- Part A: examples from the assignment ----------

def test_example_1():
    assert rejected([1, 1, 1, 2, 3, 4, 5, 6], N=3, W=3) == [3, 4]


def test_example_2():
    assert rejected([10, 11, 12, 13, 14, 20], N=2, W=5) == [2, 3, 4]


# ---------- Part A: edge cases ----------

def test_empty_input():
    assert rejected([], N=3, W=5) == []


def test_n_zero_rejects_everything():
    assert rejected([1, 2, 3], N=0, W=5) == [0, 1, 2]


def test_w_zero_accepts_everything():
    # Window (t, t] is empty, so nothing is ever counted.
    assert rejected([1, 1, 1, 2], N=1, W=0) == []


def test_w_zero_and_n_zero():
    assert rejected([1, 2], N=0, W=0) == [0, 1]


def test_all_same_timestamp():
    assert rejected([5, 5, 5, 5, 5], N=2, W=10) == [2, 3, 4]


def test_boundary_is_exclusive_on_the_left():
    # Request at t=4 with W=3: window is (1, 4], so t=1 is OUT -> accepted.
    assert rejected([1, 4], N=1, W=3) == []
    # Request at t=3 with W=3: window is (0, 3], so t=1 is IN -> rejected.
    assert rejected([1, 3], N=1, W=3) == [1]


def test_rejected_requests_do_not_count():
    # t=1 accepted; t=2 and t=3 rejected (window still holds t=1).
    # t=4: window (1, 4] holds only the REJECTED t=2,3, which must not count,
    # so t=4 is accepted.
    assert rejected([1, 2, 3, 4], N=1, W=3) == [1, 2]


# ---------- Part B ----------

def test_per_client_example():
    reqs = [("a", 1), ("b", 1), ("a", 2), ("a", 3), ("b", 3), ("a", 7)]
    assert rejected_per_client(reqs, N=2, W=5) == [3]


def test_per_client_empty():
    assert rejected_per_client([], N=2, W=5) == []


def test_per_client_are_independent():
    reqs = [("a", 1), ("a", 1), ("b", 1), ("b", 1)]
    assert rejected_per_client(reqs, N=1, W=5) == [1, 3]


def test_per_client_n_zero():
    assert rejected_per_client([("a", 1), ("b", 2)], N=0, W=5) == [0, 1]


# ---------- Brute force comparison ----------

def brute_force(timestamps, N, W):
    """Slow but obviously-correct version: rescans all accepted requests."""
    accepted = []
    out = []
    for i, t in enumerate(timestamps):
        in_window = [x for x in accepted if t - W < x <= t]
        if len(in_window) < N:
            accepted.append(t)
        else:
            out.append(i)
    return out


def test_random_matches_brute_force_part_a():
    rng = random.Random(1234)
    for _ in range(500):
        size = rng.randint(0, 40)
        ts = sorted(rng.randint(0, 30) for _ in range(size))
        N = rng.randint(0, 5)
        W = rng.randint(0, 10)
        assert rejected(ts, N, W) == brute_force(ts, N, W), (ts, N, W)


def test_random_matches_brute_force_part_b():
    rng = random.Random(99)
    for _ in range(300):
        size = rng.randint(0, 40)
        ts = sorted(rng.randint(0, 30) for _ in range(size))
        clients = [rng.choice("abc") for _ in ts]
        reqs = list(zip(clients, ts))
        N = rng.randint(0, 4)
        W = rng.randint(0, 8)

        expected = []
        for client in set(clients):
            idx = [i for i, c in enumerate(clients) if c == client]
            sub = [ts[i] for i in idx]
            expected += [idx[j] for j in brute_force(sub, N, W)]
        assert rejected_per_client(reqs, N, W) == sorted(expected)


# ---------- Large input ----------

def test_large_input_is_fast():
    n = 100_000
    ts = sorted(random.Random(5).randint(0, 50_000) for _ in range(n))
    reqs = [(i % 10_000, t) for i, t in enumerate(ts)]
    start = time.time()
    rejected(ts, N=3, W=10)
    rejected_per_client(reqs, N=3, W=10)
    assert time.time() - start < 3.0
