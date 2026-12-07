"""A glossary of the book's words, written the EPUB Dictionaries and Glossaries 1.0 way.

Definitions come from a wordnet in the Global WordNet Association's WN-LMF format (for example Open English
WordNet, CC BY 4.0: download english-wordnet-YYYY.xml.gz once; it's used offline after that). Only words
in the read-along part of the book get entries. The book gets:

- a glossary content document (`properties="glossary"`, outside the reading order): `<dl epub:type="glossary">`
  with `<dt><dfn>` terms and `<dd>` definitions;
- a Search Key Map Document (`application/vnd.epub.search-key-map+xml`, `properties="search-key-map glossary"`)
  that maps every form found in the book (sealed, seals) to its entry (seal).
"""
import gzip
import html
import posixpath
import re

from lxml import etree

XHTML = "application/xhtml+xml"
POS_NAMES = {"n": "noun", "v": "verb", "a": "adjective", "s": "adjective", "r": "adverb"}
MAX_SENSES = 3

# WordNet's "morphy" detachment rules: inflected ending -> base ending, per part of speech.
RULES = {
    "n": [("s", ""), ("ses", "s"), ("xes", "x"), ("zes", "z"), ("ches", "ch"), ("shes", "sh"), ("men", "man"), ("ies", "y")],
    "v": [("s", ""), ("ies", "y"), ("es", "e"), ("es", ""), ("ed", "e"), ("ed", ""), ("ing", "e"), ("ing", "")],
    "a": [("er", ""), ("est", ""), ("er", "e"), ("est", "e")],
    "r": [],
}


def _open(path):
    return gzip.open(path, "rb") if path.endswith(".gz") else open(path, "rb")


def read_wordnet(path, wanted_forms):
    """Entries for the wanted words: {lemma: {"senses": [(pos, definition, example)], "forms": set()}}, and the
    lexicon's label, licence and address for the credit line."""
    wanted_forms = {w.lower() for w in wanted_forms}
    entries, irregular, credit = {}, {}, {}
    synset_of = {}                 # synset id -> [(lemma, pos)]
    synsets = {}
    for _, el in etree.iterparse(_open(path), events=("end",), huge_tree=True):
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "LexicalEntry":
            lemma_el = el.find("{*}Lemma") if el.find("{*}Lemma") is not None else el.find("Lemma")
            if lemma_el is None:
                el.clear()
                continue
            lemma = lemma_el.get("writtenForm", "").lower()
            pos = lemma_el.get("partOfSpeech", "")
            forms = [f.get("writtenForm", "").lower() for f in el.iter() if f.tag.rsplit("}", 1)[-1] == "Form"]
            for f in forms:
                irregular.setdefault(f, set()).add(lemma)
            if lemma in wanted_forms or set(forms) & wanted_forms or _could_be_base(lemma, pos, wanted_forms):
                for s in el.iter():
                    if s.tag.rsplit("}", 1)[-1] == "Sense" and s.get("synset"):
                        synset_of.setdefault(s.get("synset"), []).append((lemma, pos))
                        entries.setdefault(lemma, {"senses": [], "forms": set(), "order": []})["order"].append(s.get("synset"))
            el.clear()
        elif tag == "Synset":
            sid = el.get("id")
            if sid in synset_of:
                d = next((x for x in el if x.tag.rsplit("}", 1)[-1] == "Definition"), None)
                ex = next((x for x in el if x.tag.rsplit("}", 1)[-1] == "Example"), None)
                synsets[sid] = (el.get("partOfSpeech", ""), " ".join((d.text or "").split()) if d is not None else "",
                                " ".join((ex.text or "").split()) if ex is not None else "")
            el.clear()
        elif tag == "Lexicon":
            credit = {"label": el.get("label", ""), "license": el.get("license", ""), "url": el.get("url", ""),
                      "version": el.get("version", "")}
            el.clear()
    for lemma, e in entries.items():
        for sid in e["order"]:
            if sid in synsets and len(e["senses"]) < MAX_SENSES and synsets[sid][1]:
                e["senses"].append(synsets[sid])
    return {k: v for k, v in entries.items() if v["senses"]}, irregular, credit


def _could_be_base(lemma, pos, wanted):
    for end, base in RULES.get(pos[:1] if pos != "s" else "a", []):
        if lemma.endswith(base) and (lemma[: len(lemma) - len(base)] + end) in wanted:
            return True
    return False


def base_forms(word, entries, irregular):
    """Which glossary entries a word in the book belongs to (WordNet's morphy, simplified)."""
    w = word.lower().replace("’", "'")
    found = []
    if w in entries:
        found.append(w)
    for lemma in irregular.get(w, ()):
        if lemma in entries and lemma not in found:
            found.append(lemma)
    for rules in RULES.values():
        for end, base in rules:
            if w.endswith(end) and len(w) > len(end) + 1:
                cand = w[: len(w) - len(end)] + base
                if cand in entries and cand not in found:
                    found.append(cand)
    # Doubled consonants: stopped -> stop, bigger -> big.
    m = re.match(r"^(.*([bcdfgklmnprstvz]))\2(ed|ing|er|est)$", w)
    if m and m.group(1) in entries and m.group(1) not in found:
        found.append(m.group(1))
    return found


def add_glossary(book, source, book_words, lang="en", log=print):
    """Add a glossary for book_words (as written in the book) from a WN-LMF file. Returns the number of entries."""
    forms = {w.lower().replace("’", "'") for w in book_words}
    candidates = set(forms)
    for w in forms:
        for rules in RULES.values():
            for end, base in rules:
                if w.endswith(end):
                    candidates.add(w[: len(w) - len(end)] + base)
    entries, irregular, credit = read_wordnet(source, candidates)
    used = {}
    for w in sorted(forms):
        for lemma in base_forms(w, entries, irregular)[:1]:
            used.setdefault(lemma, set()).add(w)
    if not used:
        return 0
    gpath = posixpath.join(book.base, "tp-glossary.xhtml") if book.base else "tp-glossary.xhtml"
    kpath = posixpath.join(book.base, "tp-glossary-keys.xml") if book.base else "tp-glossary-keys.xml"
    ids = {}
    rows = []
    for lemma in sorted(used):
        gid = "g-" + re.sub(r"[^a-z0-9]+", "-", lemma).strip("-")
        while gid in ids.values():
            gid += "-x"
        ids[lemma] = gid
        senses = "".join(
            '<p><i>%s</i> %s%s</p>' % (POS_NAMES.get(pos, pos), html.escape(defn),
                                        (' <q>%s</q>' % html.escape(ex)) if ex else "")
            for pos, defn, ex in entries[lemma]["senses"])
        rows.append('<dt id="%s"><dfn>%s</dfn></dt>\n<dd>%s</dd>' % (gid, html.escape(lemma), senses))
    note = "Definitions: %s%s%s." % (html.escape(credit.get("label") or "a wordnet"),
                                     (" " + html.escape(credit["version"])) if credit.get("version") else "",
                                     (", " + html.escape(credit["license"])) if credit.get("license") else "")
    doc = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n'
           '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="%s" xml:lang="%s">\n'
           '<head><meta charset="UTF-8"/><title>Glossary</title></head>\n<body>\n<section epub:type="glossary" role="doc-glossary">\n'
           '<h1>Glossary</h1>\n<dl epub:type="glossary">\n%s\n</dl>\n<p>%s</p>\n</section>\n</body>\n</html>\n') % (lang, lang, "\n".join(rows), note)
    rel = posixpath.relpath(gpath, posixpath.dirname(kpath))
    keys = etree.Element("{http://www.idpf.org/2007/ops}search-key-map", nsmap={None: "http://www.idpf.org/2007/ops"})
    keys.set("{http://www.w3.org/XML/1998/namespace}lang", lang)
    for lemma in sorted(used):
        group = etree.SubElement(keys, "{http://www.idpf.org/2007/ops}search-key-group")
        group.set("href", "%s#%s" % (rel, ids[lemma]))
        match = etree.SubElement(group, "{http://www.idpf.org/2007/ops}match")
        match.set("value", lemma)
        for f in sorted(used[lemma] - {lemma}):
            etree.SubElement(match, "{http://www.idpf.org/2007/ops}value").set("value", f)
    book.add_item(gpath, doc, XHTML, properties="glossary", id="tp-glossary", spine="nonlinear")
    book.add_item(kpath, etree.tostring(keys, xml_declaration=True, encoding="utf-8", pretty_print=True),
                  "application/vnd.epub.search-key-map+xml", properties="search-key-map glossary", id="tp-glossary-keys")
    return len(used)
