"""Make a read-along book: an e-book plus its narration -> EPUB 3 with word-level Media Overlays."""
import os
import posixpath
import tempfile

from lxml import etree

from . import audio, convert, glossary as glossary_mod
from .align import Aligner
from .epub import NS, XHTML, Epub, parse_xml, serialize
from .lexicon import Guesser, read_pls, write_pls
from .words import DEFAULT_SKIP_CLASSES, WordWrapper

ACTIVE_CLASS = "-epub-media-overlay-active"
CSS = """/* Talking Pages: how reading apps that support EPUB Media Overlays show the word being read. */
.%s { background-color: #ffe27a; color: #16192b; border-radius: 0.15em; }
""" % ACTIVE_CLASS


def clock(t):
    h, rem = divmod(max(0.0, t), 3600)
    m, s = divmod(rem, 60)
    return "%d:%02d:%06.3f" % (h, m, s)


class Report:
    def __init__(self):
        self.lines = []
        self.chapters = []
        self.words = self.aligned = 0
        self.guessed = {}

    def __call__(self, line):
        self.lines.append(line)
        print(line, flush=True)


def _doc_order(root):
    """{element: position} in document order, and the elements carrying ids."""
    order, ids = {}, {}
    for k, el in enumerate(root.iter()):
        order[el] = k
        if isinstance(el.tag, str) and el.get("id"):
            ids[el.get("id")] = el
    return order, ids


def build(book_path, audio_paths, out_epub=None, out_folder=None, audio_format="opus", bitrate=None,
          lexicon_paths=(), glossary_source=None, narrator=None, skip_classes=DEFAULT_SKIP_CLASSES,
          use_chapters=True, read_captions=False, log=None):
    log = log or Report()
    with tempfile.TemporaryDirectory(prefix="talking-pages-") as tmp:
        book = convert.to_epub(book_path, tmp, log)
        if book.remove_readalong():
            log("  took out the read-along of an earlier build: it is made again from these recordings")
        upgraded = book.upgrade_to_3()
        if upgraded:
            log("  made it an EPUB 3 book (it was EPUB %s)" % "2")
        lang = book.language

        # ---- 1. every word of the readable documents, wrapped in a span with an id
        man = book.manifest
        docs, words = [], []                    # docs: (Item, root, [word dicts])
        for item, linear in book.spine:
            if item.media_type != XHTML or "nav" in item.properties.split():
                continue
            root = parse_xml(book.read(item.href))
            ws = WordWrapper(root, skip_classes, lang, read_captions).wrap()
            for w in ws:
                w["doc"] = item.href
            docs.append((item, root, ws))
            words.extend(ws)
        if not words:
            raise convert.ConvertError("this book has no text to read along with")
        log("%s: %d words in %d documents" % (book.title or os.path.basename(book_path), len(words), len(docs)))

        # ---- 2. chapters: where each table-of-contents entry starts, as a word position
        starts = {}                               # word index -> title
        first_word_of_doc, offset = {}, 0
        for item, root, ws in docs:
            first_word_of_doc[item.href] = offset
            order, ids = _doc_order(root)
            span_order = [order[ids[w["id"]]] for w in ws]
            for title, path, frag in book.toc():
                if path != item.href or not ws:
                    continue
                if frag and frag in ids:
                    pos = order[ids[frag]]
                    k = next((i for i, o in enumerate(span_order) if o >= pos), None)
                    if k is not None:
                        starts.setdefault(offset + k, (title, frag))
                elif not frag:
                    starts.setdefault(offset, (title, ""))
            if ws:
                starts.setdefault(offset, ("", ""))
            offset += len(ws)
        chapter_starts = sorted(starts)

        # ---- 3. pronunciations: the book's own PLS lexicons, yours, then offline guesses
        lexicon = {}
        for item in man.values():
            if item.media_type == "application/pls+xml":
                lexicon.update(read_pls(book.read(item.href)))
        for p in lexicon_paths:
            lexicon.update(read_pls(open(p, "rb").read()))
        guesser = Guesser(lexicon, lang)

        # ---- 4. align every recording
        tokens, owner = [], []
        for i, w in enumerate(words):
            for t in w["tokens"]:
                tokens.append(t)
                owner.append(i)
        token_start = {}
        for k, i in enumerate(owner):
            token_start.setdefault(i, k)
        segs = audio.segments(audio_paths, use_chapters)
        log("Aligning %d recording(s)" % len(segs))
        aligner = Aligner(guesser, log)
        tok_times = aligner.align_book(tokens, segs, [token_start[s] for s in chapter_starts if s in token_start])

        word_time = [None] * len(words)
        for i in range(len(words)):
            ts = [tok_times[k] for k in range(token_start[i], token_start[i] + len(words[i]["tokens"]))] if i in token_start else []
            if ts and all(ts) and len({t[0] for t in ts}) == 1:
                word_time[i] = (ts[0][0], ts[0][1], ts[-1][2])

        # ---- 5. narrated chapters: their own audio file, clip times inside it
        audio_dir = posixpath.join(book.base, "audio") if book.base else "audio"
        fmt = audio.FORMATS[audio_format]
        clips = {}                                # word index -> (audio path in zip, begin, end)
        smil_chapters = []                        # (chapter index, audio path, [word indexes])
        narrated = 0
        for c, start in enumerate(chapter_starts):
            end = chapter_starts[c + 1] if c + 1 < len(chapter_starts) else len(words)
            idx = [i for i in range(start, end) if word_time[i]]
            if len(idx) < 5 or len(idx) < 0.4 * (end - start):
                continue
            segs_used = {}
            for i in idx:
                segs_used[id(word_time[i][0])] = segs_used.get(id(word_time[i][0]), 0) + 1
            main_seg = max(segs_used, key=segs_used.get)
            idx = [i for i in idx if id(word_time[i][0]) == main_seg]
            seg = word_time[idx[0]][0]
            prev_end = max([word_time[i][2] for i in range(0, start) if word_time[i] and word_time[i][0] is seg] or [seg.start])
            next_start = min([word_time[i][1] for i in range(end, len(words)) if word_time[i] and word_time[i][0] is seg] or [seg.end])
            cut_a = max(seg.start, prev_end, word_time[idx[0]][1] - 0.4)
            cut_b = min(seg.end, next_start, word_time[idx[-1]][2] + 0.7)
            narrated += 1
            apath = posixpath.join(audio_dir, "tp-%03d.%s" % (narrated, fmt["ext"]))
            local = os.path.join(tmp, "tp-%03d.%s" % (narrated, fmt["ext"]))
            audio.encode(seg.path, cut_a, cut_b, local, audio_format, bitrate)
            book.add_item(apath, open(local, "rb").read(), fmt["media_type"], id="tp-audio-%03d" % narrated)
            for k, i in enumerate(idx):
                begin = word_time[i][1] - cut_a
                stop = (word_time[idx[k + 1]][1] - cut_a) if k + 1 < len(idx) else (word_time[i][2] - cut_a + 0.15)
                clips[i] = (apath, max(0.0, begin), max(begin + 0.01, min(stop, cut_b - cut_a)))
            title = starts[start][0] or "(untitled part)"
            log("  narrated: %s (%d of %d words)" % (title, len(idx), end - start))
            log.chapters.append({"title": title, "words": end - start, "aligned": len(idx), "seconds": round(cut_b - cut_a, 1)})
            smil_chapters.append((c, apath, idx))
        log.words, log.aligned = len(words), len(clips)
        if not clips:
            raise convert.ConvertError("none of the recording could be matched to the book's text")

        # ---- 6. Media Overlay documents (SMIL), CSS, metadata
        css_path = posixpath.join(book.base, "tp-readalong.css") if book.base else "tp-readalong.css"
        book.add_item(css_path, CSS, "text/css", id="tp-readalong-css")
        total = 0.0
        for item, root, ws in docs:
            first = first_word_of_doc[item.href]
            mine = [(c, apath, [i for i in idx if first <= i < first + len(ws)]) for c, apath, idx in smil_chapters]
            mine = [m for m in mine if m[2]]
            if not mine:
                continue
            smil_path = item.href.rsplit(".", 1)[0] + ".smil"
            S = "{%s}" % NS["smil"]
            E = "{%s}" % NS["epub"]
            smil = etree.Element(S + "smil", nsmap={None: NS["smil"], "epub": NS["epub"]})
            smil.set("version", "3.0")
            body = etree.SubElement(smil, S + "body")
            text_href = posixpath.relpath(item.href, posixpath.dirname(smil_path))
            duration = 0.0
            order, ids = _doc_order(root)
            for c, apath, idx in mine:
                seq = etree.SubElement(body, S + "seq")
                seq.set("id", "tp-seq-%d" % (c + 1))
                anchor = starts[chapter_starts[c]][1]
                seq.set(E + "textref", text_href + ("#" + anchor if anchor and anchor in ids else ""))
                seq.set(E + "type", "chapter")
                audio_href = posixpath.relpath(apath, posixpath.dirname(smil_path))
                for i in idx:
                    a, b, e = clips[i]
                    par = etree.SubElement(seq, S + "par")
                    par.set("id", "p-" + words[i]["id"])
                    etree.SubElement(par, S + "text").set("src", "%s#%s" % (text_href, words[i]["id"]))
                    au = etree.SubElement(par, S + "audio")
                    au.set("src", audio_href)
                    au.set("clipBegin", "%.3fs" % b)
                    au.set("clipEnd", "%.3fs" % e)
                    duration += e - b
            smil_id = book.add_item(smil_path, etree.tostring(smil, xml_declaration=True, encoding="utf-8", pretty_print=True),
                                    "application/smil+xml", id="tp-mo-" + item.id)
            book.item_element(item.id).set("media-overlay", smil_id)
            book.set_meta("media:duration", clock(duration), refines="#" + smil_id)
            total += duration
            # Link the highlight style into the document.
            head = root.find("{%s}head" % NS["xhtml"])
            if head is not None:
                link = etree.SubElement(head, "{%s}link" % NS["xhtml"])
                link.set("rel", "stylesheet")
                link.set("type", "text/css")
                link.set("href", posixpath.relpath(css_path, posixpath.dirname(item.href)))
        for item, root, ws in docs:
            book.set_file(item.href, serialize(root))
        book.set_meta("media:duration", clock(total))
        book.set_meta("media:active-class", ACTIVE_CLASS)
        if narrator:
            book.set_meta("media:narrator", narrator)

        # ---- 7. pronunciations used (PLS) and the glossary (EPUB Dictionaries and Glossaries)
        guessed = {w: p for w, (p, how) in guesser.used.items() if how != "lexicon"}
        log.guessed = {w: how for w, (p, how) in guesser.used.items()}
        if guessed or lexicon:
            pls_path = posixpath.join(book.base, "tp-pronunciations.pls") if book.base else "tp-pronunciations.pls"
            entries = dict(lexicon)
            entries.update(guessed)
            book.add_item(pls_path, write_pls(entries, lang), "application/pls+xml", id="tp-pls")
            log("  pronunciations guessed: %s" % ", ".join("%s (%s)" % (w, h) for w, h in sorted(log.guessed.items())))
        if glossary_source:
            n = glossary_mod.add_glossary(book, glossary_source, {w["text"] for i, w in enumerate(words) if i in clips}, lang, log)
            log("  glossary: %d words" % n)

        book.touch()
        book.save(out_epub, out_folder)
        log("Done: %d of %d words read along, %d narrated part(s), %s of audio" % (len(clips), len(words), narrated, clock(total)))
        return log
