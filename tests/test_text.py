from council_rag.text import normalize


def test_nfkc_and_width():
    assert normalize("ＡＢＣ１２３") == "abc123"


def test_punctuation_to_space_and_collapse():
    assert normalize("松林國小，通學步道！？ 施工。") == "松林國小 通學步道 施工"
    assert normalize("  多   空白\n\t換行  ") == "多 空白 換行"


def test_none_and_empty():
    assert normalize(None) == ""
    assert normalize("") == ""


def test_idempotent():
    once = normalize("松林國小（新豐鄉）通學步道-施工中")
    assert normalize(once) == once
