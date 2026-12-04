from __future__ import annotations

from pathlib import Path

from crawlerama.automation.runner import parse_junit

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="4">
  <testcase classname="tests.test_login" name="test_ok" time="1.25">
    <properties><property name="scenario_id" value="TS-001"/></properties>
  </testcase>
  <testcase classname="tests.test_login" name="test_bad" time="0.5">
    <properties><property name="scenario_id" value="TS-002"/></properties>
    <failure message="AssertionError: nope">trace</failure>
  </testcase>
  <testcase classname="tests.test_login" name="test_broken" time="0.1">
    <error message="fixture exploded">trace</error>
  </testcase>
  <testcase classname="tests.test_login" name="test_later" time="0.0">
    <skipped message="not today"/>
  </testcase>
</testsuite></testsuites>
"""


def test_parse_junit_reads_outcomes_and_scenarios(tmp_path: Path) -> None:
    path = tmp_path / "junit.xml"
    path.write_text(JUNIT)

    results = parse_junit(path)

    assert [(r.name, r.outcome, r.scenario_id) for r in results] == [
        ("test_ok", "passed", "TS-001"),
        ("test_bad", "failed", "TS-002"),
        ("test_broken", "error", ""),
        ("test_later", "skipped", ""),
    ]
    assert results[0].duration == 1.25
    assert results[1].message == "AssertionError: nope"


def test_parse_junit_tolerates_missing_or_broken_files(tmp_path: Path) -> None:
    broken = tmp_path / "junit.xml"
    broken.write_text("<testsuites><testsuite>")

    assert parse_junit(tmp_path / "absent.xml") == []
    assert parse_junit(broken) == []
