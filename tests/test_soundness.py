"""Differential check of the prover against the interpreter.

If BloodProof proves a function, then for every input that satisfies its
`requires`, running it must not trap, must not wrap a conversion silently,
and must satisfy its `ensures` (which the interpreter checks at runtime, as
Blood does). We sample inputs with a bias to the edges of each type.
"""

import random
import sys

import pytest

from bloodproof.ast import INT_TYPES
from bloodproof.interp import Interpreter, Trap
from bloodproof.parser import parse_file
from bloodproof.vcgen import verify

from conftest import EXAMPLES

SAMPLES = 3000


def sample(rng: random.Random, ty: str):
    if ty == "bool":
        return rng.random() < 0.5
    lo, hi = INT_TYPES[ty]
    pick = rng.random()
    if pick < 0.3:
        return rng.choice([lo, lo + 1, hi - 1, hi, 0, 1, -1 if lo < 0 else 2])
    if pick < 0.7:
        return max(lo, min(hi, rng.randint(-1000, 1000000)))
    return rng.randint(lo, hi)


def proved_defs():
    out = []
    for f in sorted(EXAMPLES.glob("*.blood")):
        program, results = verify([parse_file(str(f))], timeout_ms=20000)
        for r in results:
            if r.verdict == "proved" and not any(
                program.defs[c].kind != "fn" or program.defs[c].body is None for c in r.callees
            ):
                out.append((program, r.d))
    return out


@pytest.mark.parametrize("program,d", proved_defs(), ids=lambda x: getattr(x, "qualname", ""))
def test_proved_functions_never_fail_at_runtime(program, d):
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 20000))
    rng = random.Random(f"bloodproof:{d.qualname}")
    interp = Interpreter(program, max_depth=200)
    ran = 0
    for _ in range(SAMPLES):
        args = [sample(rng, ty) for _, ty in d.params]
        try:
            interp.run(d, args)
        except Trap as t:
            if t.kind == "requires_violation" and t.where == d.qualname:
                continue  # input outside the contract
            if t.kind == "stack_exhaustion":
                continue  # the interpreter's depth, not a Blood failure
            pytest.fail(f"{d.qualname}{tuple(args)} is proved but hits {t}")
        assert not interp.events, f"{d.qualname}{tuple(args)}: {interp.events[0]}"
        ran += 1
    assert ran > 0, f"no sampled input satisfied {d.qualname}'s requires"
