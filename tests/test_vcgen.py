"""Small programs, one rule each."""


def verdict(results, name):
    return results[f"t.{name}"].verdict


def test_short_circuit_guards_the_right_side(prove):
    r = prove("namespace t\nfn f(a: i64, b: i64) -> bool { b != 0 && a / b > 1 }\n"
              "fn g(a: i64, b: i64) -> bool { a / b > 1 && b != 0 }\n")
    assert verdict(r, "f") == "refuted"  # i64 MIN / -1 is still possible
    assert verdict(r, "g") == "refuted"


def test_short_circuit_and_signed_guard(prove):
    r = prove("namespace t\nfn f(a: i64, b: i64) -> bool { b > 0 && a / b > 1 }\n")
    assert verdict(r, "f") == "proved"


def test_early_return_is_merged(prove):
    r = prove("namespace t\n"
              "fn clamp(x: u64) -> u64 ensures { r => r <= 100 } {\n"
              "    if x > 100 { return 100u64 }\n"
              "    x\n"
              "}\n"
              "fn wrong(x: u64) -> u64 ensures { r => r <= 100 } {\n"
              "    if x > 200 { return 100u64 }\n"
              "    x\n"
              "}\n")
    assert verdict(r, "clamp") == "proved"
    assert verdict(r, "wrong") == "refuted"
    ob = [o for o in r["t.wrong"].obligations if o.status == "refuted"][0]
    assert 100 < ob.inputs["x"] <= 200


def test_assignment_and_shadowing(prove):
    r = prove("namespace t\n"
              "fn f(x: u8) -> u8 ensures { r => r == x } {\n"
              "    let y: u8 = x\n"
              "    if x > 10 {\n"
              "        let y: u8 = 0u8\n"
              "        y = y + 1\n"
              "    }\n"
              "    y\n"
              "}\n"
              "fn g(x: u8) -> u8 ensures { r => r <= 1 } {\n"
              "    let y: u8 = 0u8\n"
              "    if x > 10 { y += 1 }\n"
              "    y\n"
              "}\n")
    assert verdict(r, "f") == "proved"
    assert verdict(r, "g") == "proved"


def test_assert_is_an_obligation_and_then_a_fact(prove):
    r = prove("namespace t\n"
              "fn f(x: u64) -> u64 requires x >= 10 {\n"
              "    assert x > 5\n"
              "    x - 6\n"
              "}\n"
              "fn g(x: u64) -> u64 {\n"
              "    assert x > 5\n"
              "    x - 6\n"
              "}\n")
    assert verdict(r, "f") == "proved"
    g = r["t.g"]
    assert [o.kind for o in g.obligations if o.status == "refuted"] == ["assertion"]


def test_calls_are_deterministic(prove):
    r = prove("namespace t\n"
              "fn k(x: u64) -> u64 { x }\n"
              "fn same(x: u64) -> bool ensures { r => r } { k(x) == k(x) }\n")
    assert verdict(r, "same") == "proved"


def test_requires_checks_its_own_division(prove):
    r = prove("namespace t\nfn f(a: u64, b: u64) -> u64 requires a / b > 0 { a }\n"
              "fn g(a: u64, b: u64) -> u64 requires b > 0 && a / b > 0 { a }\n")
    assert verdict(r, "f") == "refuted"
    assert verdict(r, "g") == "proved"


def test_contract_may_not_call_back_into_itself(prove):
    r = prove("namespace t\nfn f(x: u64) -> u64 ensures { r => r == f(x) + 1 } { 0u64 }\n")
    assert verdict(r, "f") == "unsupported"
    assert "calls it back" in r["t.f"].reason


def test_unsupported_constructs_are_refused_not_skipped(prove):
    r = prove("namespace t\n"
              "struct P { x: u64 }\n"
              "fn s(x: str) -> u64 { 1u64 }\n"
              "fn l(n: u64) -> u64 {\n"
              "    for i in 0..n { }\n"
              "    0u64\n"
              "}\n"
              "fn b(x: u64) -> u64 { x & 1u64 }\n"
              "type Percent = u64 where self <= 100\n"
              "/// proof: trusted checked by hand\n"
              "fn t(x: [u8]) -> u64 { 1u64 }\n"
              "fn u() -> u64 { missing(1u64) }\n"
              "fn ok() -> u64 { 1u64 }\n")
    assert set(r) == {"t.s", "t.l", "t.b", "t.Percent", "t.t", "t.u", "t.ok"}  # structs carry no code
    for name in ("s", "l", "b", "Percent", "u"):
        assert verdict(r, name) == "unsupported", name
    assert verdict(r, "t") == "trusted"
    assert r["t.t"].reason == "checked by hand"
    assert verdict(r, "ok") == "proved"


def test_callers_of_an_unsupported_body_still_use_its_contract(prove):
    r = prove("namespace t\n"
              "fn opaque(n: u64) -> u64 ensures { r => r > 0 } {\n"
              "    for i in 0..n { }\n"
              "    1u64\n"
              "}\n"
              "fn user(n: u64) -> u64 { 10u64 / opaque(n) }\n")
    assert verdict(r, "opaque") == "unsupported"
    assert verdict(r, "user") == "proved"


def test_literals_must_fit_and_be_typed(prove):
    r = prove("namespace t\nfn f() -> u8 { 300u8 }\nfn g() -> bool { 1 == 1 }\n")
    assert verdict(r, "f") == "unsupported"
    assert verdict(r, "g") == "unsupported"


def test_wrap_mode_still_traps_on_division(prove):
    r = prove("namespace t\n@overflow(wrap)\nfn f(a: i8, b: i8) -> i8 { a * b + a / b }\n")
    kinds = {o.kind for o in r["t.f"].obligations if o.status == "refuted"}
    assert kinds == {"division_by_zero", "overflow"}


def test_narrowing_conversion(prove):
    r = prove("namespace t\n"
              "fn f(x: u64) -> u8 { x.to_u8() }\n"
              "fn g(x: u64) -> u8 { if x > 255 { 255u8 } else { x.to_u8() } }\n")
    assert verdict(r, "f") == "refuted"
    assert verdict(r, "g") == "proved"


def test_mutual_recursion_needs_both_measures(prove):
    r = prove("namespace t\n"
              "/// proof: decreases n\n"
              "fn a(n: u64) -> u64 { if n == 0 { 0u64 } else { b(n - 1) } }\n"
              "fn b(n: u64) -> u64 { if n == 0 { 0u64 } else { a(n - 1) } }\n")
    assert verdict(r, "a") == "unproved"
    assert verdict(r, "b") == "unproved"


def test_unknown_proof_annotation_is_an_error(prove):
    r = prove("namespace t\n/// proof: lemma foo\nfn f() -> u64 { 1u64 }\n")
    assert verdict(r, "f") == "unsupported"
    assert "unknown proof annotation" in r["t.f"].reason
