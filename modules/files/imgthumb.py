"""A picture's thumbnail by ffmpeg, where there is no sips (Linux, Windows): the "Files" library and the feed ask a
480 px copy of a screenshot, and without one every tile was the whole picture (a page of 60 tiles: 10-20 MB).

The hub does not ship ffmpeg: it is the one voice uses (modules/voice/transcribe.ffmpeg) when the machine has one;
without it the original goes, as before. ffmpeg runs as for a video's poster (files/server._frame): the demuxer is
named by the file's content (never guessed from the name), the decoders are only those of CODECS, it reads only that
one file, one frame, within TIMEOUT. The header is read here first: a picture over the pixel limit, a JPEG shown turned
by its EXIF mark (ffmpeg would not turn it) or one not wider than asked is not run at all.
"""
import os
import shutil
import struct
import subprocess
import threading

from core import catalog, jpegframe

CODECS = "png,mjpeg,webp"   # the decoders a picture's thumbnail may run
TIMEOUT = 30


def has_ffmpeg(ff):
    """Whether ff names a program that is there (voice's setting may name one that is not)."""
    return bool(ff) and bool(shutil.which(ff))


def _png(head):
    if not head.startswith(b"\x89PNG\r\n\x1a\n") or head[12:16] != b"IHDR" or len(head) < 26:
        return None
    w, h = struct.unpack(">II", head[16:24])
    return "png_pipe", w, h, head[25] in (4, 6) or b"tRNS" in head   # a grey or colour picture with alpha, or a key colour


def _webp(head):
    if head[:4] != b"RIFF" or head[8:12] != b"WEBP" or len(head) < 30:   # every kind's sizes are within 30 bytes
        return None
    chunk = head[12:16]
    if chunk == b"VP8X":   # extended: flags, then width-1 and height-1 in 24 bits
        w, h = int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1
        return "webp_pipe", w, h, bool(head[20] & 0x10)
    if chunk == b"VP8L" and head[20] == 0x2F:   # lossless: 14 bits each, then the alpha bit
        bits = int.from_bytes(head[21:25], "little")
        return "webp_pipe", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1, bool(bits >> 28 & 1)
    if chunk == b"VP8 " and head[23:26] == b"\x9d\x01\x2a":   # lossy: no alpha
        w, h = struct.unpack("<HH", head[26:30])
        return "webp_pipe", w & 0x3FFF, h & 0x3FFF, False
    return None


def header(real):
    """(demuxer, width, height, alpha) of a png, jpeg or webp by its content, or None: another format, a header not
    read, or a JPEG shown turned (its EXIF mark)."""
    try:
        with open(real, "rb") as f:
            head = f.read(64 * 1024)
    except OSError:
        return None
    try:
        got = _png(head) or _webp(head)
    except (struct.error, IndexError):   # a header cut short (a file still being written)
        return None
    if got:
        return got
    frame = jpegframe.oriented(head)
    if frame and frame[0] and frame[1] and frame[2] not in range(2, 9):   # an EXIF turn or mirror: the browser applies it, ffmpeg not
        return "jpeg_pipe", frame[0], frame[1], False
    return None


def _same(real, st):
    now = os.stat(real)
    return (now.st_mtime_ns, now.st_size, now.st_ino) == (st.st_mtime_ns, st.st_size, st.st_ino)


def _run(ff, demuxer, real, w, alpha, tmp, limit):
    """One ffmpeg run: the CompletedProcess, "late" (out of time) or None (no program at that path). The decoder itself
    refuses a picture over limit pixels: a webp's or jpeg's header may say less than its bitstream holds."""
    codec = ["-c:v", "png"] if alpha else ["-c:v", "mjpeg", "-q:v", "4"]
    try:
        return subprocess.run([ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file",
                               "-codec_whitelist", CODECS, "-max_pixels", str(limit), "-f", demuxer, "-i", "file:" + real, "-frames:v", "1",
                               "-vf", f"scale={w}:-2", "-f", "image2", "-update", "1", *codec, "-y", tmp],
                              capture_output=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return "late"
    except OSError:
        return None


def _wider(real, st, w, none, limit):
    """(demuxer, alpha) when the picture is to be scaled to w; else None, with its width or `x` remembered in none."""
    got = header(real)
    if not got or got[1] * got[2] > limit:
        catalog.write_private(none, "x")
        return None
    demuxer, width, _, alpha = got
    catalog.write_private(none, width)
    return (demuxer, alpha) if width > w and _same(real, st) else None


class Scaler:
    """ffmpeg as files/server._scale's scaler where there is no sips."""

    def __init__(self, ff):
        self.ff = ff

    @classmethod
    def pick(cls, ff):
        """A picture's scaler: sips (macOS) by its path, else ffmpeg's Scaler, else None (the original goes)."""
        return shutil.which("sips") or (cls(ff) if has_ffmpeg(ff) else None)

    def scale(self, real, st, w, stem, none, none_w, limit, keep):
        """The run for a picture, in its slot: (copy, st) or None; the marks as sips's: the picture's width or `x`
        (header unreadable, too many pixels) in none, a failed or useless width in none_w (`late` — out of time or
        ffmpeg failed: tried again later; `x` — the copy is not smaller, or no picture after all). keep(out) is called
        with a new copy (the cache's week)."""
        got = _wider(real, st, w, none, limit)
        if not got:
            return None
        demuxer, alpha = got
        tmp = f"{stem}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            done = _run(self.ff, demuxer, real, w, alpha, tmp, limit)
            if done is None or done == "late" or not _same(real, st):   # no program; out of time; rewritten meanwhile
                if done == "late":
                    catalog.write_private(none_w, "late")
                return None
            if done.returncode == 0 and os.path.isfile(tmp) and 0 < os.path.getsize(tmp) < st.st_size:
                out = stem + (".png" if alpha else ".jpg")
                os.replace(tmp, out)
                keep(out)
                return out, st
            said = done.stderr or b""   # a useless copy, no picture after all, or one over the decoder's pixel limit
            broken = done.returncode == 0 or any(w in said for w in (b"Invalid data", b"max pixel", b"Picture size"))
            catalog.write_private(none_w, "x" if broken else "late")
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return None
