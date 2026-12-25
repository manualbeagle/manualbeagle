import json

import pytest

from manualbeagle import cli, testing
from manualbeagle.adapters import Registry
from manualbeagle.scoreboard import breakage, build, live_cell
from manualbeagle.testing import CaseResult, run_case


def _result(adapter, model, status, message="", year=None, top=()):
    return {
        "adapter": adapter,
        "model": model,
        "year": year,
        "status": status,
        "message": message,
        "top": list(top),
    }


def test_a_case_result_as_json_carries_the_year_and_top_three():
    reg = Registry()
    a = reg.get("alorair")
    r = run_case(a, a.spec.tests[0], mode="replay")
    d = r.as_dict()
    assert d["adapter"] == "alorair"
    assert d["status"] == "pass"
    assert d["year"] is None
    assert len(d["top"]) <= 3
    assert {"score", "kind", "title", "url"} <= set(d["top"][0])
    json.dumps(d)  # plain data


def test_live_cell_pairs_every_status_with_a_glyph():
    assert live_cell([]) == "–"
    assert live_cell([_result("x", "A", "skip")]) == "–"
    assert live_cell([_result("x", "A", "pass"), _result("x", "B", "pass")]) == "✓ 2/2"
    cell = live_cell(
        [_result("x", "A", "pass"), _result("x", "B", "fail"), _result("x", "C", "error", year=2024)]
    )
    assert cell == "✗ 1/3: ✗ B, ! 2024 C"


def test_the_scoreboard_gets_a_live_column_only_from_live_results():
    plain = build()
    assert "| Live |" not in plain
    assert "every night" in plain
    live = build(live=[_result("alorair", "Galaxy 60", "pass"), _result("alorair", "Sentinel HD55", "fail")])
    assert "| Brand | Status | Tested models | Live | Notes |" in live
    row = next(line for line in live.splitlines() if line.startswith("| **AlorAir**"))
    assert "✗ 1/2: ✗ Sentinel HD55" in row
    # an adapter with no live results shows a dash, not a pass
    canon = next(line for line in live.splitlines() if line.startswith("| **Canon**"))
    assert "| – |" in canon


def test_breakage_lists_only_broken_cases_grouped_by_adapter():
    results = [
        _result("alorair", "Galaxy 60", "pass"),
        _result(
            "alorair",
            "Sentinel HD55",
            "fail",
            "no result in the top 8 met the expectation",
            top=[
                {"score": 40, "kind": "spec_sheet", "title": "Spec", "url": "https://www.alorair.com/x.pdf"}
            ],
        ),
        _result("levoit", "Core 300", "blocked", "HTTP 403"),
        _result("canon", "X", "skip", "blocked site"),
    ]
    text, n = breakage(results, run_url="https://example.invalid/run/1")
    assert n == 2
    assert "**1 of 3 cases passed**" in text
    assert "[the run](https://example.invalid/run/1)" in text
    assert "### AlorAir (`alorair`, ✓ works)" in text
    assert "✗ fail: `Sentinel HD55`" in text
    assert "`https://www.alorair.com/x.pdf`" in text
    assert "✗ blocked: `Core 300`: `HTTP 403`" in text
    assert "Galaxy 60" not in text  # passes aren't listed
    assert "canon" not in text  # nor skips


def test_breakage_of_a_clean_run_says_so():
    text, n = breakage([_result("alorair", "Galaxy 60", "pass")])
    assert n == 0
    assert "✓ Every case that ran passed." in text


def test_cli_test_json_then_report_and_live_scoreboard(tmp_path, capsys):
    out = tmp_path / "results.json"
    assert cli.main(["adapters", "test", "alorair", "--json", str(out)]) == 0
    results = json.loads(out.read_text(encoding="utf-8"))
    assert [r["status"] for r in results] == ["pass", "pass"]

    report = tmp_path / "report.md"
    assert cli.main(["adapters", "report", str(out), "--write", str(report)]) == 0
    assert "✓ Every case that ran passed." in report.read_text(encoding="utf-8")

    results[1]["status"] = "fail"
    out.write_text(json.dumps(results), encoding="utf-8")
    assert cli.main(["adapters", "report", str(out)]) == 1
    assert "✗ fail" in capsys.readouterr().out

    board = tmp_path / "brands.md"
    assert (
        cli.main(
            ["adapters", "scoreboard", "--live", str(out), "--live-when", "2026-11-05", "--write", str(board)]
        )
        == 0
    )
    text = board.read_text(encoding="utf-8")
    assert "on 2026-11-05" in text
    assert "✗ 1/2" in text


def test_breakage_keeps_site_text_out_of_markdown():
    hostile = {
        "score": 10,
        "kind": None,
        "title": "@octocat ![x](https://e.invalid/a.png) `x`\nnew line",
        "url": "https://e.invalid/<b>",
    }
    text, _ = breakage([_result("alorair", "M`1", "fail", "see [here](https://e.invalid)", top=[hostile])])
    line = next(x for x in text.splitlines() if "octocat" in x)
    assert line.count("`") == 4  # two code spans, none broken open by the title's own backticks
    assert "`@octocat ![x](https://e.invalid/a.png) 'x' new line`" in line
    assert "`see [here](https://e.invalid)`" in text
    assert "`M'1`" in text


def test_breakage_with_the_previous_run_counts_only_cases_that_broke_in_both():
    previous = [
        _result("alorair", "Sentinel HD55", "fail"),
        _result("epson", "WF-2850", "pass"),
        _result("levoit", "Core 300", "blocked"),
    ]
    results = [
        _result("alorair", "Sentinel HD55", "fail", "0 results, wanted 1"),  # broke both nights: counts
        _result("epson", "WF-2850", "error", "FetchError: Server disconnected"),  # tonight only: watched
        _result("levoit", "Core 300", "pass"),
        _result("dewalt", "DWE575SB", "fail", "0 results, wanted 1", year=2024),  # not in the previous run
    ]
    text, n = breakage(results, previous=previous)
    assert n == 1
    assert "**1 of 4 cases passed**" in text
    assert "in this run and\nthe one before it" in text
    assert "### AlorAir (`alorair`, ✓ works)" in text
    assert "### ▲ Watching: broke in this run only" in text
    watching = text.split("### ▲ Watching")[1]
    assert "Epson (`epson`, ✓ works): ! error: `WF-2850`: `FetchError: Server disconnected`" in watching
    assert "✗ fail: `2024 DWE575SB`" in watching
    assert "Sentinel HD55" not in watching
    assert "### Epson" not in text  # a watched case gets no section of its own


def test_breakage_with_nothing_broken_twice_counts_nothing():
    text, n = breakage(
        [_result("epson", "WF-2850", "error", "timed out")], previous=[_result("epson", "WF-2850", "pass")]
    )
    assert n == 0
    assert "✓ Nothing broke in both this run and the one before it." in text
    assert "▲ Watching" in text


def test_breakage_lists_cases_that_passed_on_the_second_try():
    r = _result("epson", "WF-2850", "pass", "owners_manual: Epson WF-2850 User's Guide")
    r["first_try"] = {"status": "error", "message": "FetchError: Server disconnected"}
    text, n = breakage([r, _result("epson", "ET-2800", "pass")])
    assert n == 0
    assert "✓ Every case that ran passed." in text
    assert "### ⟳ Passed on the second try" in text
    assert (
        "- Epson (`epson`, ✓ works): `WF-2850`, first try ! error: `FetchError: Server disconnected`" in text
    )
    assert "ET-2800" not in text


def test_cli_report_with_previous_exits_1_only_for_a_case_broken_twice(tmp_path):
    now, before = tmp_path / "now.json", tmp_path / "before.json"
    now.write_text(json.dumps([_result("alorair", "Galaxy 60", "fail")]), encoding="utf-8")
    before.write_text(json.dumps([_result("alorair", "Galaxy 60", "pass")]), encoding="utf-8")
    assert cli.main(["adapters", "report", str(now)]) == 1
    assert cli.main(["adapters", "report", str(now), "--previous", str(before)]) == 0
    before.write_text(json.dumps([_result("alorair", "Galaxy 60", "error")]), encoding="utf-8")
    assert cli.main(["adapters", "report", str(now), "--previous", str(before)]) == 1


def _fake_run_case(script):
    """A stand-in for testing.run_case: each model's statuses in turn, and a log of every call."""
    calls = []

    def fake(adapter, case, **kw):
        calls.append(case.model)
        statuses = script.get(case.model, ["pass"])
        status = statuses[min(calls.count(case.model), len(statuses)) - 1]
        return CaseResult(adapter.id, case.model, status, f"{status} on try {calls.count(case.model)}")

    return fake, calls


def test_cli_recheck_tries_failed_and_errored_cases_once_more(tmp_path, monkeypatch, capsys):
    fake, calls = _fake_run_case(
        {"Galaxy 60": ["error", "pass"], "Sentinel HD55": ["fail", "fail"], "XP-6000": ["blocked"]}
    )
    monkeypatch.setattr(testing, "run_case", fake)
    slept = []
    monkeypatch.setattr(cli.time, "sleep", slept.append)
    out = tmp_path / "live.json"
    argv = ["adapters", "test", "alorair", "epson", "--live", "--recheck", "90", "--json", str(out)]
    assert cli.main(argv) == 1  # Sentinel HD55 failed twice
    assert slept == [90.0]
    assert calls.count("Galaxy 60") == 2
    assert calls.count("Sentinel HD55") == 2
    assert calls.count("XP-6000") == 1  # blocked: never tried again
    assert calls.count("ET-2800") == 1  # passed: not tried again
    results = {r["model"]: r for r in json.loads(out.read_text(encoding="utf-8"))}
    assert results["Galaxy 60"]["status"] == "pass"
    assert results["Galaxy 60"]["first_try"] == {"status": "error", "message": "error on try 1"}
    assert results["Sentinel HD55"]["first_try"]["status"] == "fail"
    assert results["XP-6000"]["first_try"] is None
    assert "⟳ 2 case(s) failed or errored; trying each once more in 90s" in capsys.readouterr().out


def test_cli_recheck_needs_a_live_run_and_a_broken_case(monkeypatch):
    fake, calls = _fake_run_case({"Galaxy 60": ["error"]})
    monkeypatch.setattr(testing, "run_case", fake)
    slept = []
    monkeypatch.setattr(cli.time, "sleep", slept.append)
    assert cli.main(["adapters", "test", "alorair", "--recheck", "90"]) == 1  # offline: no second try
    assert cli.main(["adapters", "test", "alorair", "--live"]) == 1  # no --recheck: no second try
    assert calls.count("Galaxy 60") == 2 and slept == []
    fake, calls = _fake_run_case({})
    monkeypatch.setattr(testing, "run_case", fake)
    assert cli.main(["adapters", "test", "alorair", "--live", "--recheck", "90"]) == 0
    assert slept == []  # nothing broke, so no pause


def test_second_try_leaves_a_blocked_or_passing_case_alone(monkeypatch):
    monkeypatch.setattr(testing, "run_case", lambda *a, **kw: pytest.fail("no second request"))
    a = Registry().get("alorair")
    for status in ("blocked", "pass", "skip"):
        first = CaseResult("alorair", "Galaxy 60", status)
        assert testing.second_try(a, a.spec.tests[0], first) is first
