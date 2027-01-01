"""Every example, every definition, the verdict we expect."""

import pytest

from bloodproof.parser import parse_file
from bloodproof.report import replay
from bloodproof.vcgen import verify

from conftest import EXAMPLES

EXPECTED = {
    "ledger.blood": {
        "ledger.fee": "proved",
        "ledger.charge": "proved",
        "ledger.debit": "proved",
        "ledger.credit": "proved",
        "ledger.conserved": "proved",
        "ledger.try_debit": "proved",
        "ledger.main": "trusted",
    },
    "requires_gap.blood": {
        "gap.half": "proved",
        "gap.zero": "proved",
        "gap.risky": "refuted",
        "gap.safe_half": "proved",
        "gap.one": "proved",
        "gap.halve_one": "refuted",
        "gap.main": "trusted",
    },
    "traps.blood": {
        "traps.next": "refuted",
        "traps.next_checked": "proved",
        "traps.length": "refuted",
        "traps.length_clamped": "proved",
        "traps.average": "refuted",
        "traps.average_checked": "proved",
        "traps.ratio": "refuted",
        "traps.ratio_checked": "proved",
        "traps.mix": "proved",
        "traps.main": "trusted",
    },
    "termination.blood": {
        "term.countdown": "proved",
        "term.sum_to": "proved",
        "term.spin": "unproved",
        "term.stuck": "refuted",
        "term.is_even": "proved",
        "term.is_odd": "proved",
        "term.main": "trusted",
    },
}

# Refutations whose counterexample must reproduce on the interpreter.
CONFIRMED = {
    "gap.risky": "requires_violation",
    "traps.next": "integer_overflow",
    "traps.length": "silent wrap",
    "traps.average": "division_by_zero",
    "traps.ratio": "integer_overflow",
    "term.stuck": "stack_exhaustion",
}


@pytest.fixture(scope="module")
def verified():
    out = {}
    for name in EXPECTED:
        program, results = verify([parse_file(str(EXAMPLES / name))], timeout_ms=20000)
        out[name] = (program, {r.d.qualname: r for r in results})
    return out


@pytest.mark.parametrize("example", sorted(EXPECTED))
def test_every_def_has_the_expected_verdict(verified, example):
    _, results = verified[example]
    assert {q: r.verdict for q, r in results.items()} == EXPECTED[example]


def test_every_example_is_listed():
    assert sorted(p.name for p in EXAMPLES.glob("*.blood")) == sorted(EXPECTED)


@pytest.mark.parametrize("qualname", sorted(CONFIRMED))
def test_refutations_replay_on_the_interpreter(verified, qualname):
    for program, results in verified.values():
        if qualname in results:
            r = results[qualname]
            bad = [ob for ob in r.obligations if ob.status == "refuted"]
            assert bad
            msg = replay(program, r, bad[0])
            assert msg.startswith("confirmed"), msg
            assert CONFIRMED[qualname] in msg, msg


def test_weak_callee_contract_is_explained(verified):
    program, results = verified["requires_gap.blood"]
    r = results["gap.halve_one"]
    msg = replay(program, r, r.obligations[0])
    assert msg.startswith("not reproduced")
    assert "Strengthen" in msg
