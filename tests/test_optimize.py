import itertools

import numpy as np
import pytest

from dockshift.model import LOAD, RESERVE, cdf, check
from dockshift.optimize import Limits, inventory, losses, matching, plan
from dockshift.replay import score_shift


def sample():
    return [
        dict(id=i, bikes=b, docks=16 - b, lat=53.34 + i * 0.001, lon=-6.26)
        for i, b in enumerate((16, 0, 1, 12, 5, 14))
    ]


def test_discrete_cdf_identity_under_all_loads():
    inventory = np.array([[i, 16 - i] for i in range(17)])
    p = cdf(inventory)
    for q in range(-LOAD, LOAD + 1):
        after = np.clip(inventory + [q, -q], 0, 16)
        truth = np.maximum(RESERVE - after, 0).sum(axis=1)
        assert np.allclose(losses(p)[:, q + LOAD], truth)
        assert losses(p.mean(axis=0, keepdims=True))[0, q + LOAD] == pytest.approx(truth.mean())


def test_assignment_beats_greedy():
    # A greedy first edge of weight 8 prevents the globally better pair of 6s.
    picked = matching(np.array([0, 0, 1]), np.array([1, 2, 3]), np.array([8, 6, 6]), 4, 2)
    assert set(picked) == {1, 2}


@pytest.mark.parametrize("crews", [0, 1, 2, 3])
def test_solver_against_exhaustive_search(crews):
    s = sample()
    current = inventory(s)
    limits = Limits(crews, 3, 1.5)
    result = plan(s, cdf(current), limits)
    # With disjoint endpoints the best load can be enumerated independently.
    best = {}
    for i, j in itertools.permutations(range(len(s)), 2):
        for q in range(1, 4):
            if s[i]["bikes"] - q < 2 or s[j]["docks"] - q < 2:
                continue
            cost = 0.04 + 0.05 * q + 0.2 * 6371 * np.radians(abs(s[i]["lat"] - s[j]["lat"]))
            after = current.copy()
            after[i] += (-q, q)
            after[j] += (q, -q)
            value = np.maximum(3 - current, 0).sum() - np.maximum(3 - after, 0).sum() - cost
            best[i, j] = max(value, best.get((i, j), 0))
    score = max(
        sum(best[e] for e in edges)
        for k in range(crews + 1)
        for edges in itertools.combinations(best, k)
        if len(set(itertools.chain(*edges))) == 2 * k
    )
    assert score == pytest.approx(result["net"])
    endpoints = [m[k] for m in result["moves"] for k in ("from_id", "to_id")]
    assert len(endpoints) == len(set(endpoints)) <= 2 * crews


def test_outcomes_cannot_affect_assignments():
    s = sample()
    a = inventory(s)
    policy = score_shift(s, cdf(a), a, Limits())
    changed = score_shift(s, cdf(a), a[:, ::-1], Limits())
    assert policy["plan"] == changed["plan"]
    assert policy["scores"]["forecast"] != changed["scores"]["forecast"]


def test_invalid_probabilities():
    p = cdf(inventory(sample()))
    p[0, 0] = 1
    with pytest.raises(ValueError, match="monotone"):
        check(p)
    p[0, 0] = np.nan
    with pytest.raises(ValueError, match="probability"):
        check(p)


def test_radius_and_duplicate_ids():
    s = sample()
    s[0]["lat"] += 0.10
    moves = plan(s, cdf(inventory(s)), Limits(radius=0.25))["moves"]
    assert all(m["km"] <= 0.25 and 0 not in (m["from_id"], m["to_id"]) for m in moves)
    with pytest.raises(ValueError, match="duplicate"):
        plan(s + s, cdf(inventory(s + s)))
