"""Audio in and out, through ffmpeg (which must be installed; it works offline).

In: anything ffmpeg reads, such as MP3, M4B/M4A (AAC, with chapter marks), Ogg/Opus, FLAC and WAV.
A file with chapter marks (most M4B audiobooks) is split at its chapters; other files are one piece each.
Out: Opus in an Ogg file (`audio/ogg; codecs=opus`, an EPUB 3.3 core media type) or MP3 (`audio/mpeg`).
"""
import json
import shutil
import subprocess

RATE = 16000
FORMATS = {
    "opus": {"ext": "ogg", "media_type": "audio/ogg; codecs=opus", "args": ["-c:a", "libopus", "-application", "voip"], "bitrate": "24k"},
    "mp3": {"ext": "mp3", "media_type": "audio/mpeg", "args": ["-c:a", "libmp3lame"], "bitrate": "64k"},
}


class AudioError(Exception):
    pass


def _need(tool):
    path = shutil.which(tool)
    if not path:
        raise AudioError("%s isn't installed. Install ffmpeg (it includes ffprobe), for example: sudo apt install ffmpeg" % tool)
    return path


def probe(path):
    """{"duration": seconds, "chapters": [{"start", "end", "title"}]} for an audio file."""
    out = subprocess.run([_need("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_chapters", path],
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise AudioError("ffprobe couldn't read %s: %s" % (path, out.stderr.strip()[:300]))
    info = json.loads(out.stdout or "{}")
    chapters = [{"start": float(c["start_time"]), "end": float(c["end_time"]),
                 "title": (c.get("tags") or {}).get("title", "")} for c in info.get("chapters", [])]
    return {"duration": float((info.get("format") or {}).get("duration", 0) or 0), "chapters": chapters}


class Segment:
    """A stretch of one audio file that's aligned on its own (a whole file, or one chapter of an M4B)."""

    def __init__(self, path, start, end, title=""):
        self.path, self.start, self.end, self.title = path, start, end, title

    def __repr__(self):
        return "Segment(%s, %.1f-%.1f %s)" % (self.path, self.start, self.end, self.title)


def segments(paths, use_chapters=True):
    out = []
    for p in paths:
        info = probe(p)
        if use_chapters and len(info["chapters"]) > 1:
            out.extend(Segment(p, c["start"], c["end"], c["title"]) for c in info["chapters"])
        else:
            out.append(Segment(p, 0.0, info["duration"]))
    return out


def pcm(path, start=0.0, end=None):
    """16 kHz mono 16-bit samples of part of a file, for the recogniser and aligner."""
    cmd = [_need("ffmpeg"), "-v", "error", "-ss", "%.3f" % start]
    if end is not None:
        cmd += ["-t", "%.3f" % (end - start)]
    cmd += ["-i", path, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"]
    out = subprocess.run(cmd, capture_output=True)
    if out.returncode != 0:
        raise AudioError("ffmpeg couldn't read %s: %s" % (path, out.stderr.decode(errors="replace")[:300]))
    return out.stdout


def encode(path, start, end, dest, fmt="opus", bitrate=None):
    """Cut [start, end] out of a file and encode it as mono Opus (Ogg) or MP3."""
    f = FORMATS[fmt]
    cmd = [_need("ffmpeg"), "-v", "error", "-y", "-ss", "%.3f" % start, "-t", "%.3f" % (end - start), "-i", path,
           "-map", "0:a:0", "-ac", "1"] + f["args"] + ["-b:a", bitrate or f["bitrate"], "-map_metadata", "-1", dest]
    out = subprocess.run(cmd, capture_output=True)
    if out.returncode != 0:
        raise AudioError("ffmpeg couldn't encode %s: %s" % (dest, out.stderr.decode(errors="replace")[:300]))
