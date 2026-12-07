# Changelog

## 0.2.0

- The builder can make a read-along book again from a read-along book: it takes out what the earlier build added
  (its audio, overlays, glossary, pronunciations, and word spans) first. Calibre-Web needs this, because it keeps the
  read-along book in place of the original.
- The reader plays a chapter's audio from its address when the page's security policy doesn't allow audio from
  memory.
- `tools/reader_only.py` writes the reader without any book, for servers like Calibre-Web that serve their own books.

## 0.1.0

- The first version of Talking Pages.
- The reader opens EPUB 3 books with Media Overlays: each word lights up as it's read, and tapping a word reads it
  and shows its meaning from the book's glossary (EPUB Dictionaries and Glossaries).
- Audiobook controls: previous and next chapter, back and forward 15 seconds, speed from 0.5× to 2×, and Repeat
  sentence. My words keeps the words a learner saves. Every word on the screen is in English and French.
- The builder (`talking-pages build`) makes a read-along book from an e-book and its narration, offline: EPUB,
  text, HTML, and (with pandoc or Calibre) other e-book formats; MP3, M4B, and other audio.
- West African Folk-Tales: the first tale, with its LibriVox recording.
