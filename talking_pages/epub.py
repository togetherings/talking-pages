"""Reading and writing EPUB files (EPUB 2 and 3 in, EPUB 3.3 out).

An `Epub` holds every file of the book in memory (path inside the zip -> bytes), plus the parsed package
document. Changes go through `set_file`, `add_item` and friends, and `save` writes a valid EPUB zip
(mimetype first and stored) or an unzipped folder with the same files.
"""
import os
import posixpath
import re
import uuid
import zipfile
from datetime import datetime, timezone

from lxml import etree

NS = {
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xhtml": "http://www.w3.org/1999/xhtml",
    "epub": "http://www.idpf.org/2007/ops",
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
    "smil": "http://www.w3.org/ns/SMIL",
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
}
XHTML = "application/xhtml+xml"
OPF = "{%s}" % NS["opf"]


class EpubError(Exception):
    pass


def parse_xml(data):
    """Parse XML or XHTML bytes, keeping entities and comments as they are."""
    parser = etree.XMLParser(resolve_entities=False, remove_blank_text=False, recover=False, huge_tree=True)
    try:
        return etree.fromstring(data, parser)
    except etree.XMLSyntaxError:
        # Some EPUB 2 books carry HTML-only entities (&nbsp;) without a DTD: try again leniently.
        return etree.fromstring(data, etree.XMLParser(recover=True, huge_tree=True))


def serialize(root, doctype=None):
    return etree.tostring(root.getroottree(), xml_declaration=True, encoding="utf-8",
                          doctype=doctype if doctype is not None else root.getroottree().docinfo.doctype or None)


class Item:
    def __init__(self, id, href, media_type, properties="", media_overlay=None):
        self.id = id
        self.href = href                     # path inside the zip, from its root
        self.media_type = media_type
        self.properties = properties
        self.media_overlay = media_overlay

    def __repr__(self):
        return "Item(%s, %s)" % (self.id, self.href)


def _unwrap(el):
    """Put an element's text and children in its place."""
    parent, prev = el.getparent(), el.getprevious()
    at = parent.index(el)
    text = el.text or ""
    if prev is not None:
        prev.tail = (prev.tail or "") + text
    else:
        parent.text = (parent.text or "") + text
    children = list(el)
    for k, child in enumerate(children):
        parent.insert(at + k, child)
    last = children[-1] if children else (parent[at - 1] if at > 0 else None)
    tail = el.tail or ""
    parent.remove(el)
    if last is not None:
        last.tail = (last.tail or "") + tail
    else:
        parent.text = (parent.text or "") + tail


class Epub:
    def __init__(self, files):
        self.files = dict(files)
        if "META-INF/container.xml" not in self.files:
            raise EpubError("not an EPUB: META-INF/container.xml is missing")
        container = parse_xml(self.files["META-INF/container.xml"])
        rootfile = container.find(".//container:rootfile", NS)
        if rootfile is None:
            raise EpubError("META-INF/container.xml names no package document")
        self.opf_path = rootfile.get("full-path")
        self.opf = parse_xml(self.files[self.opf_path])
        self.base = posixpath.dirname(self.opf_path)
        self.version = self.opf.get("version", "2.0")

    # ------------------------------------------------------------------ opening
    @classmethod
    def open(cls, path):
        if os.path.isdir(path):
            files = {}
            for dirpath, _, names in os.walk(path):
                for n in names:
                    full = os.path.join(dirpath, n)
                    files[os.path.relpath(full, path).replace(os.sep, "/")] = open(full, "rb").read()
            return cls(files)
        with zipfile.ZipFile(path) as z:
            return cls({n: z.read(n) for n in z.namelist() if not n.endswith("/")})

    # ------------------------------------------------------------------ package document
    def href(self, relative):
        """A manifest href (relative to the package document) as a path inside the zip."""
        return posixpath.normpath(posixpath.join(self.base, relative)) if self.base else posixpath.normpath(relative)

    def relative(self, path, from_path=None):
        """A path inside the zip as an href relative to `from_path` (default: the package document)."""
        start = posixpath.dirname(from_path) if from_path else self.base
        return posixpath.relpath(path, start or ".")

    @property
    def manifest(self):
        out = {}
        for el in self.opf.find("opf:manifest", NS).findall("opf:item", NS):
            out[el.get("id")] = Item(el.get("id"), self.href(el.get("href")), el.get("media-type"),
                                     el.get("properties", ""), el.get("media-overlay"))
        return out

    @property
    def spine(self):
        """Spine items in reading order: (Item, linear)."""
        man = self.manifest
        return [(man[ref.get("idref")], ref.get("linear", "yes") != "no")
                for ref in self.opf.find("opf:spine", NS).findall("opf:itemref", NS) if ref.get("idref") in man]

    def metadata(self, name):
        el = self.opf.find("opf:metadata/dc:%s" % name, NS)
        return el.text.strip() if el is not None and el.text else ""

    def metadata_all(self, name):
        return [el.text.strip() for el in self.opf.findall("opf:metadata/dc:%s" % name, NS) if el.text]

    @property
    def title(self):
        return self.metadata("title")

    @property
    def language(self):
        return self.metadata("language") or "en"

    def read(self, path):
        return self.files[path]

    def set_file(self, path, data):
        self.files[path] = data if isinstance(data, bytes) else data.encode("utf-8")

    def _free_id(self, wanted):
        ids = set(self.manifest)
        n, out = 1, wanted
        while out in ids:
            n += 1
            out = "%s-%d" % (wanted, n)
        return out

    def add_item(self, path, data, media_type, properties="", id=None, spine=None):
        """Add a file to the zip and the manifest. spine: None, "linear" or "nonlinear"."""
        self.set_file(path, data)
        id = self._free_id(id or re.sub(r"[^A-Za-z0-9_-]", "-", posixpath.basename(path)))
        el = etree.SubElement(self.opf.find("opf:manifest", NS), OPF + "item")
        el.set("id", id)
        el.set("href", self.relative(path))
        el.set("media-type", media_type)
        if properties:
            el.set("properties", properties)
        if spine:
            ref = etree.SubElement(self.opf.find("opf:spine", NS), OPF + "itemref")
            ref.set("idref", id)
            if spine == "nonlinear":
                ref.set("linear", "no")
        return id

    def item_element(self, id):
        for el in self.opf.find("opf:manifest", NS).findall("opf:item", NS):
            if el.get("id") == id:
                return el
        raise KeyError(id)

    def set_meta(self, prop, value, refines=None):
        """Set (replace) an EPUB 3 <meta property=...> in the package metadata."""
        md = self.opf.find("opf:metadata", NS)
        for el in md.findall("opf:meta", NS):
            if el.get("property") == prop and el.get("refines") == refines:
                md.remove(el)
        el = etree.SubElement(md, OPF + "meta")
        el.set("property", prop)
        if refines:
            el.set("refines", refines)
        el.text = value
        return el

    def remove_readalong(self):
        """Take out what an earlier Talking Pages build added (its tp- items, overlays, metadata, stylesheet link
        and word spans), so the book can be built again from new recordings. Returns True if there was any."""
        man = self.manifest
        ours = {i.id: i for i in man.values() if i.id.startswith("tp-") and i.id != "tp-nav"}
        if not ours:
            return False
        manifest_el = self.opf.find("opf:manifest", NS)
        for el in list(manifest_el.findall("opf:item", NS)):
            if el.get("id") in ours:
                manifest_el.remove(el)
            elif el.get("media-overlay") in ours:
                del el.attrib["media-overlay"]
        spine_el = self.opf.find("opf:spine", NS)
        for ref in list(spine_el.findall("opf:itemref", NS)):
            if ref.get("idref") in ours:
                spine_el.remove(ref)
        md = self.opf.find("opf:metadata", NS)
        for el in list(md.findall("opf:meta", NS)):
            prop = el.get("property", "")
            if prop in ("media:duration", "media:active-class", "media:playback-active-class", "media:narrator") or \
                    (el.get("refines") or "").lstrip("#") in ours:
                md.remove(el)
        for item in ours.values():
            self.files.pop(item.href, None)
        css = {posixpath.basename(i.href) for i in ours.values() if i.media_type == "text/css"}
        for item in self.manifest.values():
            if item.media_type != XHTML or item.href not in self.files:
                continue
            root = parse_xml(self.files[item.href])
            changed = False
            for link in list(root.iter("{%s}link" % NS["xhtml"])):
                if posixpath.basename(link.get("href", "")) in css:
                    link.getparent().remove(link)
                    changed = True
            for span in list(root.iter("{%s}span" % NS["xhtml"])):
                if re.match(r"^tp-w\d+$", span.get("id", "")) and len(span.attrib) == 1:
                    _unwrap(span)
                    changed = True
            if changed:
                self.files[item.href] = serialize(root)
        return True

    # ------------------------------------------------------------------ table of contents
    def toc(self):
        """[(title, path, fragment)] from the EPUB 3 nav document, or the EPUB 2 NCX."""
        man = self.manifest
        nav = next((i for i in man.values() if "nav" in i.properties.split()), None)
        out = []
        if nav is not None:
            doc = parse_xml(self.files[nav.href])
            for navel in doc.iter("{%s}nav" % NS["xhtml"]):
                if navel.get("{%s}type" % NS["epub"], "").split().count("toc"):
                    for a in navel.iter("{%s}a" % NS["xhtml"]):
                        href = a.get("href", "")
                        path, _, frag = href.partition("#")
                        out.append((" ".join("".join(a.itertext()).split()),
                                    posixpath.normpath(posixpath.join(posixpath.dirname(nav.href), path)), frag))
                    return out
        spine_el = self.opf.find("opf:spine", NS)
        ncx_id = spine_el.get("toc")
        ncx = man.get(ncx_id) if ncx_id else next((i for i in man.values() if i.media_type == "application/x-dtbncx+xml"), None)
        if ncx is not None:
            doc = parse_xml(self.files[ncx.href])
            for point in doc.iter("{%s}navPoint" % NS["ncx"]):
                label = point.find("ncx:navLabel/ncx:text", NS)
                content = point.find("ncx:content", NS)
                if content is None:
                    continue
                path, _, frag = content.get("src", "").partition("#")
                out.append((" ".join((label.text or "").split()) if label is not None else "",
                            posixpath.normpath(posixpath.join(posixpath.dirname(ncx.href), path)), frag))
        return out

    # ------------------------------------------------------------------ EPUB 2 -> 3
    def upgrade_to_3(self):
        """Make the package an EPUB 3 one: version 3.0, a nav document (made from the NCX), dcterms:modified."""
        if self.version.startswith("3"):
            return False
        self.opf.set("version", "3.0")
        self.version = "3.0"
        entries = self.toc()
        nav_path = posixpath.join(self.base, "tp-nav.xhtml") if self.base else "tp-nav.xhtml"
        items = "\n".join('<li><a href="%s%s">%s</a></li>' % (
            self.relative(p, nav_path), "#" + f if f else "", _esc(t or posixpath.basename(p))) for t, p, f in entries)
        nav = ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
               '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">\n'
               '<head><title>%s</title></head>\n<body><nav epub:type="toc" id="toc"><ol>\n%s\n</ol></nav></body></html>\n'
               % (_esc(self.title or "Contents"), items or "<li><a href=\"#toc\">%s</a></li>" % _esc(self.title)))
        self.add_item(nav_path, nav, XHTML, properties="nav", id="tp-nav")
        md = self.opf.find("opf:metadata", NS)
        # EPUB 3 needs the unique identifier and dcterms:modified.
        uid = self.opf.get("unique-identifier")
        if not uid or md.find("dc:identifier[@id='%s']" % uid, NS) is None:
            ident = md.find("dc:identifier", NS)
            if ident is None:
                ident = etree.SubElement(md, "{%s}identifier" % NS["dc"])
                ident.text = "urn:uuid:%s" % uuid.uuid4()
            ident.set("id", ident.get("id") or "tp-uid")
            self.opf.set("unique-identifier", ident.get("id"))
        # EPUB 2's opf:role / opf:file-as attributes aren't allowed in EPUB 3: drop them.
        for el in md.iter():
            for attr in list(el.attrib):
                if attr.startswith(OPF):
                    del el.attrib[attr]
        for el in md.findall("opf:meta", NS):
            if el.get("name") and el.get("content") is not None and el.get("name") != "cover":
                md.remove(el)
        return True

    def touch(self):
        self.set_meta("dcterms:modified", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))

    # ------------------------------------------------------------------ saving
    def save(self, path=None, folder=None):
        """Write the book as an .epub file and/or an unzipped folder (the same files)."""
        self.set_file(self.opf_path, serialize(self.opf, doctype=""))
        names = ["mimetype"] + sorted(n for n in self.files if n != "mimetype")
        self.files["mimetype"] = b"application/epub+zip"
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with zipfile.ZipFile(path, "w") as z:
                z.writestr(zipfile.ZipInfo("mimetype"), self.files["mimetype"], compress_type=zipfile.ZIP_STORED)
                for n in names[1:]:
                    stored = n.lower().endswith((".ogg", ".opus", ".mp3", ".m4a", ".mp4", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".woff", ".woff2"))
                    z.writestr(n, self.files[n], compress_type=zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
        if folder:
            for n in names:
                full = os.path.join(folder, *n.split("/"))
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as f:
                    f.write(self.files[n])


def _esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
