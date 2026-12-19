from council_rag.models import Document
from pipeline.ingest.adapters import Turn
from pipeline.ingest.chunker import MAX_CHARS, chunk_bill, chunk_transcript, split_text

DOC = Document(
    doc_id="d1", case_id="c", meeting_id="m", meeting_date="2024-01-01",
    title="t", doc_type="transcript", source_url=None, retrieved_at=None,
    source_revision=None, sha256="0" * 64, attribution=None, raw_file=None,
)


def test_short_text_not_split():
    assert split_text("好。") == ["好。"]
    assert split_text("") == []


def test_long_text_split_at_sentence_and_lossless():
    text = "第一段。" * 400  # 1600 字
    parts = split_text(text)
    assert len(parts) >= 2
    assert all(len(p) <= MAX_CHARS for p in parts)
    assert "".join(parts) == text


def test_hard_split_when_no_sentence_boundary():
    text = "字" * 3000
    parts = split_text(text)
    assert len(parts) == 3
    assert "".join(parts) == text


def test_short_ruling_kept():
    turns = [
        Turn(0, "議員", "好。", None, None),
        Turn(1, "處長", "已辦理。", None, None),
    ]
    chunks = chunk_transcript(DOC, turns)
    assert [c.original_text for c in chunks] == ["好。", "已辦理。"]
    assert chunks[0].chunk_id == "d1:t0000-0000"
    assert chunks[0].search_text  # norm 後非空


def test_speaker_name_included_in_index_text():
    chunks = chunk_transcript(DOC, [Turn(0, "吳傳地", "通學步道太窄。", None, None)])
    assert "通學步道" in chunks[0].search_text
    assert "吳傳地" in chunks[0].search_text


def test_title_included_in_index_text():
    doc = Document(
        **{
            **DOC.__dict__,
            "doc_id": "bill-x",
            "doc_type": "bill",
            "title": "交通旅遊類乙417號：行穿線改善",
        }
    )
    chunks = chunk_bill(doc, "案由：請改善。")
    assert "乙417號" in chunks[0].search_text


def test_split_turn_has_suffix_ids():
    long = "句子。" * 500
    chunks = chunk_transcript(DOC, [Turn(7, None, long, None, None)])
    assert len(chunks) > 1
    assert chunks[0].chunk_id == "d1:t0007-0007:s1"
    assert chunks[1].chunk_id == "d1:t0007-0007:s2"
    assert chunks[0].turn_start == chunks[0].turn_end == 7


def test_bill_chunk_renders_fields():
    doc = Document(**{**DOC.__dict__, "doc_id": "bill-x", "doc_type": "bill"})
    bill = {"案由": "請改善。", "說明": "已函復。", "議決": "辦理中", "審查意見": None}
    chunks = chunk_bill(doc, "案由：請改善。\n說明：已函復。\n議決：辦理中")
    assert len(chunks) == 1
    assert chunks[0].chunk_id == "bill-x:t0000-0000"
    assert "議決：辦理中" in chunks[0].original_text
    assert "辦理中" in chunks[0].search_text
