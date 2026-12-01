from collections import Counter

import pytest
from shape_fixtures import write_shapes

from omop_semantics.projection import CheckStatus, ShapeBinding, ShapeRuntime
from omop_semantics.runtime.default_valuesets import runtime as registry

QUESTION = 10001
YES = registry.observations.yes_no_answers.yes
NO = registry.observations.yes_no_answers.no
YES_REF = "observations.yes_no_answers.yes"
NO_REF = "observations.yes_no_answers.no"
BINDING = ShapeBinding(shape="fixture_question", roles={"question": "q", "answer": "a"})


class Oracle:
    def __init__(self, answers):
        self.answers = answers
        self.calls = Counter()

    def closed_answer_concept_ids(self, question_concept_id):
        self.calls[question_concept_id] += 1
        return self.answers


def _question_runtime(tmp_path, oracle, *, kind="coded", check=True):
    value = {
        "kind": kind,
        "source": {"role": "answer"},
        "mapping": {
            "code_map": [
                {"code": "Y", "concept": YES_REF},
                {"code": "N", "concept": NO_REF},
            ]
        },
    }
    if check:
        value["check_answer_list"] = True
    if kind == "ordinal":
        value["order"] = [YES_REF, NO_REF]
    shape = {
        "name": BINDING.shape,
        "version": "1",
        "roles": ["question", "answer"],
        "rows": [
            {
                "id": "question",
                "profile": "observation_coded",
                "concept": {"role": "question"},
                "value": value,
            }
        ],
    }
    return ShapeRuntime.from_yaml_paths([write_shapes(tmp_path, shape)], oracle=oracle)


@pytest.mark.parametrize(
    "oracle, raw, answer, status",
    [
        pytest.param(Oracle(frozenset({YES})), "Y", YES, "passed", id="member"),
        pytest.param(Oracle(frozenset({YES})), "N", NO, "failed", id="nonmember"),
        pytest.param(Oracle(frozenset()), "Y", YES, "failed", id="empty-closed-list"),
        pytest.param(Oracle(None), "Y", YES, "passed", id="no-closed-list"),
        pytest.param(None, "Y", YES, "deferred", id="no-oracle"),
        pytest.param(
            Oracle(CheckStatus.deferred), "Y", YES, "deferred", id="unresolved"
        ),
    ],
)
def test_checks_mapped_answer(tmp_path, oracle, raw, answer, status):
    result = _question_runtime(tmp_path, oracle).project(
        BINDING, {"q": QUESTION, "a": raw}
    )
    serialized = result.to_dict()
    assert serialized["constraint_checks"] == [
        {
            "row": "question",
            "slot": "value_as_concept_id",
            "kind": "answer_list",
            "concept_id": answer,
            "reference": str(QUESTION),
            "status": status,
            "origin": "shape",
        }
    ]
    if status == "failed":
        assert result.status == "invalid"
        assert result.rows == ()
    else:
        assert result.status == "ok"
        assert result.rows[0].fields["value_as_concept_id"] == answer


def test_answer_check_is_opt_in(tmp_path):
    oracle = Oracle(frozenset())
    result = _question_runtime(tmp_path, oracle, check=False).project(
        BINDING, {"q": QUESTION, "a": "Y"}
    )
    assert result.status == "ok"
    assert result.constraint_checks == ()
    assert not oracle.calls


@pytest.mark.parametrize("kind", ["coded", "ordinal"])
def test_runtime_rejects_oracle_without_answer_list_method(tmp_path, kind):
    with pytest.raises(
        TypeError,
        match=r"fixture_question.*check_answer_list.*closed_answer_concept_ids",
    ):
        _question_runtime(tmp_path, object(), kind=kind)


def test_oracle_without_answer_list_method_works_without_opt_in(tmp_path):
    runtime = _question_runtime(tmp_path, object(), check=False)
    result = runtime.project(BINDING, {"q": QUESTION, "a": "Y"})
    assert result.status == "ok"
    assert result.constraint_checks == ()


def test_closed_list_cache_retries_deferred_and_reuses_resolved(tmp_path):
    oracle = Oracle(CheckStatus.deferred)
    runtime = _question_runtime(tmp_path, oracle, kind="ordinal")
    record = {"q": QUESTION, "a": "Y"}
    assert runtime.project(BINDING, record).constraint_checks[0].status == "deferred"
    oracle.answers = frozenset({YES})
    result = runtime.project(BINDING, record)
    assert result.constraint_checks[0].status == "passed"
    assert result.rows[0].value_rank == 1
    assert runtime.project(BINDING, record | {"a": "N"}).status == "invalid"
    assert oracle.calls == {QUESTION: 2}
