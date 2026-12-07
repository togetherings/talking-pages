"""Structural checks of a read-along EPUB: the parts of EPUB 3.3, Media Overlays and EPUB Dictionaries and
Glossaries that Talking Pages relies on. It doesn't replace the W3C's epubcheck (run that too when you can).
"""
import posixpath
import re
import subprocess
import tempfile
import zipfile

from .epub import NS, Epub, parse_xml

OPS = "http://www.idpf.org/2007/ops"


def seconds(value):
    """A SMIL clock value (12.5s, 500ms, 1:02.5, 0:01:02.5, 12.5) in seconds."""
    v = value.strip()
    m = re.match(r"^([\d.]+)(h|min|s|ms)$", v)
    if m:
        return float(m.group(1)) * {"h": 3600, "min": 60, "s": 1, "ms": 0.001}[m.group(2)]
    parts = [float(p) for p in v.split(":")]
    total = 0.0
    for p in parts:
        total = total * 60 + p
    return total


def check(path):
    problems, notes = [], []
    with zipfile.ZipFile(path) as z:
        first = z.infolist()[0]
        if first.filename != "mimetype" or first.compress_type != zipfile.ZIP_STORED or z.read("mimetype") != b"application/epub+zip":
            problems.append("mimetype must be the first file, stored without compression, saying application/epub+zip")
    book = Epub.open(path)
    if not book.version.startswith("3"):
        problems.append("the package is EPUB %s, not EPUB 3" % book.version)
    for name, data in book.files.items():
        if name.endswith((".xhtml", ".opf", ".smil", ".xml", ".ncx", ".pls")):
            try:
                parse_xml(data) if not name.endswith(".xhtml") else _strict(data)
            except Exception as e:
                problems.append("%s isn't well-formed XML: %s" % (name, e))
    man = book.manifest
    hrefs = {i.href for i in man.values()}
    for i in man.values():
        if i.href not in book.files:
            problems.append("the manifest lists %s, which isn't in the book" % i.href)
    for name in book.files:
        if name not in hrefs and name != "mimetype" and not name.startswith("META-INF/") and name != book.opf_path:
            problems.append("%s is in the book but not in the manifest" % name)
    if not any("nav" in i.properties.split() for i in man.values()):
        problems.append("no navigation document (properties=\"nav\")")
    md = {el.get("property"): el.text for el in book.opf.findall("opf:metadata/opf:meta", NS) if el.get("property") and not el.get("refines")}
    if "dcterms:modified" not in md:
        problems.append("no dcterms:modified")
    uid = book.opf.get("unique-identifier")
    if not uid or book.opf.find("opf:metadata/dc:identifier[@id='%s']" % uid, NS) is None:
        problems.append("unique-identifier doesn't name a dc:identifier")

    # Media Overlays
    overlays = [i for i in man.values() if i.media_overlay]
    durations = {el.get("refines"): el.text for el in book.opf.findall("opf:metadata/opf:meta[@property='media:duration']", NS)}
    if overlays:
        if None not in durations:
            problems.append("no total media:duration")
        if "media:active-class" not in md:
            notes.append("no media:active-class (reading apps use their own highlight)")
    audio_len = {}
    pars = 0
    for item in overlays:
        mo = man.get(item.media_overlay)
        if mo is None or mo.media_type != "application/smil+xml":
            problems.append("%s: media-overlay %s isn't a SMIL item" % (item.href, item.media_overlay))
            continue
        if "#" + mo.id not in durations:
            problems.append("%s: no media:duration refining #%s" % (mo.href, mo.id))
        smil = parse_xml(book.files[mo.href])
        targets = {}
        last = {}
        for par in smil.iter("{%s}par" % NS["smil"]):
            pars += 1
            text = par.find("{%s}text" % NS["smil"])
            au = par.find("{%s}audio" % NS["smil"])
            if text is None:
                problems.append("%s: a par without text" % mo.href)
                continue
            doc, _, frag = text.get("src", "").partition("#")
            doc = posixpath.normpath(posixpath.join(posixpath.dirname(mo.href), doc))
            if doc != item.href:
                problems.append("%s points into %s, not its own document %s" % (mo.href, doc, item.href))
            if doc not in targets:
                targets[doc] = set(_strict(book.files[doc]).xpath("//@id")) if doc in book.files else set()
            if frag not in targets[doc]:
                problems.append("%s: #%s isn't in %s" % (mo.href, frag, doc))
            if au is not None:
                apath = posixpath.normpath(posixpath.join(posixpath.dirname(mo.href), au.get("src", "")))
                if apath not in book.files:
                    problems.append("%s: audio %s missing" % (mo.href, apath))
                    continue
                b, e = seconds(au.get("clipBegin", "0")), seconds(au.get("clipEnd", "0"))
                if e <= b:
                    problems.append("%s: clip %s ends before it starts" % (mo.href, par.get("id")))
                if b < last.get(apath, 0) - 0.001:
                    problems.append("%s: clip %s goes back in time" % (mo.href, par.get("id")))
                last[apath] = e
                if apath not in audio_len:
                    audio_len[apath] = _duration(book.files[apath], apath)
                if audio_len[apath] and e > audio_len[apath] + 0.05:
                    problems.append("%s: clip %s ends after its audio (%.2f > %.2f)" % (mo.href, par.get("id"), e, audio_len[apath]))
    # Glossary (EPUB Dictionaries and Glossaries 1.0)
    for i in man.values():
        if "search-key-map" in i.properties.split():
            if i.media_type != "application/vnd.epub.search-key-map+xml":
                problems.append("%s: wrong media type for a search key map" % i.href)
            keys = parse_xml(book.files[i.href])
            if keys.get("{http://www.w3.org/XML/1998/namespace}lang") is None:
                problems.append("%s: search-key-map needs xml:lang" % i.href)
            for g in keys.iter("{%s}search-key-group" % OPS):
                doc, _, frag = g.get("href", "").partition("#")
                doc = posixpath.normpath(posixpath.join(posixpath.dirname(i.href), doc))
                gitem = next((x for x in man.values() if x.href == doc), None)
                if gitem is None or "glossary" not in gitem.properties.split():
                    problems.append("%s: %s isn't a glossary document" % (i.href, doc))
                    break
                if frag not in set(_strict(book.files[doc]).xpath("//@id")):
                    problems.append("%s: #%s isn't in %s" % (i.href, frag, doc))
    return {"problems": problems, "notes": notes, "overlays": len(overlays), "pars": pars, "audio": len(audio_len)}


_cache = {}


def _strict(data):
    key = id(data)
    if key not in _cache:
        _cache[key] = parse_xml(data)
    return _cache[key]


def _duration(data, name):
    with tempfile.NamedTemporaryFile(suffix="." + name.rsplit(".", 1)[-1]) as f:
        f.write(data)
        f.flush()
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f.name],
                             capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return None
