from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from importlib.resources import files

import pytest

from omop_semantics import main
from omop_semantics.audit import (
    ConceptFacts,
    Replacement,
    Status,
    Verdict,
    build_report,
    collect_concept_refs,
    render_text,
    runtime_concept_ids,
)
from omop_semantics.audit.references import ConceptRef
from omop_semantics.runtime.default_valuesets import runtime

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


# --- SQL lookup and CLI (need the audit extra) ---------------------------------


@pytest.fixture
def vocab_engine():
    sa = pytest.importorskip("sqlalchemy")
    pytest.importorskip("oa_configurator")
    from omop_semantics.audit import vocabulary as vocab

    engine = sa.create_engine("sqlite://").execution_options(
        schema_translate_map={"vocab": None, "primary": None}
    )
    vocab._metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(
            vocab.concept.insert(),
            [
                dict(concept_id=1, concept_name="one", domain_id="Observation", vocabulary_id="SNOMED",
                     concept_class_id="Finding", standard_concept="S", invalid_reason=None),
                # Athena loads often store absent flags as empty strings.
                dict(concept_id=2, concept_name="two", domain_id="Observation", vocabulary_id="SNOMED",
                     concept_class_id="Finding", standard_concept="", invalid_reason=""),
                dict(concept_id=3, concept_name="three", domain_id="Observation", vocabulary_id="SNOMED",
                     concept_class_id="Finding", standard_concept=None, invalid_reason="U"),
                dict(concept_id=20, concept_name="twenty", domain_id="Observation", vocabulary_id="SNOMED",
                     concept_class_id="Finding", standard_concept="S", invalid_reason=None),
            ],
        )
        conn.execute(
            vocab.concept_relationship.insert(),
            [
                dict(concept_id_1=2, concept_id_2=20, relationship_id="Maps to", invalid_reason=None),
                dict(concept_id_1=2, concept_id_2=2, relationship_id="Maps to", invalid_reason=None),
                dict(concept_id_1=3, concept_id_2=20, relationship_id="Maps to", invalid_reason="D"),
                dict(concept_id_1=3, concept_id_2=1, relationship_id="Is a", invalid_reason=None),
            ],
        )
        conn.execute(vocab.vocabulary.insert(), [dict(vocabulary_id="None", vocabulary_version="v5.0 SQLITE")])
    yield engine
    engine.dispose()


def test_sql_lookup_normalises_flags_and_filters_replacements(vocab_engine) -> None:
    from omop_semantics.audit.vocabulary import SqlConceptLookup

    lookup = SqlConceptLookup(vocab_engine)
    facts = lookup.concepts({1, 2, 3, 99})
    assert set(facts) == {1, 2, 3}
    assert facts[2].standard_concept is None and facts[2].invalid_reason is None
    assert facts[2].status is Status.NON_STANDARD
    assert facts[3].status is Status.INVALID
    # Self-maps, invalid relationships and other relationship types are dropped.
    assert lookup.replacements({2, 3}) == {2: [Replacement("Maps to", 20, "twenty", "S")]}
    assert lookup.vocabulary_version() == "v5.0 SQLITE"


def test_cli_prints_a_report_and_exits_zero_despite_drift(vocab_engine, monkeypatch, capsys) -> None:
    from omop_semantics.audit import vocabulary

    monkeypatch.setattr(
        vocabulary, "open_vocabulary_engine", lambda database=None: (vocab_engine, "sqlite test")
    )
    assert main(["audit-concepts"]) == 0
    out = capsys.readouterr().out
    assert "Vocabulary:  sqlite test" in out
    assert "MISSING: not in your local concept table" in out


def test_cli_explains_how_to_connect_when_nothing_is_configured(monkeypatch, capsys) -> None:
    pytest.importorskip("oa_configurator")
    from omop_semantics.audit import vocabulary

    def no_config():
        raise FileNotFoundError("no stack config")

    monkeypatch.setattr(vocabulary, "load_stack_config", no_config)
    monkeypatch.delenv("ENGINE_CDM", raising=False)
    monkeypatch.delenv("ENGINE", raising=False)
    assert main(["audit-concepts"]) == 2
    assert "omop-config configure omop_semantics" in capsys.readouterr().err
