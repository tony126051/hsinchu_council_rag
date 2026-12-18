"""回答輸出：結構化結果與人可讀渲染。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class AnswerOutput:
    question: str
    case_id: str
    status: str
    claims: list[dict]
    citations: dict
    coverage: dict
    missing: list[str]
    model: dict
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "case_id": self.case_id,
            "status": self.status,
            "claims": self.claims,
            "citations": self.citations,
            "coverage": self.coverage,
            "missing": self.missing,
            "model": self.model,
        }


_TYPE_LABEL = {
    "proposal": "提案／要求",
    "agency_response": "縣府回應",
    "formal_decision": "正式決議",
}


def render_answer(out: AnswerOutput) -> str:
    lines = [f"狀態：{out.status}"]
    if out.claims:
        lines.append(f"簡答：{out.claims[0]['text']}")
        lines.append("")
        lines.append("主張（依時間）：")
        order: dict[str, int] = {}
        for i, claim in enumerate(out.claims, 1):
            dates = [
                out.citations[cid]["meeting_date"]
                for cid in claim["citation_ids"]
                if cid in out.citations and out.citations[cid]["meeting_date"]
            ]
            date = min(dates) if dates else "（無日期）"
            lines.append(f"  {i}. [{_TYPE_LABEL.get(claim['type'], claim['type'])}] {date} {claim['text']}")
            lines.append(f"     引用：{', '.join(claim['citation_ids'])}")
            for cid in claim["citation_ids"]:
                order.setdefault(cid, len(order) + 1)
    else:
        lines.append("簡答：已收錄來源未找到可回答的證據。")

    if out.citations:
        lines.append("")
        lines.append("引用：")
        index = {cid: i for i, cid in enumerate(
            sorted(out.citations, key=lambda c: (out.citations[c]["meeting_date"] or "", c)), 1
        )}
        for cid in sorted(out.citations, key=lambda c: (out.citations[c]["meeting_date"] or "", c)):
            c = out.citations[cid]
            pages = []
            if c["source_page"]:
                pages.append(f"來源頁 {c['source_page']}")
            if c["printed_page"]:
                pages.append(f"印刷頁 {c['printed_page']}")
            lines.append(
                f"  [{index[cid]}] {c['meeting_date'] or '（無日期）'} "
                f"{c['speaker'] or '（無發言者）'}（{c['doc_type']}）"
                f"{'／'.join(pages)}"
            )
            lines.append(f"      {c['source_url'] or '（無公開連結）'}")

    lines.append("")
    cov = out.coverage
    lines.append(
        f"資料涵蓋：{cov['documents']} 份文件，"
        f"{cov['date_min'] or '?'} ~ {cov['date_max'] or '?'}"
    )
    if out.missing:
        lines.append("缺口：")
        for item in out.missing:
            lines.append(f"  - {item}")
    return "\n".join(lines)
