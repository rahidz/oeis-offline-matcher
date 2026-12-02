from pathlib import Path

import pytest

from oeis_matcher.models import SequenceRecord
from oeis_matcher.oeis_data import (
    attach_keywords,
    attach_titles,
    load_keywords,
    load_names,
    load_stripped,
    parse_keywords_line,
    parse_names_line,
    parse_stripped_line,
)


def test_parse_stripped_line_basic():
    line = "A000045 0,1,1,2,3,5,8,13"
    rec = parse_stripped_line(line, max_terms=5)
    assert rec is not None
    assert rec.id == "A000045"
    assert rec.terms == [0, 1, 1, 2, 3]
    assert rec.length == 5


@pytest.mark.parametrize("line", ["A123456 1,2,foo,3", "A123456 ,1,2,,3,"])
def test_parse_stripped_line_rejects_bad_tokens(line):
    with pytest.raises(ValueError, match="A123456: invalid stripped term 3"):
        parse_stripped_line(line)


def test_parse_stripped_line_preserves_oversize_decimal():
    rec = parse_stripped_line("A123456 ,1,-1" + "0" * 5000 + ",3,")
    assert rec is not None
    assert rec.terms == [1, -(10 ** 5000), 3]


def test_title_and_keywords_preserve_sequence_fields():
    rec = SequenceRecord("A123456", [1], 1, offset=(-3, 1), formula="n", has_formula=True, metadata={"k": "v"})
    enriched, = attach_keywords(attach_titles([rec], {"A123456": "Title"}), {"A123456": ["nonn"]})
    assert enriched.offset == rec.offset
    assert enriched.formula == rec.formula
    assert enriched.has_formula and enriched.metadata == rec.metadata


def test_parse_names_line():
    line = "A000045 Fibonacci numbers"
    parsed = parse_names_line(line)
    assert parsed == ("A000045", "Fibonacci numbers")


def test_parse_keywords_line():
    line = "A000045 nonn,easy"
    parsed = parse_keywords_line(line)
    assert parsed == ("A000045", ["nonn", "easy"])


def test_load_helpers_with_gzip(tmp_path: Path):
    stripped_path = tmp_path / "stripped.txt"
    names_path = tmp_path / "names.txt"
    keywords_path = tmp_path / "keywords.txt"

    stripped_path.write_text("A000010 1,1,2,2,4\nA000012 1,1,1", encoding="utf-8")
    names_path.write_text("A000010 Euler totient\nA000012 All 1's", encoding="utf-8")
    keywords_path.write_text("A000010 easy,mult\nA000012 easy\n", encoding="utf-8")

    records = list(load_stripped(stripped_path, max_terms=3))
    assert [r.id for r in records] == ["A000010", "A000012"]
    assert records[0].terms == [1, 1, 2]

    titles = load_names(names_path)
    kws = load_keywords(keywords_path)
    enriched = list(attach_keywords(attach_titles(records, titles), kws))
    assert enriched[0].name == "Euler totient"
    assert enriched[1].name == "All 1's"
    assert enriched[0].keywords == ["easy", "mult"]
