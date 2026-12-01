from datetime import date
import json

import pytest
from shape_fixtures import write_shapes

from omop_semantics.projection import (
    EstimatedDate,
    IssueCode,
    ProjectionIssue,
    ShapeBinding,
    ShapeLoadError,
    ShapeRuntime,
)


def _death_shape():
    return {
        "name": "m1_death",
        "version": "1",
        "roles": ["death_type", "deathyr", "deathmo", "deathdy", "deceased"],
        "context": ["milestone_form_date", "verified_death_date"],
        "optional_context": ["verified_death_date"],
        "rows": [
            {
                "id": "death",
                "profile": "death_simple",
                "concept": {"role": "death_type"},
                "value": {"kind": "presence"},
                "suppress_when": {
                    "source": {"role": "deceased"},
                    "test": "not_in",
                    "codes": ["1"],
                },
                "context": {
                    "event_date": [
                        {
                            "parts": {
                                "year": {"role": "deathyr"},
                                "month": {"role": "deathmo"},
                                "day": {"role": "deathdy"},
                                "unknown_codes": {"month": ["99"], "day": ["99"]},
                                "estimate": {
                                    "month": "december_31",
                                    "day": "last_day_of_month",
                                },
                            },
                        },
                        {"source": {"context": "verified_death_date"}},
                    ],
                    "event_date_not_after": {"context": "milestone_form_date"},
                },
            }
        ],
    }


@pytest.fixture
def death_shape(tmp_path):
    shape = _death_shape()
    parts_runtime = ShapeRuntime.from_yaml_paths([write_shapes(tmp_path, shape)])
    binding = ShapeBinding(
        shape=shape["name"],
        roles={name: name for name in shape["roles"]},
        context={
            "milestone_form_date": "visitdate_m1",
            "verified_death_date": "verified",
        },
    )
    return parts_runtime, binding


def test_complete_parts_match_iso_source_in_packaged_death_profile(death_shape):
    runtime, binding = death_shape
    record = {"death_type": 0, "deceased": 1, "visitdate_m1": "2024-02-29"}
    parts = runtime.project(
        binding, record | {"deathyr": 2024, "deathmo": "02", "deathdy": 29}
    )
    iso = runtime.project(binding, record | {"verified": "2024-02-29"})
    assert parts.status == iso.status == "ok"
    assert parts.rows == iso.rows
    assert parts.rows[0].profile.cdm_table == "death"
    assert parts.rows[0].fields == {
        "death_type_concept_id": 0,
        "death_date": date(2024, 2, 29),
    }
    assert parts.estimated_dates == iso.estimated_dates == ()
    assert runtime.project(binding, record | {"deceased": 0}).status == "suppressed"


@pytest.mark.parametrize(
    "values,expected",
    [
        pytest.param(
            {"deathmo": 2, "deathdy": "99"},
            {
                "known_parts": {"year": 2024, "month": 2},
                "unknown_codes": {"day": "99"},
                "imputed_parts": {"day": 29},
                "estimated_date": "2024-02-29",
                "final_date": "2024-02-29",
            },
            id="unknown-day",
        ),
        pytest.param(
            {"deathmo": 99, "deathdy": "99"},
            {
                "unknown_codes": {"month": "99", "day": "99"},
                "imputed_parts": {"month": 12, "day": 31},
                "estimated_date": "2024-12-31",
                "final_date": "2024-12-31",
            },
            id="both-unknown",
        ),
        pytest.param(
            {
                "deathyr": 2026,
                "deathmo": 99,
                "deathdy": 99,
                "visitdate_m1": "2026-12-01",
            },
            {
                "known_parts": {"year": 2026},
                "unknown_codes": {"month": "99", "day": "99"},
                "imputed_parts": {"month": 12, "day": 31},
                "estimated_date": "2026-12-31",
                "final_date": "2026-12-01",
            },
            id="both-unknown-clamped-within-known-year",
        ),
        pytest.param(
            {"deathmo": 99, "deathdy": 12, "visitdate_m1": "2024-11-20"},
            {
                "unknown_codes": {"month": "99"},
                "imputed_parts": {"month": 12, "day": 31},
                "dropped_day": 12,
                "estimated_date": "2024-12-31",
                "final_date": "2024-11-20",
            },
            id="day-dropped-and-clamped",
        ),
        pytest.param(
            {"deathmo": 2, "deathdy": None, "visitdate_m1": "2024-02-20"},
            {
                "known_parts": {"year": 2024, "month": 2},
                "unknown_codes": {},
                "imputed_parts": {"day": 29},
                "estimated_date": "2024-02-29",
                "final_date": "2024-02-20",
            },
            id="blank-day-clamped",
        ),
    ],
)
def test_death_date_estimate_provenance(death_shape, values, expected):
    runtime, binding = death_shape
    record = {
        "death_type": 0,
        "deceased": 1,
        "deathyr": 2024,
        "visitdate_m1": "2025-01-01",
    }
    result = runtime.project(binding, record | values)
    assert result.status == "ok"
    assert result.rows[0].fields["death_date"] == date.fromisoformat(
        expected["final_date"]
    )
    assert isinstance(result.estimated_dates[0], EstimatedDate)
    provenance = {
        "row": "death",
        "slot": "death_date",
        "source_index": 0,
        "known_parts": {"year": 2024},
        "dropped_day": None,
    }
    assert json.loads(json.dumps(result.to_dict()))["estimated_dates"] == [
        provenance | expected
    ]


@pytest.mark.parametrize(
    "values,code,slot",
    [
        (
            {"deathyr": 2024, "deathmo": 2, "deathdy": 30},
            IssueCode.invalid_input,
            "death_date",
        ),
        (
            {"deathyr": 2024, "deathmo": 4, "deathdy": 1},
            IssueCode.invalid_input,
            "death_date",
        ),
        ({"verified": "2024-04-01"}, IssueCode.invalid_input, "death_date"),
        (
            {
                "deathyr": 2025,
                "deathmo": 99,
                "deathdy": 99,
                "visitdate_m1": "2024-06-01",
            },
            IssueCode.invalid_input,
            "death_date",
        ),
        (
            {
                "deathyr": 2024,
                "deathmo": "09",
                "deathdy": 99,
                "visitdate_m1": "2024-06-01",
            },
            IssueCode.invalid_input,
            "death_date",
        ),
        ({"visitdate_m1": ""}, IssueCode.missing_input, "event_date_not_after"),
        (
            {"visitdate_m1": "March 2024"},
            IssueCode.invalid_input,
            "event_date_not_after",
        ),
    ],
    ids=[
        "impossible",
        "parts-after-report",
        "iso-after-report",
        "estimated-after-report-year",
        "estimated-after-report-month",
        "missing-bound",
        "invalid-bound",
    ],
)
def test_date_failures_withhold_death_row(death_shape, values, code, slot):
    runtime, binding = death_shape
    record = {
        "death_type": 0,
        "deceased": 1,
        "visitdate_m1": "2024-03-01",
        "verified": "2024-02-29",
    }
    result = runtime.project(binding, record | values)
    assert result.status == (
        "partial" if code == IssueCode.missing_input else "invalid"
    )
    assert result.rows == result.estimated_dates == ()
    assert result.issues == (ProjectionIssue("death", slot, code),)


def test_missing_year_falls_through_or_withholds_without_fallback(death_shape):
    runtime, binding = death_shape
    record = {
        "death_type": 0,
        "deceased": 1,
        "deathmo": 99,
        "deathdy": 12,
        "visitdate_m1": "2024-03-01",
    }
    result = runtime.project(binding, record | {"verified": "2024-02-10"})
    assert result.rows[0].fields["death_date"] == date(2024, 2, 10)
    assert result.estimated_dates == ()
    missing = runtime.project(binding, record)
    assert missing.status == "partial"
    assert missing.rows == missing.estimated_dates == ()
    assert missing.issues == (
        ProjectionIssue("death", "death_date", IssueCode.missing_input),
    )


@pytest.mark.parametrize("part", ["year", "month", "day"])
def test_compiles_every_date_part_input(tmp_path, part):
    shape = _death_shape()
    shape["rows"][0]["context"]["event_date"][0]["parts"][part] = {"role": "undeclared"}
    with pytest.raises(ShapeLoadError, match=rf"event_date\[0\]\.parts\.{part}"):
        ShapeRuntime.from_yaml_paths([write_shapes(tmp_path, shape)])
