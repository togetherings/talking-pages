"""The reader on its own, without any book, for a server that serves its books itself (Calibre-Web):

    python tools/reader_only.py OUT_FOLDER

Needs EduGame Kit. Writes index.html, epub.js, reader.js, reader.css, the save helper (edugame.js and
edugame-config.js), icon.svg, and fonts/. Open a book with index.html?book=<the book's folder on the same server>.
"""
import os
import shutil
import sys
import tempfile

from edugame import build, project

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEEP = ("index.html", "epub.js", "reader.js", "reader.css", "edugame.js", "edugame-config.js", "icon.svg", "fonts/")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = sys.argv[1]
    with tempfile.TemporaryDirectory() as tmp:
        build.build_folder(project.load(ROOT), tmp)          # no package, so no book
        if os.path.isdir(out):
            shutil.rmtree(out)
        for dirpath, _, names in os.walk(tmp):
            for name in names:
                rel = os.path.relpath(os.path.join(dirpath, name), tmp).replace(os.sep, "/")
                if any(rel == k or (k.endswith("/") and rel.startswith(k)) for k in KEEP):
                    os.makedirs(os.path.dirname(os.path.join(out, rel)), exist_ok=True)
                    shutil.copy2(os.path.join(tmp, rel), os.path.join(out, rel))
    print("The reader is in %s" % out)


if __name__ == "__main__":
    main()
