"""talking-pages: make a read-along EPUB from an e-book and its narration.

    talking-pages build BOOK AUDIO [AUDIO ...] -o OUT.epub [--folder DIR] [--glossary WORDNET.xml.gz]
    talking-pages formats
"""
import argparse
import sys

from . import __version__, audio, convert
from .build import build


def main(argv=None):
    ap = argparse.ArgumentParser(prog="talking-pages", description="Make read-along books (EPUB 3 with Media Overlays).")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="an e-book and its narration -> a read-along EPUB 3")
    b.add_argument("book", help="the e-book: EPUB, text or HTML (other formats need pandoc or Calibre: see 'formats')")
    b.add_argument("audio", nargs="+", help="its narration, in reading order: MP3, M4B/M4A, Ogg/Opus, FLAC, WAV ...")
    b.add_argument("-o", "--output", help="the read-along .epub to write")
    b.add_argument("--folder", help="also (or instead) write the book unzipped into this folder")
    b.add_argument("--audio-format", choices=sorted(audio.FORMATS), default="opus",
                   help="audio inside the book: opus (Ogg, smaller; default) or mp3 (works in more reading apps)")
    b.add_argument("--bitrate", help="audio bitrate, like 24k (default: 24k for opus, 64k for mp3)")
    b.add_argument("--lexicon", action="append", default=[], help="a W3C PLS pronunciation lexicon for names (repeatable)")
    b.add_argument("--glossary", help="a wordnet in WN-LMF XML (.xml or .xml.gz), like Open English WordNet")
    b.add_argument("--narrator", help="the narrator's name, for the book's metadata")
    b.add_argument("--no-chapters", action="store_true", help="ignore chapter marks in the audio files")
    b.add_argument("--skip-class", action="append", default=[],
                   help="an HTML class whose text the narrator doesn't read, besides page numbers (repeatable)")

    b.add_argument("--read-captions", action="store_true", help="the narrator reads picture captions too")
    sub.add_parser("formats", help="list the e-book formats this computer can read")
    c = sub.add_parser("check", help="check a read-along EPUB's structure")
    c.add_argument("epub")

    a = ap.parse_args(argv)
    if a.cmd == "check":
        from .check import check
        r = check(a.epub)
        print("%d document(s) with Media Overlays, %d clips, %d audio file(s)" % (r["overlays"], r["pars"], r["audio"]))
        for n in r["notes"]:
            print("note: " + n)
        for p in r["problems"]:
            print("problem: " + p)
        print("No problems found." if not r["problems"] else "%d problem(s)." % len(r["problems"]))
        return 1 if r["problems"] else 0
    if a.cmd == "formats":
        print(" ".join(convert.formats()))
        return 0
    if not a.output and not a.folder:
        ap.error("give -o OUT.epub, --folder DIR, or both")
    from .words import DEFAULT_SKIP_CLASSES
    try:
        build(a.book, a.audio, a.output, a.folder, a.audio_format, a.bitrate, a.lexicon, a.glossary, a.narrator,
              set(DEFAULT_SKIP_CLASSES) | set(a.skip_class), not a.no_chapters, a.read_captions)
    except (convert.ConvertError, audio.AudioError) as e:
        print("talking-pages: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
