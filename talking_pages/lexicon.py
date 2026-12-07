"""Pronunciations: W3C PLS lexicons in and out, and offline guesses for words the dictionary doesn't know.

The aligner works in ARPAbet (the CMU dictionary's phones). PLS files use IPA, so this module converts
both ways. Guesses, in order: a PLS lexicon you give, espeak-ng (if installed, run as its own program),
g2p_en (if installed with its data), then simple English spelling rules. All of them work offline.
"""
import re
import shutil
import subprocess

from lxml import etree

PLS_NS = "http://www.w3.org/2005/01/pronunciation-lexicon"

ARPABET_TO_IPA = {
    "AA": "ɑ", "AE": "æ", "AH": "ʌ", "AO": "ɔ", "AW": "aʊ", "AY": "aɪ", "B": "b", "CH": "tʃ", "D": "d", "DH": "ð",
    "EH": "ɛ", "ER": "ɝ", "EY": "eɪ", "F": "f", "G": "ɡ", "HH": "h", "IH": "ɪ", "IY": "i", "JH": "dʒ", "K": "k",
    "L": "l", "M": "m", "N": "n", "NG": "ŋ", "OW": "oʊ", "OY": "ɔɪ", "P": "p", "R": "ɹ", "S": "s", "SH": "ʃ",
    "T": "t", "TH": "θ", "UH": "ʊ", "UW": "u", "V": "v", "W": "w", "Y": "j", "Z": "z", "ZH": "ʒ",
}
# IPA (as espeak-ng and dictionaries write it) to ARPAbet; longest symbols are tried first.
IPA_TO_ARPABET = {v: k for k, v in ARPABET_TO_IPA.items()}
IPA_TO_ARPABET.update({
    "ə": "AH", "ɐ": "AH", "a": "AE", "ɑː": "AA", "ɒ": "AA", "ɔː": "AO", "ɜː": "ER", "ɜ": "ER", "ɚ": "ER", "ɝ": "ER",
    "iː": "IY", "uː": "UW", "i": "IY", "u": "UW", "e": "EH", "o": "OW", "əʊ": "OW", "oː": "OW", "eə": "EH R",
    "ɪə": "IH R", "ʊə": "UH R", "aɪə": "AY ER", "r": "R", "ɾ": "T", "ɹ": "R", "g": "G", "x": "HH", "ʔ": "",
    "ɫ": "L", "ʍ": "W", "ɬ": "L", "c": "K", "ɲ": "N Y", "ʎ": "L Y", "β": "B", "ɣ": "G", "ç": "HH", "ɵ": "OW",
    "y": "UW", "ø": "ER", "œ": "ER", "ɨ": "IH", "ʉ": "UW", "ɯ": "UW", "ɤ": "AH", "ɘ": "AH", "ɞ": "ER",
    "ä": "AA", "ɑ̃": "AA N", "ɛ̃": "EH N", "ɔ̃": "AO N", "œ̃": "ER N", "ŋɡ": "NG G", "kp": "K P", "ɡb": "G B",
    "ts": "T S", "dz": "D Z", "pf": "P F",
})
_IPA_KEYS = sorted(IPA_TO_ARPABET, key=len, reverse=True)
_IPA_IGNORE = set("ˈˌːˑ.‿ˑ͡ ̩̯̃ʰʲʷ-'") | {"̩", "̯", "͡", "̃"}


def ipa_to_arpabet(ipa):
    out, i = [], 0
    s = ipa.strip()
    while i < len(s):
        ch = s[i]
        for key in _IPA_KEYS:
            if s.startswith(key, i):
                if IPA_TO_ARPABET[key]:
                    out.extend(IPA_TO_ARPABET[key].split())
                i += len(key)
                break
        else:
            i += 1                     # stress marks, lengths and anything unknown are dropped
            if ch not in _IPA_IGNORE and not ch.isspace():
                pass
    return out


def arpabet_to_ipa(phones):
    return "".join(ARPABET_TO_IPA.get(p.rstrip("012"), "") for p in phones)


# ---------------------------------------------------------------------------- PLS
def read_pls(data):
    """{word: [ARPAbet phones]} from a PLS document (alphabet ipa or x-arpabet)."""
    root = etree.fromstring(data)
    alphabet = root.get("alphabet", "ipa")
    out = {}
    for lex in root.iter("{%s}lexeme" % PLS_NS):
        ph = lex.find("{%s}phoneme" % PLS_NS)
        if ph is None or not (ph.text or "").strip():
            continue
        a = ph.get("alphabet", alphabet)
        phones = ph.text.split() if a.lower() in ("x-arpabet", "x-cmu", "arpabet") else ipa_to_arpabet(ph.text)
        for g in lex.findall("{%s}grapheme" % PLS_NS):
            if g.text and phones:
                out[g.text.strip().lower()] = phones
    return out


def write_pls(entries, lang="en"):
    """A PLS 1.0 document (IPA) for {word: [ARPAbet phones]}."""
    root = etree.Element("{%s}lexicon" % PLS_NS, nsmap={None: PLS_NS})
    root.set("version", "1.0")
    root.set("alphabet", "ipa")
    root.set("{http://www.w3.org/XML/1998/namespace}lang", lang)
    for word in sorted(entries):
        lex = etree.SubElement(root, "{%s}lexeme" % PLS_NS)
        etree.SubElement(lex, "{%s}grapheme" % PLS_NS).text = word
        etree.SubElement(lex, "{%s}phoneme" % PLS_NS).text = arpabet_to_ipa(entries[word])
    return etree.tostring(root, xml_declaration=True, encoding="utf-8", pretty_print=True)


# ---------------------------------------------------------------------------- guessing
class Guesser:
    """Offline pronunciation guesses for words the aligner's dictionary doesn't know."""

    def __init__(self, lexicon=None, lang="en"):
        self.lexicon = dict(lexicon or {})
        self.lang = lang
        self.espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        self._g2p = False
        self.used = {}                 # word -> (phones, how)

    def _g2p_en(self, word):
        if self._g2p is False:
            try:
                from g2p_en import G2p
                self._g2p = G2p()
                self._g2p("test")
            except Exception:
                self._g2p = None
        if not self._g2p:
            return None
        return [p.rstrip("012") for p in self._g2p(word) if p.strip() and p[0].isalpha()] or None

    def _espeak(self, word):
        if not self.espeak:
            return None
        try:
            ipa = subprocess.run([self.espeak, "-q", "--ipa", "-v", "en-us" if self.lang.startswith("en") else self.lang, word],
                                 capture_output=True, text=True, timeout=20).stdout
        except Exception:
            return None
        return ipa_to_arpabet(ipa) or None

    def guess(self, word):
        word = word.lower()
        base = re.sub(r"'s$", "", word)
        if base != word and base in self.lexicon:            # possessive of a name you gave: Nyankupon's
            phones = self.lexicon[base] + ["S" if self.lexicon[base][-1] in ("P", "T", "K", "F", "TH") else "Z"]
            self.used[word] = (phones, "lexicon")
            return phones
        for how, fn in (("lexicon", lambda w: self.lexicon.get(w)), ("espeak-ng", self._espeak),
                        ("g2p_en", self._g2p_en), ("spelling rules", spelling_rules)):
            phones = fn(word.replace("'", "") if how != "lexicon" else word)
            if phones:
                self.used[word] = (phones, how)
                return phones
        return None


# Simple English spelling-to-sound rules: the last resort, good enough for a forced aligner to place a word.
_RULES = [
    ("tch", "CH"), ("sch", "S K"), ("ough", "AO"), ("augh", "AO"), ("eigh", "EY"), ("igh", "AY"), ("tion", "SH AH N"),
    ("sion", "ZH AH N"), ("ture", "CH ER"), ("ph", "F"), ("sh", "SH"), ("ch", "CH"), ("th", "TH"), ("wh", "W"),
    ("ck", "K"), ("ng", "NG"), ("qu", "K W"), ("kn", "N"), ("wr", "R"), ("gh", "G"), ("ee", "IY"), ("ea", "IY"),
    ("oo", "UW"), ("ou", "AW"), ("ow", "OW"), ("oa", "OW"), ("ai", "EY"), ("ay", "EY"), ("oi", "OY"), ("oy", "OY"),
    ("au", "AO"), ("aw", "AO"), ("ie", "IY"), ("ei", "EY"), ("ue", "UW"), ("ew", "UW"), ("er", "ER"), ("ir", "ER"),
    ("ur", "ER"), ("ar", "AA R"), ("or", "AO R"),
    ("a", "AE"), ("b", "B"), ("c", "K"), ("d", "D"), ("e", "EH"), ("f", "F"), ("g", "G"), ("h", "HH"), ("i", "IH"),
    ("j", "JH"), ("k", "K"), ("l", "L"), ("m", "M"), ("n", "N"), ("o", "AA"), ("p", "P"), ("q", "K"), ("r", "R"),
    ("s", "S"), ("t", "T"), ("u", "AH"), ("v", "V"), ("w", "W"), ("x", "K S"), ("y", "Y"), ("z", "Z"),
]


def spelling_rules(word):
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return None
    if len(w) > 3 and w.endswith("e") and w[-2] not in "aeiou":
        w = w[:-1]                                   # silent final e
    out, i = [], 0
    while i < len(w):
        for letters, phones in _RULES:
            if w.startswith(letters, i):
                if letters == "y" and i > 0:
                    phones = "IY"
                out.extend(phones.split())
                i += len(letters)
                break
        else:
            i += 1
    return out or None
