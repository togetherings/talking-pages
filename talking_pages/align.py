"""Word-level forced alignment of a whole book to its narration, with PocketSphinx (offline; its English
model comes inside the pip package).

For each recording (a file, or one chapter of an M4B):
1. A rough transcript, split at pauses, gives approximate word times.
2. Runs of three words that appear once or twice in the book are matched to the transcript; the longest
   chain of matches that goes forward in both is kept (anchors). It shows which part of the book the
   recording reads, so spoken introductions, unread prefaces and licence pages are skipped.
3. That part is cut into chunks of 20 seconds or more at safe places (inside runs of matched words) and
   each chunk is force-aligned to the exact book words. A chunk that fails is retried with a wider search,
   then split; as a last resort its words are left out of the read-along.
"""
import bisect
import difflib
import io
from collections import defaultdict

from pocketsphinx import Decoder, Segmenter

from . import audio

RATE = audio.RATE
FRAME = 0.01


def clean(word):
    return word.split("(")[0]


def is_filler(word):
    return word in ("<s>", "</s>", "<sil>") or word.startswith("[") or word.startswith("+")


class Aligner:
    def __init__(self, guesser, log=print):
        self.log = log
        self.guesser = guesser
        self.dec = Decoder(samprate=RATE, loglevel="FATAL")
        # Wider search, for passages where the narrator strays from the printed text.
        self.wide = Decoder(samprate=RATE, loglevel="FATAL", beam=1e-100, wbeam=1e-80, pbeam=1e-100)
        self.known = {}

    # ------------------------------------------------------------------ pronunciations
    def ensure_words(self, tokens):
        """Make every token alignable; returns the set of tokens that can't be (no pronunciation)."""
        bad = set()
        for t in set(tokens):
            if t in self.known:
                if not self.known[t]:
                    bad.add(t)
                continue
            if t in self.guesser.lexicon:              # the book's or your own pronunciation wins
                phones = self.guesser.lexicon[t]
            elif self.dec.lookup_word(t) is not None:
                self.known[t] = True
                continue
            else:
                phones = self.guesser.guess(t)
            if not phones:
                self.known[t] = False
                bad.add(t)
                continue
            for d in (self.dec, self.wide):
                d.add_word(t, " ".join(p.rstrip("012") for p in phones), True)
            self.known[t] = True
        return bad

    def phone_count(self, token):
        ph = self.dec.lookup_word(token)
        return len(ph.split()) if ph else max(1, len(token) // 2)

    # ------------------------------------------------------------------ 1. rough transcript
    def recognize(self, pcm):
        utts = []
        for seg in Segmenter(sample_rate=RATE).segment(io.BytesIO(pcm)):
            self.dec.start_utt()
            self.dec.process_raw(seg.pcm, full_utt=True)
            self.dec.end_utt()
            words = []
            if self.dec.hyp() is not None:
                for s in self.dec.seg():
                    if not is_filler(s.word):
                        words.append((clean(s.word), seg.start_time + s.start_frame * FRAME,
                                      seg.start_time + (s.end_frame + 1) * FRAME))
            utts.append({"start": seg.start_time, "end": seg.end_time, "words": words})
        return utts

    # ------------------------------------------------------------------ 2. anchors
    @staticmethod
    def trigram_index(tokens):
        index = defaultdict(list)
        for p in range(len(tokens) - 2):
            index[(tokens[p], tokens[p + 1], tokens[p + 2])].append(p)
        return index

    @staticmethod
    def chain(rec_words, index):
        """Longest chain of (rec position, book position) trigram matches increasing in both."""
        pairs = []
        for i in range(len(rec_words) - 2):
            ps = index.get((rec_words[i], rec_words[i + 1], rec_words[i + 2]))
            if ps and len(ps) <= 2:
                for p in ps:
                    pairs.append((i, p))
        # Longest increasing subsequence in p, over pairs ordered by i (then by -p, so one i gives one p).
        pairs.sort(key=lambda x: (x[0], -x[1]))
        tails, tails_idx, prev = [], [], [None] * len(pairs)
        for k, (i, p) in enumerate(pairs):
            j = bisect.bisect_left(tails, p)
            if j == len(tails):
                tails.append(p)
                tails_idx.append(k)
            else:
                tails[j] = p
                tails_idx[j] = k
            prev[k] = tails_idx[j - 1] if j else None
        out, k = [], tails_idx[-1] if tails_idx else None
        while k is not None:
            out.append(pairs[k])
            k = prev[k]
        out.reverse()
        # Chance matches far away in the book (a licence, another chapter) join the chain too: split it where
        # the book jumps much further than the recording moved, and keep the biggest piece.
        groups, cur = [], out[:1]
        for x, y in zip(out, out[1:]):
            if (y[1] - x[1]) > 3 * (y[0] - x[0]) + 40:
                groups.append(cur)
                cur = []
            cur.append(y)
        if cur:
            groups.append(cur)
        return max(groups, key=len) if groups else []

    @staticmethod
    def anchors_from(chain, rec):
        """Anchor dicts (book token -> rough time) from the chain, grouped into runs of matched words."""
        matched = {}
        for i, p in chain:
            for k in range(3):
                matched.setdefault(i + k, p + k)
        items = sorted(matched.items())
        anchors, run = [], []

        def flush():
            for pos, (i, p) in enumerate(run):
                word, start, end, u, first = rec[i]
                anchors.append({"tok": p, "start": start, "end": end, "utt": u, "utt_first": first,
                                "run": len(run), "run_pos": pos})
        for i, p in items:
            if run and (i != run[-1][0] + 1 or p != run[-1][1] + 1):
                flush()
                run = []
            run.append((i, p))
        flush()
        anchors.sort(key=lambda a: a["tok"])
        return anchors

    @staticmethod
    def anchors_diff(rec, region):
        """Anchors from matching the rough transcript against a part of the book, run by run."""
        sm = difflib.SequenceMatcher(None, [r[0] for r in rec], region, autojunk=False)
        out = []
        for blk in sm.get_matching_blocks():
            if blk.size < 2:
                continue
            for k in range(blk.size):
                word, start, end, u, first = rec[blk.a + k]
                out.append({"tok": blk.b + k, "start": start, "end": end, "utt": u, "utt_first": first,
                            "run": blk.size, "run_pos": k})
        return out

    # ------------------------------------------------------------------ 3. chunks and forced alignment
    def plan_chunks(self, utts, n_tokens, anchors, min_len=20.0):
        first, last = anchors[0], anchors[-1]
        rate = max(0.5, (last["tok"] - first["tok"]) / max(1.0, last["start"] - first["start"]))   # words per second
        lead = first["tok"] / rate
        start_utt = first["utt"]
        while start_utt > 0 and utts[start_utt]["start"] > first["start"] - lead - 0.5:
            if first["tok"] == 0 and first["utt_first"]:
                break
            start_utt -= 1
        remaining = (n_tokens - 1 - last["tok"]) / rate
        end_utt = last["utt"]
        while end_utt + 1 < len(utts) and utts[end_utt]["end"] < last["end"] + remaining - 0.3:
            end_utt += 1
        t_start = max(0.0, utts[start_utt]["start"] - 0.25)
        t_end = utts[end_utt]["end"] + 0.25
        cuts = []
        for k, a in enumerate(anchors):
            if a["run_pos"] == 2 and a["run"] >= 4 and k and t_start < a["start"] < t_end:
                cuts.append((a["tok"], (anchors[k - 1]["end"] + a["start"]) / 2))
        chunks, cur_tok, cur_t = [], 0, t_start
        for tok, t in cuts:
            if tok > cur_tok and t - cur_t >= min_len and t_end - t >= min_len / 2:
                chunks.append((cur_tok, tok, cur_t, t))
                cur_tok, cur_t = tok, t
        chunks.append((cur_tok, n_tokens, cur_t, t_end))
        return chunks, cuts, rate

    def force(self, pcm, tokens, t0, t1):
        clip = pcm[int(t0 * RATE) * 2:int(t1 * RATE) * 2]
        if not tokens or len(clip) < RATE // 5:
            return None
        for dec in (self.dec, self.wide):
            dec.set_align_text(" ".join(tokens))
            dec.start_utt()
            dec.process_raw(clip, full_utt=True)
            dec.end_utt()
            if dec.hyp() is not None:
                segs = [s for s in dec.seg() if not is_filler(s.word)]
                if len(segs) == len(tokens):
                    return [(t0 + s.start_frame * FRAME, t0 + (s.end_frame + 1) * FRAME) for s in segs]
        return None

    def align_region(self, pcm, utts, tokens, anchors):
        """Times (seconds from the segment's start) for tokens, or None for tokens that couldn't be placed."""
        times = [None] * len(tokens)
        chunks, cuts, rate = self.plan_chunks(utts, len(tokens), anchors)
        self.log("    %.1f words a second, %d chunk(s)" % (rate, len(chunks)))
        queue = list(chunks)
        while queue:
            a, b, t0, t1 = queue.pop(0)
            res = self.force(pcm, tokens[a:b], t0, t1)
            if res is None:
                inner = [c for c in cuts if a < c[0] < b and t0 + 3 < c[1] < t1 - 3]
                if inner:
                    mid = min(inner, key=lambda c: abs(c[1] - (t0 + t1) / 2))
                    queue[:0] = [(a, mid[0], t0, mid[1]), (mid[0], b, mid[1], t1)]
                    continue
                self.log("    words %d-%d (%.1f-%.1f s) couldn't be aligned and are left out" % (a, b - 1, t0, t1))
                continue
            for k, r in enumerate(res):
                times[a + k] = r
        # A word squeezed into almost no time wasn't really read (a heading number, an unread caption).
        for k, t in enumerate(times):
            if t is not None and (t[1] - t[0]) < 0.022 * self.phone_count(tokens[k]):
                times[k] = None
        return times

    # ------------------------------------------------------------------ the whole book
    def align_book(self, tokens, segments, region_bounds=None):
        """tokens: the book's spoken words in reading order. Returns [(segment, start, end) or None] per token.

        region_bounds: sorted token positions where chapters start; a recording's part of the book is widened
        to a chapter's start or end when it begins or ends close to one."""
        index = self.trigram_index(tokens)
        out = [None] * len(tokens)
        bounds = sorted(set(region_bounds or [])) + [len(tokens)]
        for seg in segments:
            self.log("  %s %.0f-%.0f s%s" % (seg.path.rsplit("/", 1)[-1], seg.start, seg.end, (" (%s)" % seg.title) if seg.title else ""))
            pcm = audio.pcm(seg.path, seg.start, seg.end)
            utts = self.recognize(pcm)
            rec = [(w[0], w[1], w[2], u, k == 0) for u, ut in enumerate(utts) for k, w in enumerate(ut["words"])]
            ch = self.chain([r[0] for r in rec], index)
            if len(ch) < 3:
                self.log("    couldn't find this recording's words in the book: skipped")
                continue
            # Widen to the chapter's start/end when the recording starts/ends close to it.
            ua, ub = ch[0][1], min(ch[-1][1] + 3, len(tokens))
            start_b = max([x for x in bounds if x <= ua] or [0])
            if ua - start_b <= 60:
                ua = start_b
            end_b = min([x for x in bounds if x >= ub] or [len(tokens)])
            if end_b - ub <= 60:
                ub = end_b
            # Only words with a pronunciation can be aligned; the others are left out of the read-along.
            bad = self.ensure_words(tokens[ua:ub])
            if bad:
                self.log("    no pronunciation for: %s" % ", ".join(sorted(bad)[:20]))
            keep = [k for k in range(ua, ub) if tokens[k] not in bad]
            where = {k: n for n, k in enumerate(keep)}
            region = [tokens[k] for k in keep]
            if len(region) <= 30000:
                anchors = self.anchors_diff(rec, region)        # finer: every run of 2+ matching words
            else:
                anchors = [dict(x, tok=where[x["tok"]]) for x in self.anchors_from(ch, rec) if x["tok"] in where]
            if len(anchors) < 2:
                continue
            self.log("    reads book words %d-%d (%d anchors)" % (ua, ub - 1, len(anchors)))
            times = self.align_region(pcm, utts, region, anchors)
            for n, t in enumerate(times):
                pos = keep[n]
                if t is not None and out[pos] is None:
                    out[pos] = (seg, seg.start + t[0], seg.start + t[1])
        return out
