# Talking Pages

Read a book while it is read to you. Each word lights up as it's spoken; tap a word to hear it again and see what it
means. Made for secondary school students (JSS and SSS) in West Africa who read English as a second language, and
for anyone learning to read.

Talking Pages has two parts:

- **The reader**: a web page that opens a read-along book and plays it. It works offline in Kolibri (as an HTML5
  app), Moodle and other learning systems, RACHEL, Kiwix, and on any web server. It is made with
  [EduGame Kit](https://github.com/togetherings/edugame-kit), so it keeps each learner's place, speed, and saved
  words.
- **The builder** (`talking-pages`): a program that makes a read-along book from an e-book and its narration (a
  LibriVox recording, an m4b audiobook, or a teacher's own recording). Every step works offline, on a school's
  server.

## Only existing standards

A read-along book is an ordinary **EPUB 3** book. Talking Pages adds nothing of its own to it:

| What | Standard |
|---|---|
| The book | [EPUB 3.3](https://www.w3.org/TR/epub-33/) |
| Which word is read when | [EPUB Media Overlays](https://www.w3.org/TR/epub-33/#sec-media-overlays) (SMIL), one clip per word |
| What words mean | [EPUB Dictionaries and Glossaries 1.0](https://www.w3.org/submissions/epub-dictionaries/): a glossary and its search key map |
| How names are said | [W3C Pronunciation Lexicon (PLS) 1.0](https://www.w3.org/TR/pronunciation-lexicon/), in IPA |
| Where meanings come from | [WN-LMF](https://globalwordnet.github.io/schemas/), the Global WordNet format (for example [Open English WordNet](https://en-word.net/)) |

So the books also work in other reading systems that read Media Overlays aloud (Thorium Reader, Readium, Apple
Books), and Talking Pages' reader opens read-along books made by other tools.

## The reader

`index.html`, `epub.js`, `reader.js`, and `reader.css`, with the fonts in `fonts/`. It reads the book straight from an
unzipped EPUB folder:

- `META-INF/container.xml`, the package document, and its table of contents (the navigation document, or an EPUB 2
  NCX);
- each document's Media Overlay: a chapter is a part of the book between two table of contents entries, and only
  chapters with narration are shown;
- the glossary, through its search key map, when a learner taps a word.

Which book it opens: the package's `config.book` in `edugame.json` (a folder in the zip, like
`books/west-african-folk-tales/`), or `?book=<folder>` on the page's address (only folders on the same server).

The player works like an audiobook player: ⏮ and ⏭ go to the start of the chapter or the next one, the round
arrows go back or forward 15 seconds, and − and + change the speed from 0.5× to 2×. **Repeat sentence** goes back
to the start of the sentence being read. Tapping a word reads it, and shows its meaning from the book's glossary,
with **Hear sentence**, **Read from here**, and **Save** (for **My words**).

It saves `{b, c, t, r, w}`: the book's identifier, the chapter, the place in it in seconds, the speed, and the
saved words.

For a server that serves its own books (like Calibre-Web), `python tools/reader_only.py OUT` writes the reader
without any book.

### A zip for each book

Each book is a package in `edugame.json`, so it gets its own zip for Kolibri Studio:

```json
"package_files": ["books/*"],
"packages": [{ "id": "west-african-folk-tales", "title": "package.west_african_folk_tales",
               "files": ["books/west-african-folk-tales/*"], "config": { "book": "books/west-african-folk-tales/" } }]
```

```bash
pip install git+https://github.com/togetherings/edugame-kit.git
edugame check .
edugame build .                   # dist/talking-pages-west-african-folk-tales-0.2.0.zip
edugame preview .                 # try it in a browser
python -m tests.e2e_browser       # the browser test (needs Playwright)
```

The book in `books/west-african-folk-tales/` is the first tale of *West African Folk-Tales* (Barker and Sinclair,
1917, from [Project Gutenberg](https://www.gutenberg.org/ebooks/66923)), with the
[LibriVox](https://librivox.org/) recording of it, made with the builder:

```bash
talking-pages build tests/fixtures/west-african-folk-tales-gutenberg.epub tests/fixtures/west-african-folk-tales-01-librivox.mp3 \
  -o west-african-folk-tales.epub --folder books/west-african-folk-tales \
  --lexicon tests/fixtures/names.pls --glossary tests/fixtures/sample-wordnet.xml --narrator "LibriVox volunteer"
```

## The builder

```bash
talking-pages build BOOK AUDIO... -o OUT.epub [--folder DIR]
talking-pages check OUT.epub      # the parts of EPUB 3, Media Overlays and glossaries the reader relies on
talking-pages formats             # the e-book formats this computer can read
```

- **Books:** EPUB 2 and 3 (made EPUB 3 when needed), plain text, and HTML. With [pandoc](https://pandoc.org/)
  installed: Markdown, DOCX, ODT, FB2, and others. With Calibre's `ebook-convert`: MOBI, AZW3, PDF, and other formats
  without DRM.
- **Audio:** MP3, M4A, M4B, Ogg, Opus, FLAC, WAV, and anything else ffmpeg reads. An m4b's chapters are used to
  find each chapter's text (`--no-chapters` to treat it as one recording). The recording may be only part of the
  book: the builder finds which part it reads, and leaves out spoken introductions like LibriVox's.
- **Out:** an EPUB 3 book with a Media Overlay for every narrated document, the audio cut per chapter as Ogg Opus
  (or MP3 with `--audio-format mp3`, for old Apple devices), `tp-pronunciations.pls` with the pronunciations it used,
  and, with `--glossary`, a glossary of the book's harder words. `--folder` also writes it unzipped, for the reader.

A read-along book can go in again as the book: the builder takes out what an earlier build added first, so the
new recordings replace the old ones.

Options: `--lexicon names.pls` (how to say the book's names: W3C PLS, in IPA or ARPABET), `--glossary wordnet.xml`
(a WN-LMF file, which may be gzipped), `--narrator`, `--bitrate`, `--skip-class` (a class of text the narrator
doesn't read, like page numbers; page numbers and figure captions are skipped already), and `--read-captions`.

### How it works

1. The words of each document are wrapped in `<span id="tp-wN">`, as Media Overlays need.
2. [PocketSphinx](https://github.com/cmusphinx/pocketsphinx) (BSD) recognises the recording, and the words it hears
   find the part of the book being read.
3. PocketSphinx then aligns the book's words to the recording, a part at a time. Words it doesn't know get their
   pronunciation from your PLS lexicon, then espeak-ng, then g2p_en, then simple spelling rules.
4. Words the narrator skipped are left out of the overlay, so they are never lit up at the wrong time.

### Install it offline

On a machine with internet, download what the builder needs, then carry the folder to the school's server:

```bash
pip download -d wheels ".[numbers]"            # lxml, pocketsphinx (with its English model), num2words
# on the server:
sudo apt install ffmpeg espeak-ng              # espeak-ng is optional: it guesses how new words are said
pip install --no-index --find-links wheels .
```

g2p_en (`.[guesses]`) is a second way to guess pronunciations, used when espeak-ng isn't installed. It needs NLTK's
`averaged_perceptron_tagger_eng` and `cmudict` data downloaded once, into a folder like `/usr/share/nltk_data`.

### Tests

```bash
pip install ".[numbers,test]"
python -m pytest tests            # the last test builds the fixture book (needs ffmpeg, about a minute)
python tools/clip_test.py OUT.epub   # how well the word timings fit the audio
```

## Coming next

- A hook in [Calibre-Web](https://github.com/iiab/calibre-web) (as installed by Internet-in-a-Box): upload a
  recording for a book, and Calibre-Web makes the read-along book in the background and adds a **Read along**
  button that opens this reader.
- A glossary from Open English WordNet for any book.

## Licences

- Talking Pages (the reader and the builder): [MIT](LICENSE).
- Fonts: Literata and Atkinson Hyperlegible, [SIL Open Font License](fonts/).
- The book and its recording: public domain (Project Gutenberg, LibriVox). `tests/fixtures/sample-wordnet.xml` and
  `names.pls`: MIT, written for these tests.
- The builder runs other programs, which keep their own licences: ffmpeg (LGPL or GPL), espeak-ng (GPL v3), pandoc
  (GPL), Calibre (GPL v3). It uses PocketSphinx (BSD), lxml (BSD), and, if installed, num2words (LGPL) and g2p_en
  (Apache 2.0).
