"""Any e-book in, an EPUB out.

- EPUB 2 and 3 (a .epub file or an unzipped EPUB folder): used as they are.
- Plain text and HTML: made into an EPUB 3 here.
- DOCX, ODT, FB2, Markdown, reStructuredText and other open formats: through pandoc, if installed.
- MOBI, AZW, AZW3, KEPUB, LIT, PDB, PRC, RTF, PDF, CHM and the other formats Calibre reads: through
  Calibre's `ebook-convert`, if installed (it also covers DOCX, ODT and FB2 when pandoc isn't there).
Both converters are separate programs, run offline. Books with DRM can't be read by either.
"""
import html
import os
import re
import shutil
import subprocess
import uuid

from .epub import Epub

PANDOC = {".docx", ".odt", ".fb2", ".md", ".markdown", ".rst", ".org", ".textile", ".tex", ".latex", ".opml", ".ipynb"}
CALIBRE = {".mobi", ".azw", ".azw3", ".azw4", ".kepub", ".lit", ".pdb", ".prc", ".rtf", ".pdf", ".chm", ".lrf", ".rb",
           ".snb", ".tcr", ".pml", ".txtz", ".htmlz", ".fbz", ".djvu", ".docx", ".odt", ".fb2", ".md"}
OWN = {".txt", ".text", ".html", ".htm", ".xhtml"}


class ConvertError(Exception):
    pass


def formats():
    """What this computer can read, for messages and the web page."""
    out = {".epub", ".epub3"} | OWN
    if shutil.which("pandoc"):
        out |= PANDOC
    if shutil.which("ebook-convert"):
        out |= CALIBRE
    return sorted(out)


def to_epub(path, tmp, log=print):
    ext = os.path.splitext(path)[1].lower()
    if os.path.isdir(path) or ext in (".epub", ".epub3", ".kepub") and _is_epub(path):
        return Epub.open(path)
    if ext in (".txt", ".text"):
        return Epub(_text_epub(open(path, encoding="utf-8", errors="replace").read(), path))
    if ext in (".html", ".htm", ".xhtml") and not shutil.which("ebook-convert"):
        return Epub(_html_epub(open(path, encoding="utf-8", errors="replace").read(), path))
    out = os.path.join(tmp, "converted.epub")
    if ext in PANDOC and shutil.which("pandoc"):
        log("  converting with pandoc")
        _run(["pandoc", path, "-o", out, "--to", "epub3", "--split-level=2"], "pandoc")
        return Epub.open(out)
    if ext in CALIBRE | {".html", ".htm", ".xhtml"} and shutil.which("ebook-convert"):
        log("  converting with Calibre's ebook-convert")
        _run(["ebook-convert", path, out, "--epub-version", "3"], "ebook-convert")
        return Epub.open(out)
    need = "Calibre (sudo apt install calibre)" if ext in CALIBRE - PANDOC else "pandoc or Calibre (sudo apt install pandoc)"
    raise ConvertError("can't read %s files here: install %s, or convert the book to EPUB first" % (ext or "these", need))


def _is_epub(path):
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            return "META-INF/container.xml" in z.namelist()
    except zipfile.BadZipFile:
        return False


def _run(cmd, name):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired:
        raise ConvertError("%s took too long" % name)
    if out.returncode != 0:
        err = (out.stderr or out.stdout).strip().splitlines()
        raise ConvertError("%s couldn't convert the book: %s" % (name, " ".join(err[-3:])[:400]))


# ------------------------------------------------------------------------------ a minimal EPUB 3
HEADING = re.compile(r"^(chapter|part|book|section|story|tale)\b.{0,80}$|^[IVXLC]+\.?(\s.{0,80})?$|^#{1,6}\s+.+$", re.I)


def _package(title, lang, docs):
    """{path: bytes} of an EPUB 3 from [(title, xhtml body)]."""
    uid = "urn:uuid:%s" % uuid.uuid4()
    files = {"mimetype": b"application/epub+zip",
             "META-INF/container.xml": b'<?xml version="1.0" encoding="UTF-8"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="EPUB/package.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'}
    manifest, spine, nav = [], [], []
    for k, (t, body) in enumerate(docs, 1):
        name = "text-%03d.xhtml" % k
        files["EPUB/" + name] = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="%s" xml:lang="%s">\n<head><meta charset="UTF-8"/><title>%s</title></head>\n<body>\n%s\n</body>\n</html>\n'
                                 % (lang, lang, html.escape(t or title), body)).encode("utf-8")
        manifest.append('<item id="t%d" href="%s" media-type="application/xhtml+xml"/>' % (k, name))
        spine.append('<itemref idref="t%d"/>' % k)
        nav.append('<li><a href="%s">%s</a></li>' % (name, html.escape(t or title)))
    files["EPUB/nav.xhtml"] = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="%s" xml:lang="%s"><head><meta charset="UTF-8"/><title>Contents</title></head><body><nav epub:type="toc" id="toc"><ol>%s</ol></nav></body></html>\n'
                               % (lang, lang, "".join(nav))).encode("utf-8")
    files["EPUB/package.opf"] = ('<?xml version="1.0" encoding="UTF-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid" xml:lang="%s"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">%s</dc:identifier><dc:title>%s</dc:title><dc:language>%s</dc:language><meta property="dcterms:modified">2000-01-01T00:00:00Z</meta></metadata><manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>%s</manifest><spine>%s</spine></package>\n'
                                 % (lang, uid, html.escape(title), lang, "".join(manifest), "".join(spine))).encode("utf-8")
    return files


def _text_epub(text, path, lang="en"):
    title = os.path.splitext(os.path.basename(path))[0].replace("_", " ").replace("-", " ")
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if p.strip()]
    docs, cur_title, cur = [], "", []
    for p in paras:
        one_line = " ".join(p.split())
        if HEADING.match(one_line) and len(one_line) < 90:
            if cur:
                docs.append((cur_title, "\n".join(cur)))
            cur_title, cur = one_line.lstrip("# "), ["<h2>%s</h2>" % html.escape(one_line.lstrip("# "))]
        else:
            cur.append("<p>%s</p>" % html.escape(one_line))
    if cur:
        docs.append((cur_title, "\n".join(cur)))
    return _package(title, lang, docs or [(title, "<p></p>")])


def _html_epub(source, path, lang="en"):
    import lxml.html
    doc = lxml.html.fromstring(source)
    for bad in doc.xpath("//script|//style|//iframe|//object|//embed|//form"):
        bad.getparent().remove(bad)
    title = (doc.findtext(".//title") or os.path.splitext(os.path.basename(path))[0]).strip()
    body = doc.find(".//body")
    parts = []
    for child in (body if body is not None else doc):
        parts.append(lxml.html.tostring(child, method="xml", encoding="unicode"))
    return _package(title, doc.get("lang") or lang, [(title, "\n".join(parts))])
