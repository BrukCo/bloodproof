import pathlib

import pytest

from bloodproof.parser import parse_file
from bloodproof.vcgen import verify

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def prove_source(src: str, tmp_path: pathlib.Path, name: str = "t.blood"):
    f = tmp_path / name
    f.write_text(src)
    program, results = verify([parse_file(str(f))], timeout_ms=20000)
    return program, {r.d.qualname: r for r in results}


@pytest.fixture
def prove(tmp_path):
    def run(src: str):
        return prove_source(src, tmp_path)[1]

    return run
