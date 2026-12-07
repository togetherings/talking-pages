"""Tests for the Talking Pages builder (talking_pages/). Run them with:

    python -m pytest tests

The last test builds the read-along of the fixture book and its LibriVox chapter: it needs ffmpeg, and takes a
minute or two.
"""
import os
import shutil
import zipfile

import pytest
from lxml import etree

from talking_pages import build, check, convert, epub, glossary, lexicon, words

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures")
BOOK = os.path.join(FIXTURES, "west-african-folk-tales-gutenberg.epub")
AUDIO = os.path.join(FIXTURES, "west-african-folk-tales-01-librivox.mp3")
XHTML = "http://www.w3.org/1999/xhtml"


def page(body):
    return etree.fromstring(('<html xmlns="%s" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>t</title></head>'
                             "<body>%s</body></html>" % (XHTML, body)).encode())


# ---------------------------------------------------------------- SMIL clock values
@pytest.mark.parametrize("value, expected", [
    ("12.5s", 12.5), ("250ms", 0.25), ("1.5min", 90), ("1h", 3600), ("0:01:02.5", 62.5), ("01:02.5", 62.5), ("7", 7),
])
def test_clock_values(value, expected):
    assert check.seconds(value) == pytest.approx(expected)


def test_clock_written_by_the_builder_reads_back():
    assert check.seconds(build.clock(3725.25)) == pytest.approx(3725.25)


# ---------------------------------------------------------------- words
def test_words_are_wrapped_in_reading_order():
    root = page('<h1>The tale</h1><p>Anansi’s <i>big</i> pot, 1917.</p>')
    found = words.WordWrapper(root).wrap()
    assert [w["text"] for w in found] == ["The", "tale", "Anansi’s", "big", "pot", "1917"]
    assert found[-1]["tokens"] == ["nineteen", "seventeen"]
    spans = root.xpath("//x:span[starts-with(@id, 'tp-w')]", namespaces={"x": XHTML})
    assert [s.text for s in spans] == [w["text"] for w in found]
    assert found[0]["block"] != found[2]["block"]          # a heading and a paragraph


def test_page_numbers_and_captions_are_not_read():
    root = page('<p>One <span class="pagenum">[30]</span> two <span epub:type="pagebreak">31</span> three</p>'
                '<figure><img src="a.png" alt=""/><figcaption>The bees</figcaption></figure>')
    assert [w["text"] for w in words.WordWrapper(root).wrap()] == ["One", "two", "three"]
    root = page('<figure><figcaption>The bees</figcaption></figure>')
    assert [w["text"] for w in words.WordWrapper(root, read_captions=True).wrap()] == ["The", "bees"]


def test_wrapping_keeps_existing_ids_unique():
    root = page('<p id="tp-w0">Hello there</p>')
    words.WordWrapper(root).wrap()
    ids = root.xpath("//@id")
    assert len(ids) == len(set(ids))


# ---------------------------------------------------------------- pronunciations (W3C PLS)
def test_pls_reads_and_writes_ipa():
    names = lexicon.read_pls(open(os.path.join(FIXTURES, "names.pls"), "rb").read())
    assert names["anansi"] and names["nyankupon"]
    again = lexicon.read_pls(lexicon.write_pls(names))
    assert again == names


def test_guesses_a_possessive_from_the_lexicon():
    g = lexicon.Guesser({"nyankupon": ["N", "Y", "AE", "NG", "K", "UW", "P", "AA", "N"]})
    assert g.guess("nyankupon's")[-1] == "Z"
    assert g.used["nyankupon's"][1] == "lexicon"


def test_spelling_rules_give_something_for_any_word():
    assert lexicon.spelling_rules("kwaku")
    assert lexicon.spelling_rules("123") is None


# ---------------------------------------------------------------- glossary (WN-LMF in, EPUB Dictionaries out)
def test_wordnet_gives_the_words_asked_for():
    entries = glossary.read_wordnet(os.path.join(FIXTURES, "sample-wordnet.xml"), {"conceited", "declared"})
    found = entries[0] if isinstance(entries, tuple) else entries
    assert "conceited" in found


# ---------------------------------------------------------------- books in other formats
def test_plain_text_becomes_an_epub(tmp_path):
    txt = tmp_path / "tale.txt"
    txt.write_text("THE TALE\n\nOnce there was a spider.\n\nHe was clever.\n", encoding="utf-8")
    book = convert.to_epub(str(txt), str(tmp_path), log=lambda line: None)
    book.upgrade_to_3()
    out = tmp_path / "tale.epub"
    book.touch()
    book.save(str(out))
    with zipfile.ZipFile(out) as z:
        assert z.infolist()[0].filename == "mimetype"
        assert z.infolist()[0].compress_type == zipfile.ZIP_STORED


def test_epub2_is_upgraded(tmp_path):
    book = epub.Epub.open(BOOK)
    book.upgrade_to_3()
    assert book.version.startswith("3")
    assert any("nav" in i.properties.split() for i in book.manifest.values())
    assert book.toc()


# ---------------------------------------------------------------- the whole build
@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_build_the_fixture_book(tmp_path):
    out = tmp_path / "book.epub"
    report = build.build(BOOK, [AUDIO], out_epub=str(out), out_folder=str(tmp_path / "book"),
                         lexicon_paths=[os.path.join(FIXTURES, "names.pls")],
                         glossary_source=os.path.join(FIXTURES, "sample-wordnet.xml"),
                         narrator="LibriVox volunteer", log=build.Report())
    result = check.check(str(out))
    assert result["problems"] == []
    assert result["overlays"] == 1
    assert result["pars"] > 450                     # the first tale is about 510 words
    assert report.aligned >= 0.95 * result["pars"]
    assert (tmp_path / "book" / "META-INF" / "container.xml").exists()


def test_an_earlier_read_along_is_taken_out():
    book = epub.Epub.open(BOOK)
    book.upgrade_to_3()
    doc = next(i for i, _ in book.spine if b"Anansi" in book.read(i.href))
    before = book.read(doc.href)
    root = etree.fromstring(before)
    words.WordWrapper(root).wrap()
    book.set_file(doc.href, epub.serialize(root))
    book.add_item(book.href("tp-readalong.css"), "x", "text/css", id="tp-readalong-css")
    book.add_item(book.href("doc.smil"), "<smil/>", "application/smil+xml", id="tp-mo-x")
    book.item_element(doc.id).set("media-overlay", "tp-mo-x")
    book.set_meta("media:duration", "0:00:01", refines="#tp-mo-x")
    book.set_meta("media:narrator", "Someone")
    assert book.remove_readalong()
    assert not [i for i in book.manifest.values() if i.id.startswith("tp-") and i.id != "tp-nav"]
    assert book.item_element(doc.id).get("media-overlay") is None
    after = book.read(doc.href)
    assert b"tp-w" not in after
    text = lambda data: "".join(etree.fromstring(data).itertext())
    assert text(after) == text(before)
    assert not book.remove_readalong()
