from pipeline.retrieval.terms import MAX_TERMS, extract_terms

CASE = {
    "schools": ["松林國小"],
    "locations": ["新興路"],
    "case_numbers": ["交通旅遊類乙8號"],
    "synonyms": {"通學步道": ["庇護步道"]},
}


def weights(terms):
    return {t.text: t.weight for t in terms}


def test_protected_terms_first():
    w = weights(extract_terms("松林國小通學步道施工", CASE))
    assert w["松林國小"] == 100
    assert w["通學步道"] == 100
    assert w["施工"] == 2


def test_synonym_is_protected():
    w = weights(extract_terms("庇護步道進度", CASE))
    assert w["庇護步道"] == 100


def test_person_names_are_protected():
    w = weights(extract_terms("吳傳地與何智達各質疑什麼", {}, ["吳傳地", "何智達"]))
    assert w["吳傳地"] == 100
    assert w["何智達"] == 100
    assert "傳地與" not in w  # 人名邊界不再產生無用的 n-gram


def test_long_segment_gets_ngrams():
    w = weights(extract_terms("人行道改善", {}))
    assert w["人行道"] == 3
    assert w["改善"] == 2
    assert w["行道改善"] == 4


def test_short_segment_kept_whole():
    w = weights(extract_terms("施工", {}))
    assert w["施工"] == 2
    assert "施" not in w


def test_stopword_only_gram_dropped():
    assert extract_terms("的嗎", {}) == []


def test_latin_tokens():
    w = weights(extract_terms("TPASS 悠遊卡", {}))
    assert w["tpass"] == 5


def test_dedup_and_cap():
    terms = extract_terms("通學步道通學步道", {})
    texts = [t.text for t in terms]
    assert len(texts) == len(set(texts))
    many = extract_terms("一二三四五六七八九十甲乙丙丁戊己庚辛壬癸" * 3, {})
    assert len(many) <= MAX_TERMS


def test_empty_query():
    assert extract_terms("，。！", {}) == []
