"""Replaying counterexamples and printing results."""

from __future__ import annotations

import sys

from .interp import Interpreter, Trap
from .vcgen import DefResult, Obligation, Program

EXPECTED_TRAP = {
    "overflow": "integer_overflow",
    "division_by_zero": "division_by_zero",
    "precondition": "requires_violation",
    "postcondition": "ensures_violation",
    "assertion": "assertion_failed",
    "lossless_conversion": "silent_wrap",
}

MARK = {"proved": "✓", "trusted": "!", "refuted": "✗", "unproved": "✗", "unknown": "?", "unsupported": "✗"}


def replay(program: Program, r: DefResult, ob: Obligation) -> str | None:
    """Run the counterexample on the interpreter; say what really happens."""
    if ob.missing_proof or r.d.body is None:
        return None
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 20000))
    args = [ob.inputs[name] for name, _ in r.d.params]
    interp = Interpreter(program)
    expected = EXPECTED_TRAP.get(ob.kind)
    try:
        interp.run(r.d, args)
    except Trap as t:
        if t.kind == "requires_violation" and t.where == r.d.qualname:
            return f"the input breaks `{r.d.name}`'s own requires, so the contract itself can fail"
        if expected is None or t.kind == expected:
            return f"confirmed: {t}"
        return f"this input first hits {t}"
    except RecursionError:
        return "confirmed: the interpreter ran out of stack"
    wraps = [e for e in interp.events if e.kind == "silent_wrap"]
    if expected == "silent_wrap" and wraps:
        return f"confirmed: silent wrap in {wraps[0].where}: {wraps[0].detail}"
    if r.callees:
        return (
            "not reproduced: the code runs clean on this input, so the failure "
            "comes from a callee contract that promises less than its code does. "
            "Strengthen that callee's `ensures`"
        )
    return "not reproduced on the interpreter"


def text_report(program: Program, results: list[DefResult], do_replay: bool = True) -> str:
    out: list[str] = []
    files = sorted({r.d.file for r in results})
    out.append(f"BloodProof: {len(results)} definition(s) in {', '.join(files)}")
    out.append("")
    width = max((len(r.d.qualname) for r in results), default=10)
    for r in results:
        n = len(r.obligations)
        if r.verdict == "proved":
            detail = f"{n} obligation(s) proved"
            if r.d.wrap:
                detail += " (@overflow(wrap): arithmetic wraps by design)"
        elif r.verdict == "trusted":
            detail = f"not proved: {r.reason}"
        elif r.verdict == "unsupported":
            detail = r.reason or ""
        else:
            bad = [ob for ob in r.obligations if ob.status != "proved"]
            detail = f"{n - len(bad)} of {n} obligation(s) proved"
        out.append(f"  {MARK[r.verdict]} {r.d.qualname:<{width}}  {r.verdict.upper():<11} {detail}")
        for ob in r.obligations:
            if ob.status == "proved":
                continue
            where = f"{r.d.file}:{ob.line}:{ob.col}"
            status = "unproved" if ob.missing_proof else ob.status
            out.append(f"      {status} {ob.kind}: {ob.message}  ({where})")
            if ob.counterexample:
                shown = ", ".join(f"{k} = {v}" for k, v in ob.counterexample.items())
                out.append(f"        counterexample: {shown}")
            elif ob.status == "refuted" and not ob.missing_proof:
                out.append("        counterexample: holds for every input (no inputs involved)")
            if do_replay and ob.status == "refuted":
                msg = replay(program, r, ob)
                if msg:
                    out.append(f"        replay: {msg}")
    out.append("")
    ok = [r for r in results if r.ok]
    trusted = [r for r in results if r.verdict == "trusted"]
    failed = len(results) - len(ok)
    out.append(
        f"{len(ok) - len(trusted)} proved, {len(trusted)} trusted, {failed} refused."
        + (" Every definition has its proof." if failed == 0 and not trusted else "")
    )
    if trusted:
        out.append("Trusted base: " + ", ".join(r.d.qualname for r in trusted))
    return "\n".join(out)


def json_report(program: Program, results: list[DefResult], do_replay: bool = True) -> dict:
    return {
        "ok": all(r.ok for r in results),
        "defs": [
            {
                "name": r.d.qualname,
                "file": r.d.file,
                "line": r.d.line,
                "verdict": r.verdict,
                "reason": r.reason,
                "callees": r.callees,
                "obligations": [
                    {
                        "kind": ob.kind,
                        "property": ob.message,
                        "line": ob.line,
                        "col": ob.col,
                        "status": ob.status,
                        "missing_proof": ob.missing_proof,
                        "counterexample": ob.counterexample,
                        "replay": replay(program, r, ob) if do_replay and ob.status == "refuted" else None,
                    }
                    for ob in r.obligations
                ],
            }
            for r in results
        ],
    }
