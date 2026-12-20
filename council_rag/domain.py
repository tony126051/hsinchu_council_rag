"""Domain Pack：單一 RAG 場景的可設定層。

一個 Domain Pack 是一個目錄（或在 `domains/` 下的 id），至少包含 `domain.json`。
它把「場景相關」的東西集中起來，程式碼保持通用：

- 詞表與錨點（校名、地點、案號、同義詞、人名以外的保護詞）
- Prompt 覆寫（system／map／refine／refine_subq）
- 答案驗證政策（主張類型、正式決議類型、正式議事文件型別）
- 評測題目集路徑
- 資料 manifest 路徑

用法：
    pack = load_domain("hsinchu-council")      # domains/hsinchu-council/
    pack = load_domain("domains/hsinchu-council/domain.json")
    pack = load_domain(Path("my-domain/domain.json"))
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOMAINS_DIR = ROOT / "domains"


class DomainError(ValueError):
    """Domain Pack 設定有誤。"""


@dataclass(frozen=True)
class DomainPack:
    domain_id: str
    name: str
    path: Path
    case: dict
    prompt_overrides: dict[str, str] = field(default_factory=dict)
    prompt_version: str | None = None
    claim_types: tuple[str, ...] | None = None
    formal_claim_type: str | None = None
    formal_doc_types: tuple[str, ...] | None = None
    min_cjk_ratio: float | None = None
    questions: Path | None = None
    manifest: Path | None = None
    db: Path | None = None


def resolve_domain(ref: str | Path) -> Path:
    """把 id、目錄或檔案路徑解析成 domain.json 路徑。"""
    path = Path(ref)
    if path.is_file():
        return path.resolve()
    if path.is_dir() and (path / "domain.json").is_file():
        return (path / "domain.json").resolve()
    candidate = DOMAINS_DIR / str(ref) / "domain.json"
    if candidate.is_file():
        return candidate.resolve()
    raise DomainError(f"找不到 Domain Pack：{ref}（可用 id 或 domain.json 路徑）")


def _load_json(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DomainError(f"{path} 不是合法 JSON：{exc}") from exc
    if not isinstance(raw, dict):
        raise DomainError(f"{path} 必須是 JSON 物件")
    return raw


def _optional_path(base: Path, value, what: str) -> Path | None:
    if not value:
        return None
    path = (base / str(value)).resolve()
    if not path.is_file():
        raise DomainError(f"{what}不存在：{value}（相對於 {base}）")
    return path


def _case(raw: dict, base: Path) -> dict:
    case: dict = {}
    case_file = raw.get("case_file")
    if case_file:
        path = _optional_path(base, case_file, "case_file ")
        case = _load_json(path)
    case = dict(case)

    for key in ("case_id", "case_name"):
        if raw.get(key):
            case[key] = raw[key]

    entities = raw.get("entities") or {}
    if not isinstance(entities, dict):
        raise DomainError("entities 必須是物件")
    for key, value in entities.items():
        if key == "synonyms":
            if not isinstance(value, dict):
                raise DomainError("entities.synonyms 必須是物件")
            merged = dict(case.get("synonyms") or {})
            for word, alternatives in value.items():
                merged[word] = [a for a in (alternatives or []) if a]
            case["synonyms"] = merged
        elif isinstance(value, list):
            case[key] = [v for v in value if v]
        else:
            raise DomainError(f"entities.{key} 必須是字串陣列")

    # anchors 是查詢聚焦用的主題錨點；schools 是舊鍵，保留相容。
    anchors = case.get("anchors") or case.get("schools") or []
    if anchors:
        case["anchors"] = list(anchors)
        case.setdefault("schools", list(anchors))
    return case


def _prompts(raw: dict, base: Path) -> tuple[dict[str, str], str | None]:
    prompts = raw.get("prompts") or {}
    if not isinstance(prompts, dict):
        raise DomainError("prompts 必須是物件")
    overrides: dict[str, str] = {}
    for key in ("system", "map", "refine", "refine_subq"):
        value = prompts.get(key)
        if not value:
            continue
        if str(value).endswith((".md", ".txt")):
            path = _optional_path(base, value, f"prompts.{key} ")
            overrides[key] = path.read_text(encoding="utf-8").strip()
        else:
            overrides[key] = str(value)
    version = prompts.get("version")
    return overrides, str(version) if version else None


def _answer(raw: dict) -> dict:
    answer = raw.get("answer") or {}
    if not isinstance(answer, dict):
        raise DomainError("answer 必須是物件")
    claim_types = answer.get("claim_types")
    if claim_types is not None and (
        not isinstance(claim_types, list) or not all(isinstance(t, str) for t in claim_types)
    ):
        raise DomainError("answer.claim_types 必須是字串陣列")
    formal_doc_types = answer.get("formal_doc_types")
    if formal_doc_types is not None and (
        not isinstance(formal_doc_types, list)
        or not all(isinstance(t, str) for t in formal_doc_types)
    ):
        raise DomainError("answer.formal_doc_types 必須是字串陣列")
    ratio = answer.get("min_cjk_ratio")
    if ratio is not None and (
        not isinstance(ratio, (int, float)) or not 0 <= ratio <= 1
    ):
        raise DomainError("answer.min_cjk_ratio 必須是 0–1 的數字")
    return {
        "claim_types": tuple(claim_types) if claim_types else None,
        "formal_claim_type": answer.get("formal_claim_type"),
        "formal_doc_types": tuple(formal_doc_types) if formal_doc_types else None,
        "min_cjk_ratio": answer.get("min_cjk_ratio"),
    }


def load_domain(ref: str | Path) -> DomainPack:
    path = resolve_domain(ref)
    base = path.parent
    raw = _load_json(path)

    domain_id = raw.get("domain_id")
    if not domain_id:
        raise DomainError(f"{path} 缺少 domain_id")

    prompt_overrides, prompt_version = _prompts(raw, base)
    answer = _answer(raw)
    source = raw.get("source") or {}
    evaluation = raw.get("eval") or {}
    if not isinstance(source, dict) or not isinstance(evaluation, dict):
        raise DomainError("source 與 eval 必須是物件")

    return DomainPack(
        domain_id=str(domain_id),
        name=str(raw.get("name") or domain_id),
        path=path,
        case=_case(raw, base),
        prompt_overrides=prompt_overrides,
        prompt_version=prompt_version,
        claim_types=answer["claim_types"],
        formal_claim_type=answer["formal_claim_type"],
        formal_doc_types=answer["formal_doc_types"],
        min_cjk_ratio=answer["min_cjk_ratio"],
        questions=_optional_path(base, evaluation.get("questions"), "eval.questions "),
        manifest=_optional_path(base, source.get("manifest"), "source.manifest "),
        db=(base / str(raw["db"])).resolve() if raw.get("db") else None,
    )
