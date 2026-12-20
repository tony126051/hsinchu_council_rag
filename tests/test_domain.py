"""Domain Pack 載入器測試。"""

import json

import pytest

from council_rag.domain import DomainError, load_domain, resolve_domain


def test_load_hsinchu_domain():
    pack = load_domain("hsinchu-council")
    assert pack.domain_id == "hsinchu-council"
    assert pack.case["case_id"] == "hsq-songlin"
    assert "松林國小" in pack.case["anchors"]
    assert pack.case["anchors"] == pack.case["schools"]  # 舊鍵相容
    assert pack.questions is not None and pack.questions.is_file()
    assert pack.manifest is not None and pack.manifest.is_file()
    assert pack.formal_claim_type == "formal_decision"
    assert set(pack.formal_doc_types) == {"minutes", "bill"}


def test_year_domain_has_separate_db_and_language_guard():
    pack = load_domain("hsinchu-council-2024")
    assert pack.db is not None and pack.db.name == "council-2024.db"
    assert pack.min_cjk_ratio == 0.2


def test_resolve_by_id_directory_and_file():
    by_id = resolve_domain("hsinchu-council")
    by_dir = resolve_domain("domains/hsinchu-council")
    by_file = resolve_domain("domains/hsinchu-council/domain.json")
    assert by_id == by_dir == by_file


def test_inline_entities_and_prompt_files(tmp_path):
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "system.md").write_text("你是測試助理。", encoding="utf-8")
    path = tmp_path / "domain.json"
    path.write_text(
        json.dumps(
            {
                "domain_id": "inline",
                "entities": {
                    "anchors": ["甲校"],
                    "synonyms": {"步道": ["人行道"]},
                },
                "prompts": {"system": "prompts/system.md", "version": "prompt-test"},
                "answer": {"formal_doc_types": ["minutes"]},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    pack = load_domain(path)
    assert pack.case["anchors"] == ["甲校"]
    assert pack.case["schools"] == ["甲校"]
    assert pack.case["synonyms"]["步道"] == ["人行道"]
    assert pack.prompt_overrides["system"] == "你是測試助理。"
    assert pack.prompt_version == "prompt-test"
    assert pack.formal_doc_types == ("minutes",)


def test_case_file_merge(tmp_path):
    (tmp_path / "case.json").write_text(
        json.dumps({"case_id": "x", "schools": ["舊校"]}, ensure_ascii=False),
        encoding="utf-8",
    )
    path = tmp_path / "domain.json"
    path.write_text(
        json.dumps(
            {"domain_id": "merge", "case_file": "case.json", "entities": {"locations": ["某路"]}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    pack = load_domain(path)
    assert pack.case["schools"] == ["舊校"]
    assert pack.case["anchors"] == ["舊校"]
    assert pack.case["locations"] == ["某路"]


def test_missing_domain_id(tmp_path):
    path = tmp_path / "domain.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(DomainError):
        load_domain(path)


def test_unknown_domain():
    with pytest.raises(DomainError):
        load_domain("no-such-domain")


def test_missing_prompt_file(tmp_path):
    path = tmp_path / "domain.json"
    path.write_text(
        json.dumps({"domain_id": "x", "prompts": {"system": "nope.md"}}),
        encoding="utf-8",
    )
    with pytest.raises(DomainError):
        load_domain(path)


def test_bad_json(tmp_path):
    path = tmp_path / "domain.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(DomainError):
        load_domain(path)
