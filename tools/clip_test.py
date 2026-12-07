"""How well a read-along EPUB's word timings fit its audio.

Cuts each word's clip out of the book's own audio and asks the recogniser to pick the right word from five
(the word and four others from the book). Then does the same with every clip moved 0.15 s later and earlier:
right timings should score clearly better than moved ones.

    python tools/clip_test.py BOOK.epub
"""
import posixpath
import random
import sys
import tempfile

from talking_pages import audio
from talking_pages.align import Aligner
from talking_pages.check import seconds
from talking_pages.epub import NS, Epub, parse_xml
from talking_pages.lexicon import Guesser, read_pls

S = "{%s}" % NS["smil"]


def main(path):
    book = Epub.open(path)
    man = book.manifest
    lexicon = {}
    for i in man.values():
        if i.media_type == "application/pls+xml":
            lexicon.update(read_pls(book.files[i.href]))
    al = Aligner(Guesser(lexicon), log=lambda *a: None)
    items = []                                   # (word, audio path, begin, end of the word's own sound)
    for item in man.values():
        if not item.media_overlay:
            continue
        mo = man[item.media_overlay]
        doc = parse_xml(book.files[item.href])
        text = {el.get("id"): "".join(el.itertext()) for el in doc.iter() if isinstance(el.tag, str) and el.get("id")}
        for par in parse_xml(book.files[mo.href]).iter(S + "par"):
            frag = par.find(S + "text").get("src").split("#")[1]
            au = par.find(S + "audio")
            items.append((text.get(frag, "").lower().replace("’", "'"),
                          posixpath.normpath(posixpath.join(posixpath.dirname(mo.href), au.get("src"))),
                          seconds(au.get("clipBegin")), seconds(au.get("clipEnd"))))
    pcms = {}
    with tempfile.TemporaryDirectory() as tmp:
        for _, a, _, _ in items:
            if a not in pcms:
                f = posixpath.join(tmp, posixpath.basename(a))
                open(f, "wb").write(book.files[a])
                pcms[a] = audio.pcm(f)
    vocab = sorted({w for w, *_ in items if len(w) > 2})
    al.ensure_words(vocab)
    for shift in (0.0, 0.15, -0.15):
        random.seed(1)
        ok = wrong = none = 0
        for k, (w, a, b, e) in enumerate(items):
            if len(w) < 3:
                continue
            # A word's own sound ends a little before the next word's clip starts; trim long pauses.
            e = min(e, b + 1.2)
            others = random.sample([v for v in vocab if v != w and v[:2] != w[:2]], 4)
            al.dec.set_jsgf_string("g", "#JSGF V1.0; grammar g; public <w> = " + " | ".join([w] + others) + " ;")
            al.dec.set_search("g")
            pcm = pcms[a]
            lo, hi = max(0, b - 0.03 + shift), e + 0.03 + shift
            al.dec.start_utt()
            al.dec.process_raw(pcm[int(lo * audio.RATE) * 2:int(hi * audio.RATE) * 2], full_utt=True)
            al.dec.end_utt()
            h = al.dec.hyp()
            got = h.hypstr if h else ""
            ok += got == w
            none += got == ""
            wrong += got not in ("", w)
        print("timings moved %+.2f s: right %d, wrong %d, no answer %d -> %.0f%% right among answers"
              % (shift, ok, wrong, none, 100.0 * ok / max(1, ok + wrong)))


if __name__ == "__main__":
    main(sys.argv[1])
