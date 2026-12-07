"""Finding the words of a book's XHTML documents and giving each one an id, in the book's own markup.

Every word of the body text gets `<span id="tp-wN">word</span>`, so a Media Overlay can point at it.
Text a narrator doesn't read is left alone: page numbers, note references and notes (EPUB 3 `epub:type`
and DPUB-ARIA `role` values), hidden text, ruby annotations, scripts and styles.
"""
import re

from lxml import etree

from .epub import NS

XHTML_NS = NS["xhtml"]
EPUB_TYPE = "{%s}type" % NS["epub"]
WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)

SKIP_TAGS = {"script", "style", "rt", "rp", "head", "title", "svg", "math", "template", "noscript"}
SKIP_TYPES = {"pagebreak", "noteref", "footnote", "endnote", "rearnote", "footnotes", "endnotes", "rearnotes", "annoref"}
SKIP_ROLES = {"doc-pagebreak", "doc-noteref", "doc-footnote", "doc-endnote", "doc-endnotes", "presentation"}
# Class names some publishers (Project Gutenberg among them) give page numbers and picture captions.
DEFAULT_SKIP_CLASSES = {"pagenum", "pageNum", "page-number", "pagenumber", "pgnum", "figAnnotation", "figureHead",
                        "caption", "figcaption"}
# Narrators rarely read picture captions: they're skipped unless read_captions is on.
CAPTION_TAGS = {"figcaption"}
CAPTION_TYPES = {"figure"}


def local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def skipped(el, skip_classes, read_captions=False):
    if local(el.tag).lower() in SKIP_TAGS:
        return True
    if not read_captions and (local(el.tag).lower() in CAPTION_TAGS or el.get("role") == "doc-caption"):
        return True
    if set(el.get(EPUB_TYPE, "").split()) & SKIP_TYPES:
        return True
    if set(el.get("role", "").split()) & SKIP_ROLES:
        return True
    if el.get("hidden") is not None or el.get("aria-hidden") == "true":
        return True
    return bool(set(el.get("class", "").split()) & skip_classes)


_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _number_words(n):
    """English words for a whole number (used when num2words isn't installed)."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " and " + _number_words(n % 100))
    for size, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= size:
            rest = n % size
            return _number_words(n // size) + " " + name + ("" if not rest else (" and " if rest < 100 else " ") + _number_words(rest))
    return str(n)


def spoken_tokens(word, lang="en"):
    """The dictionary words a narrator says for one written word."""
    w = word.lower().replace("’", "'")
    if w.isdigit():
        n = int(w)
        if 1100 <= n <= 1999 and len(w) == 4 and n % 100:       # years: 1917 -> nineteen seventeen
            words = _number_words(n // 100) + " " + (_number_words(n % 100) if n % 100 >= 10 else "oh " + _number_words(n % 100))
        else:
            try:
                from num2words import num2words
                words = num2words(n, lang=lang[:2])
            except Exception:
                words = _number_words(n)
        return re.findall(r"[a-z']+", words.replace("-", " "))
    m = re.match(r"^(\d+)(st|nd|rd|th)$", w)
    if m:
        try:
            from num2words import num2words
            return re.findall(r"[a-z']+", num2words(int(m.group(1)), to="ordinal", lang=lang[:2]).replace("-", " "))
        except Exception:
            return [w]
    return [w]


class WordWrapper:
    """Wraps the words of one XHTML document in spans; collects them in reading order."""

    def __init__(self, root, skip_classes=DEFAULT_SKIP_CLASSES, lang="en", read_captions=False):
        self.root = root
        self.read_captions = read_captions
        self.skip_classes = set(skip_classes)
        self.lang = lang
        self.words = []                       # [{"id", "text", "tokens", "block"}]
        self.used_ids = set(root.xpath("//@id"))
        self.n = 0
        self.span_tag = "{%s}span" % XHTML_NS if root.tag.startswith("{%s}" % XHTML_NS) else "span"
        self.block = 0
        self._fresh = set()

    def _new_id(self):
        while True:
            self.n += 1
            wid = "tp-w%d" % self.n
            if wid not in self.used_ids:
                self.used_ids.add(wid)
                return wid

    def _spans_for(self, text):
        """Split text into (leading text, [span elements with tails])."""
        pieces, pos, lead = [], 0, None
        for m in WORD_RE.finditer(text):
            before = text[pos:m.start()]
            if lead is None:
                lead = before
            elif pieces:
                pieces[-1].tail = (pieces[-1].tail or "") + before
            span = etree.Element(self.span_tag)
            span.set("id", self._new_id())
            self._fresh.add(span.get("id"))
            span.text = m.group()
            pieces.append(span)
            self.words.append({"id": span.get("id"), "text": m.group(),
                               "tokens": spoken_tokens(m.group(), self.lang), "block": self.block})
            pos = m.end()
        if lead is None:
            return text, []
        pieces[-1].tail = (pieces[-1].tail or "") + text[pos:]
        return lead, pieces

    BLOCKS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "dt", "dd", "blockquote", "td", "th", "figcaption",
              "caption", "pre", "div", "section", "article", "aside", "header", "footer", "tr", "table", "figure"}

    def _walk(self, el):
        if skipped(el, self.skip_classes, self.read_captions):
            return
        is_block = local(el.tag).lower() in self.BLOCKS
        if is_block:
            self.block += 1
        if el.text:
            lead, spans = self._spans_for(el.text)
            if spans:
                el.text = lead
                for k, s in enumerate(spans):
                    el.insert(k, s)
        # The children as they were before this element's own text became spans: the new spans aren't walked.
        children = [c for c in el if not (isinstance(c.tag, str) and c.tag == self.span_tag
                                          and c.get("id", "").startswith("tp-w") and c.get("id") in self._fresh)]
        for child in children:
            if isinstance(child.tag, str):              # not a comment or processing instruction
                self._walk(child)
            if child.tail:
                lead, spans = self._spans_for(child.tail)
                if spans:
                    child.tail = lead
                    at = el.index(child)
                    for k, s in enumerate(spans):
                        el.insert(at + 1 + k, s)
        if is_block:
            self.block += 1

    def wrap(self):
        body = self.root.find("{%s}body" % XHTML_NS)
        if body is None:
            body = self.root.find("body")
        if body is not None:
            self._walk(body)
        return self.words
