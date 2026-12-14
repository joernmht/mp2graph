"""The ``mp2graph`` CLI's interaction contract (ADR-0020).

Every user mistake below used to end in a raw Python traceback with exit 1
(a missing file, ``--card I``, ``--card I=x``, a forgotten ``--card`` for
``--view ground``, a non-canonical ``.tex`` handed to ``parse``, a missing
optional extra), and ``solve`` exited 0 on an infeasible model. Each case
pins the one-line message and the exit code a wrapping script reads:
0 done · 1 input rejected / not solved · 2 usage · 3 precondition missing.
"""

from __future__ import annotations

import importlib.util
import json

import pytest

from mp2graph import __version__
from mp2graph.cli import build_parser, main

BIGM = "formulations/constraints/mip_2_1_big_m.json"  # one index family: I


def _err(capsys) -> str:
    return capsys.readouterr().err


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"mp2graph {__version__}"


def test_help_documents_exit_codes_and_extras():
    text = build_parser().format_help()
    assert "exit codes:" in text
    assert "mp2graph[solver]" in text


@pytest.mark.parametrize(
    "argv",
    [
        ["view", "no/such/file.json"],
        ["solve", BIGM, "--instance", "no/such/instance.json"],
        ["convert", "no/such/model.lp", "out.json"],
        ["view", "formulations"],  # a directory
    ],
)
def test_missing_input_is_a_usage_error(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
    err = _err(capsys)
    assert "Traceback" not in err
    assert "no such file" in err or "is a directory" in err


@pytest.mark.parametrize("card", ["I", "I=x", "I=0", "I=-3", "=4"])
def test_malformed_cardinality_is_a_usage_error(card, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["view", BIGM, "--view", "ground", "--card", card])
    assert exc.value.code == 2
    assert "expected INDEX=N" in _err(capsys)


def test_ground_without_cardinality_names_the_flag(capsys):
    assert main(["view", BIGM, "--view", "ground"]) == 2
    assert "add --card I=N" in _err(capsys)


def test_card_outside_ground_is_noted_not_silent(capsys):
    assert main(["view", BIGM, "--card", "I=5"]) == 0
    assert "only applies to --view ground" in _err(capsys)


@pytest.mark.parametrize("limit", ["0", "-1", "abc"])
def test_time_limit_must_be_positive(limit, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["validate", BIGM, "--time-limit", limit])
    assert exc.value.code == 2


def test_nonconformant_json_is_rejected_in_one_line(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert main(["view", str(bad)]) == 1
    err = _err(capsys)
    assert "input rejected" in err and "invalid JSON" in err
    assert len(err.strip().splitlines()) == 1


def test_parse_of_foreign_latex_says_what_it_needs(tmp_path, capsys):
    tex = tmp_path / "paper.tex"
    tex.write_text(r"\begin{align} x + y \le 1 \end{align}", encoding="utf-8")
    assert main(["parse", str(tex)]) == 1
    assert "not a canonical-LaTeX document" in _err(capsys)


def test_instance_that_is_not_an_object(tmp_path, capsys):
    inst = tmp_path / "inst.json"
    inst.write_text("[1, 2]", encoding="utf-8")
    assert main(["describe", BIGM, "--instance", str(inst)]) == 1
    assert "must be a JSON object" in _err(capsys)


def test_unwritable_output_is_a_precondition(tmp_path, capsys):
    out = tmp_path / "missing-dir" / "g.svg"
    assert main(["render", BIGM, "--output", str(out)]) == 3
    assert "Traceback" not in _err(capsys)


def test_unknown_input_extension_is_checked_before_reading(tmp_path, capsys):
    src = tmp_path / "model.txt"
    src.write_text("whatever", encoding="utf-8")
    assert main(["convert", str(src), str(tmp_path / "out.json")]) == 2
    assert "cannot read '.txt'" in _err(capsys)
    assert not (tmp_path / "out.json").exists()


@pytest.mark.skipif(
    importlib.util.find_spec("torch") is not None, reason="needs torch to be absent"
)
def test_missing_optional_extra_is_exit_3(capsys):
    assert main(["export", BIGM, "--format", "pyg"]) == 3
    err = _err(capsys)
    assert "missing optional dependency" in err and "mp2graph[pyg]" in err


def test_debug_restores_the_traceback(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(Exception, match="invalid JSON"):
        main(["--debug", "view", str(bad)])


def test_solve_exit_code_follows_the_status(tmp_path, capsys, monkeypatch):
    """`solve` printed an infeasible result and exited 0; it now exits 1."""
    pytest.importorskip("pulp")
    import mp2graph.solve as solve_mod

    inst = tmp_path / "inst.json"
    inst.write_text(json.dumps({"cardinalities": {"I": 2}}), encoding="utf-8")

    class _Res:
        def __init__(self, status: str) -> None:
            self.status = status
            self.objective = None
            self.n_vars = 0
            self.n_constraints = 0
            self.solver = "stub"

    for status, code in (("optimal", 0), ("feasible", 0), ("infeasible", 1), ("not solved", 1)):
        monkeypatch.setattr(solve_mod, "solve", lambda *a, _s=status, **k: _Res(_s))
        assert main(["solve", BIGM, "--instance", str(inst)]) == code
        assert json.loads(capsys.readouterr().out)["status"] == status
