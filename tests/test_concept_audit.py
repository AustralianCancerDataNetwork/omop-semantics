from __future__ import annotations

import importlib.util
import re
import sys
from collections.abc import Collection, Mapping, Sequence
from importlib.resources import files
from pathlib import Path

import pytest

from omop_semantics import main
from omop_semantics.runtime.default_valuesets import runtime

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit_concepts.py"
_spec = importlib.util.spec_from_file_location("audit_concepts", _SCRIPT)
assert _spec and _spec.loader
audit = importlib.util.module_from_spec(_spec)
sys.modules["audit_concepts"] = audit  # dataclasses resolve their module by name
_spec.loader.exec_module(audit)

ConceptFacts = audit.ConceptFacts
ConceptRef = audit.ConceptRef
Replacement = audit.Replacement
Status = audit.Status
Verdict = audit.Verdict
build_report = audit.build_report
collect_concept_refs = audit.collect_concept_refs
render_text = audit.render_text
runtime_concept_ids = audit.runtime_concept_ids

INSTANCES = files("omop_semantics").joinpath("schema", "instances")


def test_every_concept_id_line_in_the_instance_files_is_collected() -> None:
    refs = collect_concept_refs()
    for entry in INSTANCES.iterdir():
        if not entry.name.endswith(".yaml"):
            continue
        lines = entry.read_text().splitlines()
        expected = {
            (number, int(match.group(1)))
            for number, text in enumerate(lines, start=1)
            if (match := re.search(r"\bconcept_id:\s*(\d+)\s*$", text))
        }
        collected = {
            (ref.line, ref.concept_id) for ref in refs if ref.file == entry.name
        }
        assert collected == expected, entry.name


def test_parent_concepts_are_marked_as_anchors() -> None:
    refs = collect_concept_refs()
    sact = [ref for ref in refs if ref.owner == "sact_drug_classification"]
    assert sact and all(ref.anchor for ref in sact)
    visits = [ref for ref in refs if ref.owner == "visit_modalities"]
    assert visits and not any(ref.anchor for ref in visits)


def test_every_runtime_concept_id_comes_from_an_instance_file() -> None:
    declared = {ref.concept_id for ref in collect_concept_refs()}
    value_sets = runtime_concept_ids(runtime)
    assert set(value_sets) == set(runtime)
    for units in value_sets.values():
        for ids in units.values():
            assert ids <= declared


def _facts(concept_id: int, standard: str | None, invalid: str | None = None) -> ConceptFacts:
    return ConceptFacts(
        concept_id=concept_id,
        concept_name=f"concept {concept_id}",
        domain_id="Observation",
        vocabulary_id="SNOMED",
        concept_class_id="Clinical Finding",
        standard_concept=standard,
        invalid_reason=invalid,
    )


class FakeLookup:
    def __init__(self, rows: Sequence[ConceptFacts], maps: Mapping[int, Sequence[Replacement]]):
        self.rows = {row.concept_id: row for row in rows}
        self.maps = maps
        self.replacement_queries: list[set[int]] = []

    def concepts(self, concept_ids: Collection[int]) -> Mapping[int, ConceptFacts]:
        return {cid: self.rows[cid] for cid in concept_ids if cid in self.rows}

    def replacements(self, concept_ids: Collection[int]) -> Mapping[int, Sequence[Replacement]]:
        self.replacement_queries.append(set(concept_ids))
        return {cid: self.maps[cid] for cid in concept_ids if cid in self.maps}

    def vocabulary_version(self) -> str | None:
        return "v5.0 TEST"


def _ref(concept_id: int, file: str = "enumerators.yaml", owner: str = "unit_a", anchor: bool = False) -> ConceptRef:
    return ConceptRef(concept_id, file, 10, owner, f"label_{concept_id}", anchor)


def _report():
    refs = [_ref(1), _ref(2), _ref(3), _ref(4, anchor=True), _ref(5), _ref(1, file="extra.yaml", owner="Extra")]
    lookup = FakeLookup(
        [_facts(1, "S"), _facts(2, None), _facts(3, "S", invalid="U"), _facts(4, "C")],
        {2: [Replacement("Maps to", 20, "standard two", "S")]},
    )
    value_sets = {
        "clean": {"unit_ok": frozenset({1})},
        "mixed": {"unit_ok": frozenset({1}), "unit_bad": frozenset({2, 3, 5})},
        "classified": {"unit_c": frozenset({4})},
    }
    return build_report(refs, lookup, value_sets=value_sets, source="test db"), lookup


def test_build_report_classifies_each_concept_once() -> None:
    report, lookup = _report()
    statuses = {cid: finding.status for cid, finding in report.findings.items()}
    assert statuses == {
        1: Status.OK,
        2: Status.NON_STANDARD,
        3: Status.INVALID,
        4: Status.CLASSIFICATION,
        5: Status.MISSING,
    }
    # Replacements are only looked up for drifted concepts, in one call.
    assert lookup.replacement_queries == [{2, 3}]
    assert report.findings[1].refs and len(report.findings[1].refs) == 2
    assert report.findings[2].runtime_paths == ("runtime.mixed.unit_bad",)


def test_section_verdicts_take_the_worst_status() -> None:
    report, _ = _report()
    assert report.verdict(report.value_sets["clean"]["unit_ok"]) is Verdict.OK
    assert report.verdict({4}) is Verdict.CHECK
    assert report.verdict({1, 2}) is Verdict.DRIFT
    assert report.verdict({2, 5}) is Verdict.MISSING


def test_render_text_names_sections_problems_and_fixes() -> None:
    report, _ = _report()
    text = render_text(report)
    assert "Version:     v5.0 TEST" in text
    assert re.search(r"OK\s+clean\s+1 concept\n", text)
    assert re.search(r"MISSING\s+mixed\s+3 of 4 concepts need attention", text)
    assert ".unit_bad: 1 not standard, 1 invalid, 1 missing" in text
    assert re.search(r"CHECK\s+classified", text)
    assert 'fix?    Maps to -> 20 "standard two"' in text
    assert "fix?    no valid 'Maps to'" in text  # concept 3 has no replacement
    assert "[anchor: descendants expand from it]" in text
    registry = text.split("Registry instance files")[1].split("\n\n")[0]
    assert "extra.yaml" in registry and "enumerators.yaml" not in registry


def test_render_text_reports_a_clean_vocabulary() -> None:
    refs = [_ref(1)]
    lookup = FakeLookup([_facts(1, "S")], {})
    report = build_report(refs, lookup, value_sets={"vs": {"u": frozenset({1})}}, source="db")
    assert "Every concept is present, valid and standard" in render_text(report)


# --- omop-alchemy lookup and command line (need the audit group) --------------


@pytest.fixture
def vocab_engine():
    sa = pytest.importorskip("sqlalchemy")
    vocab_models = pytest.importorskip("omop_alchemy.cdm.model.vocabulary")
    from datetime import date

    Concept = vocab_models.Concept
    Concept_Relationship = vocab_models.Concept_Relationship
    Vocabulary = vocab_models.Vocabulary
    tables = [Concept.__table__, Concept_Relationship.__table__, Vocabulary.__table__]
    engine = sa.create_engine("sqlite://").execution_options(
        schema_translate_map={table.schema: None for table in tables}
    )
    tables[0].metadata.create_all(engine, tables=tables)
    start, end = date(1970, 1, 1), date(2099, 12, 31)

    def concept(concept_id, name, standard, invalid):
        return dict(concept_id=concept_id, concept_name=name, domain_id="Observation",
                    vocabulary_id="SNOMED", concept_class_id="Finding", concept_code=str(concept_id),
                    standard_concept=standard, invalid_reason=invalid,
                    valid_start_date=start, valid_end_date=end)

    def rel(one, two, relationship_id, invalid=None):
        return dict(concept_id_1=one, concept_id_2=two, relationship_id=relationship_id,
                    invalid_reason=invalid, valid_start_date=start, valid_end_date=end)

    with engine.begin() as conn:
        conn.execute(sa.insert(Concept.__table__), [
            concept(1, "one", "S", None),
            # Athena loads often store absent flags as empty strings.
            concept(2, "two", "", ""),
            concept(3, "three", None, "U"),
            concept(4, "four", None, "U"),
            concept(20, "twenty", "S", None),
            concept(21, "twenty-one", "", None),
        ])
        conn.execute(sa.insert(Concept_Relationship.__table__), [
            rel(2, 20, "Maps to"),
            rel(2, 2, "Maps to"),          # self-map: dropped
            rel(2, 21, "Maps to"),         # non-standard target: dropped
            rel(3, 20, "Maps to", "D"),    # invalid relationship: dropped
            rel(3, 1, "Is a"),             # other relationship: dropped
            rel(4, 21, "Concept replaced by"),  # kept, even to a non-standard target
        ])
        conn.execute(sa.insert(Vocabulary.__table__), [
            dict(vocabulary_id="None", vocabulary_name="OMOP Standardized Vocabularies",
                 vocabulary_version="v5.0 SQLITE", vocabulary_concept_id=44819096),
        ])
    yield engine
    engine.dispose()


def test_alchemy_lookup_normalises_flags_and_filters_replacements(vocab_engine) -> None:
    lookup = audit.AlchemyConceptLookup(vocab_engine)
    facts = lookup.concepts({1, 2, 3, 99})
    assert set(facts) == {1, 2, 3}
    assert facts[2].standard_concept is None and facts[2].invalid_reason is None
    assert facts[2].status is Status.NON_STANDARD
    assert facts[3].status is Status.INVALID
    assert lookup.replacements({2, 3, 4}) == {
        2: [Replacement("Maps to", 20, "twenty", "S")],
        4: [Replacement("Concept replaced by", 21, "twenty-one", None)],
    }
    assert lookup.replacements(set()) == {}
    assert lookup.concepts(set()) == {}
    assert lookup.vocabulary_version() == "v5.0 SQLITE"


def test_script_prints_a_report_and_exits_zero_despite_drift(vocab_engine, monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        audit, "open_vocabulary_engine", lambda database=None: (vocab_engine, "sqlite test")
    )
    assert audit.main([]) == 0
    out = capsys.readouterr().out
    assert "Vocabulary:  sqlite test" in out
    assert "MISSING: not in your local concept table" in out


def test_script_explains_how_to_connect_when_nothing_is_configured(monkeypatch, capsys) -> None:
    alchemy_config = pytest.importorskip("omop_alchemy.config")

    def no_config():
        raise FileNotFoundError("no stack config")

    monkeypatch.setattr(alchemy_config, "load_stack_config", no_config)
    assert audit.main([]) == 2
    assert "omop-config configure omop_alchemy" in capsys.readouterr().err


def test_package_cli_points_at_the_script(capsys) -> None:
    assert main(["audit-concepts"]) == 2
    assert "scripts/audit_concepts.py" in capsys.readouterr().err
