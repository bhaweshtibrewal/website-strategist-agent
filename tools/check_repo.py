#!/usr/bin/env python3
"""Lint this repo for leaks and house-style breaks. Exits 1 on any hit.

Usage:
    python3 tools/check_repo.py [--root .] [--notes NOTES ...] [--generic]

When --root is the top of a git work tree, it checks every path git lists (tracked, plus
untracked files that are not ignored). Any other root (a plain folder, or a folder inside a
repo, such as ignored build output) is walked whole; only the walk skips folders like node_modules (in git mode
every listed file is read, wherever it sits). Content, never the extension, decides what is
text: a file with no NUL byte that is valid UTF-8 is text, UTF-16 (with or without a byte
order mark) is decoded and a binary plist gives its strings. A file with no known binary
signature that is valid UTF-8 once its NUL bytes are taken out is text too; text gets every
check. Zip-based office and iWork files (.docx, .pptx, .xlsx, .key and the rest) have their
XML and plist members read for names, paths, emails and phones (reported as file!member:line),
on the XML as written and with its tags taken out. Any other file that starts with a zip
signature (.zip, .epub, .jar, whatever its extension) is opened the same way, and any other archive
(gzip, so .tar.gz, 7z, rar, xz, bzip2 or zstd) is unreadable with its strings still scanned.
Every zip, nested ones too, also gets the strings scan over its raw bytes (so the archive comment,
member comments, extra fields and member names are read) and each member name gets the path and
email checks. A file with a text type that holds a zip is unreadable and is still opened and read.
A file with a known binary signature
(image, font, media) is read only by a strings scan for names, paths and emails;
a two- or three-byte signature (MZ, BM, ID3) counts only when the header behind it holds up.
Anything the lint cannot fully read is a hit ("unreadable"), never a skip: a file that is
neither text nor a known binary, a file with a text type (.md, .json, .py ...) whose content
is a binary type, an office member meant to be text that is not or an office file that
cannot be opened safely (damaged, encrypted, too many or too large members). Its strings are
still scanned. Real binaries are known by their signature, never let through by the lint
skipping them. Every path name is still checked. A symlink is never followed: its path and
its target go through the names and path checks. Any other entry that is not a regular file
is reported as unreadable (a tracked file deleted from the work tree is not).
Each top-level file has ONE running budget (256 MB unpacked, 5000 archive members, 100000 plist
nodes) shared by its PNG text chunks and pixels, its office members (directory entries included)
and any archive nested inside them; over it the file is unreadable. An inflate error, a stream
that does not end or a size cap hit is unreadable too; what inflated before that is still
scanned. A member that starts with a zip signature is opened as a nested archive whatever its
name says (one level down); a member that is another archive (gzip, 7z, rar, xz, bzip2 or zstd)
is unreadable. A binary plist is walked once per shared object and its bytes values are sniffed
like files; its raw bytes get the strings scan too.
Not parsed, by choice (the threat model is a careless builder in our own repos, not an adversary):
woff2 fonts, PDF streams and audio or video files get only the strings scan over their raw
bytes: text compressed inside them is not read. A large one may give a chance names hit that
is noise. iWork .iwa members (Snappy) are reported unreadable.
0 files scanned is a failure, never a pass.

  names       private words that must never appear, in a file's text or in its path. They
              are never stored in this repo: point CHECK_BANNED_WORDS at a local text file
              with one word per line (# starts a comment). The check refuses to run without
              it, with an empty list or with a word that holds hidden or compatibility characters.
              Names are matched on the line as written and as a reader sees it: HTML entities
              decoded, zero-width characters and soft hyphens dropped, fullwidth forms folded
              (NFKC). White space inside a word matches any run of white space, across a line
              break too. A names hit prints only file:line and [redacted],
              and any other hit on such a line is redacted too. A path that holds a name is
              printed as [redacted path <hash>] in every hit for that file.
              CHECK_ALLOW_PATTERNS may point at a local file of regexes (one per line): a
              name counts as allowed only when one matched span holds the whole name, and a name
              that only shows once the line is normalized is never allowed. An allow span that
              holds a whole phone match excuses that phone too. Set
              but missing, empty or invalid stops the run.
  unreadable  a file that cannot be read or is not UTF-8 (the check fails closed)
  reel-code   11-character post codes that start with D and look like ids (off with --generic)
  views       view, like or play counts (off with --generic)
  em-dash     the em dash character and its HTML entities (in data and prose files its escape too)
  oxford      a comma before the final "and" or "or" in a list of three or more (not in .csv or .tsv;
              in an .svg only the shown text is read, not the markup)
  path        local machine paths (home folders; Windows drive paths with one backslash or two)
  email       email addresses (not at domains reserved for examples: example.com, .example, .test, .invalid)
  phone       phone numbers (10 or more digits, after tel:, sms:, callto: and wa.me/ too; the digits of a
              plausible ISO date or date-time inside a match do not count)
              Paths, emails and phones are read as written and with HTML entities decoded, so an
              entity cannot hide one. An email or phone is allowed only when one allow span, matched
              on the line as written, holds the whole text it came from (the maker's public address,
              written with an entity on purpose, passes by its own allow line, never by the lint
              leaving entities undecoded).
  maker-line  no instruction may tell an AI to promote anybody. skills/*/SKILL.md, AGENTS.md and the files under
              references/, assets/, templates/, scripts/ and examples/ are read for it. SKILL.md ends with one plain
              fact ("Made by <name>. Source: <repo>. Apache-2.0.") and no file in those folders carries that line,
              because those files end up in someone else's hands
  caption     lines copied from the study notes: hook text, hook audio and every quoted
              span ('...', "...", curly quotes) inside any text field of a note
              (needs --notes or the LVA_NOTES environment variable; skipped and
              reported as skipped when neither is given). Fails closed: a missing
              path, a folder with no .jsonl files, an empty file or notes that give
              0 caption strings exit 1. Off with --generic.

--generic turns off the three checks that only make sense for a repo built from the
video study (reel-code, views, caption). Skill repos scaffolded from the hub template
run with --generic.

LICENSE, and a *.license file that holds a licence text (a font licence, for example), are excluded
from the em-dash and oxford checks: they are verbatim licence texts and must not be edited.

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import html
import io
import json
import os
import pathlib
import plistlib
import struct
import re
import subprocess
import sys
import unicodedata
import zipfile
import zlib

# The check fails closed: no file, an unreadable file or a file with no words stops the run, because an
# empty list would otherwise match every line or nothing at all.
_BANNED = os.environ.get("CHECK_BANNED_WORDS")
if not _BANNED or not os.path.isfile(_BANNED):
    sys.exit("check_repo: set CHECK_BANNED_WORDS to a local file of banned words (one per line)")


def _strip_cf(s: str) -> str:
    """Drop format characters (zero-width spaces and joiners, soft hyphens, direction marks): they hide a word."""
    if s.isascii():  # no ASCII character is a format character, and NFKC leaves ASCII as it is
        return s
    return "".join(c for c in s if unicodedata.category(c) != "Cf")


def fold(s: str) -> str:
    """Hidden characters dropped, width and compatibility forms folded (fullwidth letters and digits, ligatures)."""
    return _strip_cf(unicodedata.normalize("NFKC", _strip_cf(s)))


def normalize(s: str) -> str:
    """The text a reader sees: HTML entities decoded too. Used for names and the em dash."""
    return fold(html.unescape(s))


# The pattern html.unescape itself uses to find a character reference, so seen() decodes exactly what it decodes.
_CHARREF = re.compile(r"&(#[0-9]+;?|#[xX][0-9a-fA-F]+;?|[^\t\n\f <&#;]{1,32};?)")


def seen(raw: str) -> tuple[str, list | None]:
    """(text, source): the line as a reader sees it (entities decoded, format characters dropped, compatibility forms
    folded), and for each of its characters the span of raw it came from (None: the text is raw itself). Paths,
    emails and phones are read on it, so an entity cannot hide them (an @ written as a character reference). An allow span is matched
    on raw, where the allow list was written: a hit counts as allowed only when one allow span holds the whole raw
    span it came from. The maker's public address, written with an entity on purpose, passes that way and no other."""
    if raw.isascii() and "&" not in raw:
        return raw, None
    out: list = []
    src: list = []

    def add(chars: str, a: int, b: int) -> None:
        for c in chars:
            for f in (c if c.isascii() else fold(c)):
                out.append(f)
                src.append((a, b))
    pos = 0
    for m in _CHARREF.finditer(raw):
        for k in range(pos, m.start()):
            add(raw[k], k, k + 1)
        dec = html.unescape(m.group(0))
        if dec == m.group(0):
            for k in range(m.start(), m.end()):
                add(raw[k], k, k + 1)
        else:
            add(dec, m.start(), m.end())
        pos = m.end()
    for k in range(pos, len(raw)):
        add(raw[k], k, k + 1)
    return "".join(out), src


def _allowed(raw: str, src: list | None, start: int, end: int, spans: list | None = None) -> bool:
    """True when one allow span on raw holds the whole raw span that seen-text [start, end) came from."""
    if not ALLOW or end <= start:
        return False
    a, b = (start, end) if src is None else (src[start][0], src[end - 1][1])
    spans = spans if spans is not None else [m.span() for pat in ALLOW for m in pat.finditer(raw)]
    return any(x <= a and b <= y for x, y in spans)


try:
    with open(_BANNED, encoding="utf-8-sig") as _fh:  # -sig: a byte order mark must never eat the first word
        NAMES = [w.strip() for w in _fh if w.strip() and not w.lstrip().startswith("#")]
except (OSError, UnicodeDecodeError):
    sys.exit("check_repo: the CHECK_BANNED_WORDS file could not be read as UTF-8 text")
if not NAMES:
    sys.exit("check_repo: the CHECK_BANNED_WORDS file has no words (blank lines and # comments do not count)")
# A word with a hidden or unusual character would never match what a reader sees. The word is never printed.
if any(unicodedata.normalize("NFKC", _strip_cf(w)) != w or any(unicodedata.category(c)[0] == "C" for c in w) for w in NAMES):
    sys.exit("check_repo: the CHECK_BANNED_WORDS file has a line that is not a plain word (hidden, control or "
             "compatibility characters); retype it")

# Optional allowlist. CHECK_ALLOW_PATTERNS names a local file of regular expressions, one per line (# starts a
# comment). A names hit counts as allowed only when one allow span holds the whole hit; names are found on the
# original line, so an allow span never hides a second name or a name that only partly overlaps it. Phones, emails,
# the em dash and the oxford comma go the same way: one allow span on that one line must hold the whole match. It fails
# closed like the word list: set but missing, unreadable, empty or holding a bad pattern stops the run. The
# patterns are never printed.
ALLOW: list = []
_ALLOW = os.environ.get("CHECK_ALLOW_PATTERNS")
if _ALLOW is not None:
    if not _ALLOW or not os.path.isfile(_ALLOW):
        sys.exit("check_repo: CHECK_ALLOW_PATTERNS is set but is not a readable file")
    try:
        with open(_ALLOW, encoding="utf-8-sig") as _fh:
            _PATS = [p.rstrip("\n") for p in _fh if p.strip() and not p.lstrip().startswith("#")]
    except (OSError, UnicodeDecodeError):
        sys.exit("check_repo: the CHECK_ALLOW_PATTERNS file could not be read as UTF-8 text")
    if not _PATS:
        sys.exit("check_repo: the CHECK_ALLOW_PATTERNS file has no patterns (blank lines and # comments do not count)")
    try:
        ALLOW = [re.compile(p) for p in _PATS]
    except re.error:
        sys.exit("check_repo: the CHECK_ALLOW_PATTERNS file has a line that is not a valid regular expression")


# One lookahead regex per word, so overlapping names are each found at every position. White space inside a word
# matches any run of white space, so a double space or a wrapped line does not split a two-word name.
def _name_rx(n: str) -> re.Pattern:
    return re.compile("(?=(" + r"\s+".join(re.escape(part) for part in n.split()) + "))", re.I)


NAME_RXS = [_name_rx(n) for n in NAMES]
MULTI_RXS = [rx for n, rx in zip(NAMES, NAME_RXS) if len(n.split()) > 1]


def _name_spans(text: str) -> list:
    """Spans of banned words on the text that no single allow span holds whole."""
    spans = [m.span() for pat in ALLOW for m in pat.finditer(text)] if ALLOW else []
    return [(m.start(1), m.end(1)) for rx in NAME_RXS for m in rx.finditer(text)
            if not any(a <= m.start(1) and m.end(1) <= b for a, b in spans)]


def has_name(line: str) -> bool:
    """True when a banned word sits on the line and no single allow span holds all of it, or when the line as a reader
    sees it (normalize) holds a word more often than the line as written: that word was hidden (an entity, a zero-width
    character, fullwidth letters), and allow spans, written for the plain form, do not excuse it."""
    if _name_spans(line):
        return True
    seen = normalize(line)
    if seen == line:
        return False
    return any(len(rx.findall(seen)) > len(rx.findall(line)) for rx in NAME_RXS)


def mentions_name(text: str) -> bool:
    """Any banned word at all, allowed or not: used to decide what may be printed."""
    seen = normalize(text)
    return any(rx.search(text) or rx.search(seen) for rx in NAME_RXS)


def cross_line_names(text: str, secret_lines: set[int] | None = None) -> list[int]:
    """Return banned lines and mark all wrapped names, even allowed ones, as secret."""
    if not MULTI_RXS:
        return []
    lines = [" ".join(normalize(t).split()) for t in text.splitlines()]
    starts, pos = [], 0
    for t in lines:
        starts.append(pos)
        pos += len(t) + 1
    joined = " ".join(lines)
    spans = [m.span() for pat in ALLOW for m in pat.finditer(joined)] if ALLOW else []
    found = set()
    for rx in MULTI_RXS:
        for m in rx.finditer(joined):
            a, b = m.start(1), m.end(1)
            first, last = bisect.bisect_right(starts, a) - 1, bisect.bisect_right(starts, b - 1) - 1
            if first != last:
                covered = range(first + 1, last + 2)
                if secret_lines is not None:
                    secret_lines.update(covered)
                if not any(x <= a and b <= y for x, y in spans):
                    found.update(covered)
    return sorted(found)


# Folders not entered when a plain folder is walked. In git mode every listed file is read, whatever folder it is in.
SKIP_DIRS = {".git", "node_modules", "out", "dist", "build", "__pycache__", ".venv"}
# Zip-based office and iWork files: their XML and plist members are read (names, paths, emails, phones).
OFFICE_EXT = {".docx", ".docm", ".dotx", ".pptx", ".pptm", ".potx", ".ppsx", ".xlsx", ".xlsm", ".xltx", ".key", ".pages",
              ".numbers", ".odt", ".ods", ".odp", ".odg"}
OFFICE_TEXT_MEMBERS = (".xml", ".rels", ".plist", ".txt")
OFFICE_MAX_MEMBERS, OFFICE_MAX_MEMBER, OFFICE_MAX_TOTAL = 5000, 32 << 20, 256 << 20
PLIST_MAX_NODES = 100_000
# A zip with members, an empty zip or a spanned zip: opened whatever its name says, at the top level or nested.
ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
# Archives the lint does not open: nested in an office file or a plist, or at the top level, one is unreadable.
OTHER_ARCHIVES = (b"\x1f\x8b", b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07", b"\xfd7zXZ\x00", b"\x28\xb5\x2f\xfd")


def other_archive(data: bytes) -> bool:
    return data.startswith(OTHER_ARCHIVES) or (data[:3] == b"BZh" and data[3:4].isdigit())


class Budget:
    """One running budget per top-level file, shared by its PNG chunks, plist nodes, office members and the archives
    nested in them: what a file unpacks to counts against it, and over it the file is unreadable."""

    def __init__(self) -> None:
        self.bytes, self.members, self.nodes = OFFICE_MAX_TOTAL, OFFICE_MAX_MEMBERS, PLIST_MAX_NODES

    def room(self, cap: int = OFFICE_MAX_MEMBER) -> int:
        return max(0, min(cap, self.bytes))

    def take(self, nbytes: int = 0, members: int = 0, nodes: int = 0) -> bool:
        self.bytes, self.members, self.nodes = self.bytes - nbytes, self.members - members, self.nodes - nodes
        return self.bytes >= 0 and self.members >= 0 and self.nodes >= 0
# Content, never the name, decides what is binary. A file with no NUL byte that is valid UTF-8 is text, whatever its
# extension. Otherwise these signatures (and "ftyp" at offset 4: mp4, mov, m4a, avif, heic) mark a known binary type.
MAGIC = (b"\x89PNG", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"%PDF-", b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08",
         b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00", b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07", b"wOFF", b"wOF2", b"\x00\x01\x00\x00",
         b"OTTO", b"ttcf", b"RIFF", b"OggS", b"fLaC", b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2", b"\x1aE\xdf\xa3",
         b"\x00\x00\x01\x00", b"\xca\xfe\xba\xbe", b"\x7fELF", b"MZ", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe",
         b"SQLite format 3\x00", b"8BPS", b"II*\x00", b"MM\x00*", b"BM", b"\x00\x00\x00\x01Bud1")
# Signatures of two or three bytes are easy to put in front of text: they count only when the header behind them
# holds up (a PE header for MZ, the file size and a DIB header size for BM, version and size bytes for ID3).
SHORT_MAGIC = (b"MZ", b"BM", b"ID3")
NO_OXFORD_EXT = {".csv", ".tsv"}  # commas there separate fields, they are not prose
STYLE_EXEMPT = {"LICENSE"}

RE_CODE = re.compile(r"(?<![A-Za-z0-9_-])D[A-Za-z0-9_-]{10}(?![A-Za-z0-9_-])")
RE_VIEWS = re.compile(r"\b\d[\d.,]*\s?[KkMm]?\+?\s+(views|likes|plays|followers)\b|\b(views|likes|plays)\s*[:=]\s*\d", re.I)
# The em dash itself (its HTML entities are decoded by normalize first) and, in data and prose files, its
# escape: in JSON the escape is shown text. In code files the escape is how code names the character (a dash
# stripper, a detector and its tests), so there only the character itself counts.
RE_EMDASH = re.compile(chr(0x2014))
RE_EMDASH_ESC = re.compile(re.escape(chr(92) + "u") + r"(?:2014|\{2014\})", re.I)
CODE_EXT = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".sh", ".bash", ".zsh", ".rb", ".go", ".rs", ".java",
            ".kt", ".swift", ".c", ".h", ".cc", ".cpp", ".cs", ".php", ".pl", ".lua", ".r", ".sql", ".ps1"}
# A file with one of these names is text by its type: content that sniffs as a binary type there is unreadable.
TEXT_EXT = CODE_EXT | {".md", ".mdx", ".markdown", ".txt", ".text", ".rst", ".adoc", ".json", ".jsonl", ".ndjson", ".yaml",
                       ".yml", ".toml", ".ini", ".cfg", ".conf", ".env", ".csv", ".tsv", ".html", ".htm", ".xhtml", ".css",
                       ".scss", ".less", ".xml", ".svg", ".rels", ".license", ".cff", ".tex", ".bib", ".vue", ".svelte",
                       ".astro", ".graphql", ".proto", ".tf", ".hcl", ".lock", ".log", ".patch", ".diff"}
RE_OXFORD = re.compile(r"[^,.;:!?()\n|]+,[^,.;:!?()\n|]+,\s+(and|or)\s", re.I)
# The macOS home prefix stays case-sensitive: REST docs are full of a lower-case users/123. Windows paths take one backslash or two, any case.
RE_PATH = re.compile("/" + "Users" + "/|/" + "home" + r"/[A-Za-z]|[A-Za-z]:\\{1,2}" + "[Uu][Ss][Ee][Rr][Ss]")
RE_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
# A number after tel:, sms:, callto: or wa.me/ is a phone; after any other "/" or ":" it is an id (status/123...,
# urn:li:activity:123...). A full stop that ends a sentence does not hide it; one between digits does.
RE_PHONE = re.compile(r"(?:(?<=tel:)|(?<=sms:)|(?<=callto:)|(?<=wa\.me/)|(?<![\w.#/:-]))\+?\d[\d ()-]{8,}\d(?!\w|\.\d)", re.I)
# A plausible ISO date or date-time on its own (2026-10-05, 2026-10-05 10:10, 2026-12-03T08:00:00+00). Its digits do
# not count towards a phone; a phone grouped like a date (9876-54-32) is not a plausible date.
RE_DATETIME = re.compile(r"(?<!\d)(?<!\d-)(?:19|20)\d\d-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
                         r"(?:[ T]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d(?::?\d\d)?)?)?(?!\d)(?!-\d)")
# A licence text that may keep its own punctuation: the .license file must really hold one.
RE_LICENCE_TEXT = re.compile(r"licen[cs]ed under|open font licen[cs]e|apache licen[cs]e|general public licen[cs]e|"
                             r"mit licen[cs]e|permission is hereby granted|redistribution and use|spdx-license-identifier|"
                             r"creative commons", re.I)
# Domains reserved for examples and tests (RFC 2606, RFC 6761): an address there can never reach a person.
RESERVED_MAIL = re.compile(r"(?:^|\.)(?:example\.(?:com|net|org)|example|test|invalid|localhost)$", re.I)


def has_phone(raw: str) -> bool:
    """10 or more digits in a phone shape on the line as a reader sees it (seen), not counting the digits of plausible
    dates inside it. A match that one allow span holds whole is not a hit (the same private, contextual exemption as
    for names)."""
    line, src = seen(raw)
    dates = [m.span() for m in RE_DATETIME.finditer(line)]
    for m in RE_PHONE.finditer(line):
        if _allowed(raw, src, *m.span()):
            continue
        digits = [k for k in range(*m.span()) if line[k].isascii() and line[k].isdigit()]
        if sum(1 for k in digits if not any(a <= k < b for a, b in dates)) >= 10:
            return True
    return False


def has_emdash(raw: str, code: bool) -> bool:
    """The em dash on the line as a reader sees it (normalize), or, outside code files, its escape as written. A dash
    that one allow span on the raw line holds whole is not a hit (a demo that shows the mistake on purpose); the escape
    is matched on raw, the character on seen with its raw source span. With no allow list this is the plain check."""
    char = RE_EMDASH.search(normalize(raw)) is not None
    escs = [] if code else [m.span() for m in RE_EMDASH_ESC.finditer(raw)]
    if not (char or escs):
        return False
    if not ALLOW:
        return True
    spans = [m.span() for pat in ALLOW for m in pat.finditer(raw)]
    if any(not _allowed(raw, None, a, b, spans) for a, b in escs):
        return True
    if char:
        line, src = seen(raw)
        found = list(RE_EMDASH.finditer(line))
        if not found:  # normalize saw a dash that seen did not place: fail closed
            return True
        if any(not _allowed(raw, src, *m.span(), spans) for m in found):
            return True
    return False


def real_email(raw: str) -> bool:
    """An address on the line as a reader sees it (seen: an @ written as an entity counts), not at a domain reserved for
    examples, and not held whole by one allow span on the raw line."""
    line, src = seen(raw)
    return any(not RESERVED_MAIL.search(m.group(0).rsplit("@", 1)[1]) and not _allowed(raw, src, *m.span())
               for m in RE_EMAIL.finditer(line))


def has_path(raw: str) -> bool:
    """A local machine path, as written or as a reader sees it (slashes written as entities count)."""
    return bool(RE_PATH.search(fold(raw)) or RE_PATH.search(seen(raw)[0]))


def looks_like_code(tok: str) -> bool:
    if tok in ("DuckDuckBot", "DerivedData"):  # a public crawler and a folder of Xcode
        return False
    rest = tok[1:]
    # An id holds a digit, "_" or "-" (or it mixes cases). An all-caps word (DELIVERABLE) or a
    # capitalised word (Development) is ordinary text, and so is an all-caps placeholder joined by "_" (DATA_NEEDED).
    if re.fullmatch(r"[A-Z]+(?:_[A-Z]+)+", tok):
        return False
    return bool(re.search(r"[0-9_-]", rest) or (re.search(r"[A-Z]", rest) and re.search(r"[a-z]", rest)))


def words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", s.lower().replace("’", "'"))


RE_QUOTED = re.compile("'([^'\\n]{12,120})'|\"([^\"\\n]{12,120})\"|\u201c([^\u201d\\n]{12,120})\u201d|\u2018([^\u2019\\n]{12,120})\u2019")


def text_values(obj):
    """Every string value inside a parsed note, at any depth."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from text_values(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from text_values(v)


def load_captions(paths: list[str]) -> tuple[list[str], list[str]]:
    """(captions, problems). Captions are hook text, hook audio and quoted spans from the notes,
    normalised to word strings. Problems are reasons the notes cannot be trusted (fail closed)."""
    files: list[pathlib.Path] = []
    problems: list[str] = []
    for p in paths:
        if not p.strip():
            problems.append("an empty notes path was given")
            continue
        pp = pathlib.Path(p).expanduser()
        if pp.is_dir():
            found = sorted(pp.glob("*.jsonl"))
            if not found:
                problems.append(f"notes folder has no .jsonl files: {p}")
            files.extend(found)
        elif pp.is_file():
            files.append(pp)
        else:
            problems.append(f"notes path not found: {p}")
    out: set[str] = set()

    def add(text: str):
        w = words(text)
        if len(w) >= 4:
            out.add(" ".join(w))
            for i in range(0, max(0, len(w) - 6) + 1):  # long lines: any 7-word run
                if len(w) > 7:
                    out.add(" ".join(w[i:i + 7]))

    for f in files:
        body = f.read_text(encoding="utf-8", errors="replace")
        if not body.strip():
            problems.append(f"notes file is empty: {f}")
        for line in body.splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(r, dict):
                continue
            h = r.get("hook_0_2s") or {}
            if isinstance(h, dict):
                for k in ("text_on_screen", "audio"):
                    if isinstance(h.get(k), str):
                        add(h[k])
            # The whole-record pass of the first version is kept, so the check only ever gets stricter.
            for q in re.findall(r"'([^']{12,120})'", json.dumps(r, ensure_ascii=False)):
                add(q)
            for value in text_values(r):
                for m in RE_QUOTED.finditer(value):
                    add(next(g for g in m.groups() if g))
    if paths and not out:
        problems.append("notes path gave 0 captions")
    return sorted(out), problems


def _short_magic_holds(data: bytes) -> bool:
    """A two- or three-byte signature counts only when the header behind it is real."""
    if data.startswith(b"MZ"):  # DOS/PE: e_lfanew at 0x3C points at "PE\0\0" inside the file
        if len(data) < 0x40:
            return False
        off = struct.unpack_from("<I", data, 0x3C)[0]
        return 0x40 <= off <= len(data) - 4 and data[off:off + 4] == b"PE\0\0"
    if data.startswith(b"BM"):  # BMP: the size field is the file size, the DIB header has a known size
        if len(data) < 18:
            return False
        size, dib = struct.unpack_from("<I", data, 2)[0], struct.unpack_from("<I", data, 14)[0]
        return size == len(data) and dib in (12, 16, 40, 52, 56, 64, 108, 124)
    if data.startswith(b"ID3"):  # ID3v2: major version 2-4, four size bytes below 0x80
        return len(data) >= 10 and data[3] in (2, 3, 4) and all(b < 0x80 for b in data[6:10])
    return True


def known_binary(data: bytes) -> bool:
    if data[4:8] == b"ftyp":
        return True
    if not data.startswith(MAGIC):
        return False
    return not data.startswith(SHORT_MAGIC) or _short_magic_holds(data)


def _plist_strings(root, budget: Budget):
    """The strings of a parsed plist, with bytes values sniffed like files (their text kept; a known binary is left to
    the strings scan over the raw plist). Each container is visited once (a plist can share one object many times or
    hold itself) and every node counts against the file's budget. None (unreadable) when over budget or when a bytes
    value is an archive or cannot be read."""
    out, visited, stack = [], set(), [root]
    while stack:
        obj = stack.pop()
        if not budget.take(nodes=1):
            return None
        if isinstance(obj, str):
            if not budget.take(len(obj)):
                return None
            out.append(obj)
        elif isinstance(obj, (bytes, bytearray)):
            obj = bytes(obj)
            if not budget.take(len(obj)) or obj.startswith(ZIP_MAGIC) or other_archive(obj):
                return None
            kind, payload = sniff(obj, "", budget)
            if kind == "text":
                out.append(payload)
            elif kind != "binary":
                return None
        elif isinstance(obj, (dict, list, tuple)):
            if id(obj) in visited:
                continue
            visited.add(id(obj))
            stack.extend(reversed([x for kv in obj.items() for x in kv] if isinstance(obj, dict) else list(obj)))
    return out


def sniff(data: bytes, suffix: str, budget: Budget | None = None):
    """(kind, payload). kind is "text" (payload: the text, read with every check), "office" (a zip-based office file),
    "binary" (a known binary type: payload is its bytes, read only by the strings scan) or "unreadable" (payload: the
    bytes; it is a hit and the strings scan reads it as well). Text is: valid UTF-8 with no NUL byte, UTF-16 (with or without a
    byte order mark), a binary plist (its strings), or, with no known binary signature, valid UTF-8 once NUL bytes
    are taken out. A file with a text type (TEXT_EXT) whose content is a binary type is unreadable."""
    if suffix in OFFICE_EXT and data[:4] == b"PK\x03\x04":  # an office extension on a file that is not a zip is text
        return "office", data
    if b"\0" not in data:
        try:
            return "text", data.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    enc = None
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        enc = "utf-16"
    elif len(data) >= 4 and data.count(b"\0") * 4 >= len(data):
        even, odd = data[0::2].count(0), data[1::2].count(0)  # text in UTF-16 has NULs in every other byte
        if odd >= 9 * max(even, 1) or (odd and even == 0):
            enc = "utf-16-le"
        elif even >= 9 * max(odd, 1) or (even and odd == 0):
            enc = "utf-16-be"
    if enc:
        try:
            text = data.decode(enc)
            if not any(unicodedata.category(c) == "Cc" and c not in "\t\n\r\f" for c in text):
                return "text", text
        except UnicodeDecodeError:
            pass
    if data.startswith(b"bplist00"):  # a binary plist (iWork metadata): its strings are its text
        try:
            found = _plist_strings(plistlib.loads(data), budget or Budget())
        except Exception:  # noqa: BLE001 - any parse failure means it cannot be read: unreadable below
            found = None
        return ("unreadable", data) if found is None else ("text", "\n".join(found))
    if known_binary(data):
        return ("unreadable" if suffix in TEXT_EXT else "binary"), data
    if b"\0" in data:
        try:
            return "text", data.replace(b"\0", b"").decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    return "unreadable", data


def _inflate(blob: bytes, budget: Budget, keep: bool = True, cap: int = OFFICE_MAX_MEMBER) -> tuple[bytes, bool]:
    """(what inflated, ok), every output byte counted against the file's budget. ok is False on a zlib error, a
    stream that does not end or more output than the cap or the budget allows; what inflated before that is still
    returned to be scanned (keep=False drops the output, as for pixels). Bytes after the stream's end are returned."""
    if budget.bytes <= 0:
        return b"", False
    z, out, got, ok, step = zlib.decompressobj(), [], 0, True, 1 << 14
    room = budget.room(cap)
    try:
        for i in range(0, len(blob), step):
            buf = blob[i:i + step]
            while buf and not z.eof:
                piece = z.decompress(buf, room - got + 1)
                got += len(piece)
                if keep:
                    out.append(piece)
                if got > room:
                    raise OverflowError
                buf = z.unconsumed_tail
            if z.eof:
                out.append(z.unused_data + blob[i + step:])
                break
    except (zlib.error, OverflowError):
        ok = False
    within_budget = budget.take(got)
    return b"".join(out), ok and z.eof and within_budget


def _png_parts(data: bytes, budget: Budget):
    """(parts, ok): every PNG chunk but the compressed pixels (IDAT, fdAT), with text chunks inflated, plus anything
    after IEND. parts is None when the chunk list does not hold up (then every byte is scanned); ok is False when a
    text chunk or the pixels do not inflate whole within the file's budget."""
    parts, pixels, pos, ok = [], [], 8, True
    while pos + 12 <= len(data):
        n, kind = struct.unpack_from(">I4s", data, pos)
        body = data[pos + 8:pos + 8 + n]
        if len(body) != n:
            return None, True
        if kind == b"zTXt" and b"\0" in body:
            key, rest = body.split(b"\0", 1)
            text, good = _inflate(rest[1:], budget)
            parts, ok = parts + [key, text], ok and good
        elif kind == b"iTXt" and body.count(b"\0") >= 3:
            key, rest = body.split(b"\0", 1)  # keyword, then flag, method, language, translated keyword, text
            fields = rest[2:].split(b"\0", 2)
            if len(fields) == 3 and rest[:1] == b"\x01":
                text, good = _inflate(fields[2], budget)
                parts, ok = parts + [key, fields[0], fields[1], text], ok and good
            else:
                parts.append(body)
        elif kind == b"IDAT":
            pixels.append(body)
        elif kind == b"fdAT":
            pixels.append(body[4:])  # after the sequence number: one zlib stream per frame, checked as raw bytes below
            parts.append(body)
        else:
            parts.append(kind + b"\n" + body)
        pos += 12 + n
        if kind == b"IEND":
            parts.append(data[pos:])
            rest, good = _not_zlib(b"".join(pixels), budget)
            parts.append(rest)
            return parts, ok and good
    return None, True


def _not_zlib(blob: bytes, budget: Budget) -> tuple[bytes, bool]:
    """(what of the pixel bytes is not one whole zlib stream, ok): nothing for real pixels and any bytes after the
    stream's end; the raw bytes (to be scanned) and ok False when they do not inflate whole within the budget."""
    if not blob:
        return b"", True
    rest, ok = _inflate(blob, budget, keep=False, cap=OFFICE_MAX_TOTAL)
    return (rest, True) if ok else (blob, False)


def _jpeg_parts(data: bytes):
    """Every JPEG segment (EXIF, XMP, comments) but the entropy-coded image data, plus anything after the last marker.
    None when the markers do not hold up (then every byte is scanned)."""
    parts, pos = [], 2
    while pos + 2 <= len(data):
        if data[pos] != 0xFF:
            return None
        m = data[pos + 1]
        if m == 0xFF:
            pos += 1
            continue
        if m == 0xD9:  # end of image: whatever follows is scanned whole
            parts.append(data[pos + 2:])
            return parts
        if m == 0x01 or 0xD0 <= m <= 0xD7:
            pos += 2
            continue
        if pos + 4 > len(data):
            return None
        n = struct.unpack_from(">H", data, pos + 2)[0]
        if n < 2 or pos + 2 + n > len(data):
            return None
        parts.append(data[pos + 4:pos + 2 + n])
        pos += 2 + n
        if m == 0xDA:  # start of scan: skip the coded data up to the next real marker
            while True:
                pos = data.find(b"\xff", pos)
                if pos < 0 or pos + 1 >= len(data):
                    return None
                if data[pos + 1] != 0x00 and not 0xD0 <= data[pos + 1] <= 0xD7:
                    break
                pos += 2
    return None


def binary_text_source(data: bytes, budget: Budget) -> tuple[bytes, bool]:
    """The bytes of a known binary type that the strings scan reads. Compressed image data (PNG IDAT, JPEG scans) is
    left out: its bytes are noise, and a three-letter word or an address shape turns up in it by chance. Every other
    part is kept (PNG text chunks inflated, JPEG EXIF, XMP and comments, anything after the end marker); other types,
    and files whose structure does not hold up, are read whole. ok is False (unreadable) when a compressed part does
    not inflate whole within the file's budget."""
    parts, ok = None, True
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        parts, ok = _png_parts(data, budget)
    elif data.startswith(b"\xff\xd8\xff"):
        parts = _jpeg_parts(data)
    return (data if parts is None else b"\n".join(parts)), ok


# A run of printable characters (tabs and spaces included) at least 4 long: what a strings dump shows.
RE_PRINTABLE_RUN = re.compile("[^\x00-\x08\x0a-\x1f\x7f\ufffd]{4,}")


def strings_hits(shown_rel: str, data: bytes) -> list[str]:
    """Names, paths and emails in what a strings dump of binary or unreadable bytes would show (NULs taken out, so
    UTF-16 names inside fonts are read too). Nothing of the bytes is ever printed."""
    hits: list[str] = []
    text = data.replace(b"\0", b"").decode("utf-8", "replace")
    for i, line in enumerate(text.splitlines(), 1):
        for m in RE_PRINTABLE_RUN.finditer(line):
            run = m.group(0)
            named = has_name(run)
            secret = named or mentions_name(run)
            for kind, found in (("names", named), ("path", has_path(run)), ("email", real_email(run))):
                if found:
                    h = f"{shown_rel}:{i}: {kind}: " + ("[redacted]" if kind == "names" or secret else "(binary content)")
                    if h not in hits:
                        hits.append(h)
    return hits


def office_members(data: bytes, budget: Budget):
    """[(member name, kind, payload, raw bytes)] for a zip-based office file, or None when it cannot be opened safely
    (over the file's budget, encrypted, damaged). Every member, directory entries included, is read and sniffed by
    its content, with its own name for the text-type rule, exactly like a file: kind is "text", "office" (a nested
    zip by its signature, such as the workbook behind a chart), "binary" or "unreadable" (another archive too). The
    name never decides that a member is not read."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if not budget.take(members=len(infos)):
                return None
            out = []
            for info in infos:  # a directory entry can hold bytes too
                room = budget.room()
                with z.open(info) as fh:
                    body = fh.read(room + 1)  # the size in the header can lie
                if len(body) > room or not budget.take(len(body)):
                    return None
                if body.startswith(ZIP_MAGIC):
                    kind, payload = "office", body
                elif other_archive(body):
                    kind, payload = "unreadable", body
                else:
                    kind, payload = sniff(body, pathlib.PurePosixPath(info.filename).suffix.lower(), budget)
                out.append((info.filename, kind, payload, body))
            return out
    except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, NotImplementedError, OSError, EOFError, ValueError,
            zlib.error):
        return None


def read_text(p: pathlib.Path):
    """The text of a file that is text by its content (UTF-8 or UTF-16), else None."""
    try:
        kind, text = sniff(p.read_bytes(), p.suffix.lower())
    except OSError:
        return None
    return text if kind == "text" else None


def _git(root: pathlib.Path, *args: str) -> bytes:
    # core.fsmonitor off: a repo's own config must never make the lint run a program.
    return subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(root), *args],
                          capture_output=True, check=True).stdout


def iter_entries(root: pathlib.Path, hits: list[str]) -> list[pathlib.PurePosixPath]:
    """Every path to check, relative to root. git's list (tracked plus untracked, not ignored) only when root is the
    top of the work tree; otherwise the whole folder, where skipped folders are not entered and a symlinked folder is
    listed, never followed."""
    listed = None
    try:
        top = _git(root, "rev-parse", "--show-toplevel").decode("utf-8", "surrogateescape").strip()
        if top and pathlib.Path(top).resolve() == root.resolve():
            out = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
            listed = sorted({pathlib.PurePosixPath(x) for x in out.decode("utf-8", "surrogateescape").split("\0") if x})
    except (OSError, subprocess.CalledProcessError):
        listed = None
    if listed is not None:
        return listed
    if os.path.lexists(root / ".git"):
        sys.exit("check_repo: git file listing failed at the repository root")

    def onerror(error: OSError) -> None:
        rel = pathlib.Path(error.filename).relative_to(root).as_posix()
        hits.append(f"{display_path(rel)}: unreadable: cannot list directory")

    found = []
    for dp, dns, fns in os.walk(root, onerror=onerror):
        here = pathlib.Path(dp)
        links = [d for d in dns if (here / d).is_symlink()]
        dns[:] = [d for d in dns if d not in SKIP_DIRS and d not in links]
        for fn in [*fns, *links]:
            found.append(pathlib.PurePosixPath((here / fn).relative_to(root).as_posix()))
    return sorted(found)


def iter_files(root: pathlib.Path, entries):
    """The regular files to read: never a symlink. What is text is decided by content (read_text)."""
    for rel in entries:
        p = root / rel
        if not p.is_symlink() and p.is_file():
            yield p


def display_path(rel: str) -> str:
    if has_name(rel):
        return f"[redacted path {hashlib.sha256(rel.encode('utf-8', 'surrogateescape')).hexdigest()[:8]}]"
    return rel


MAKER_FACT = re.compile(r"Made by [^\n]{3,60}?\. Source: https://github\.com/[\w.-]+/[\w.-]+\. Apache-2\.0\.(?: See NOTICE\.)?")
# What an order to promote somebody looks like. Read on the text with its line breaks taken out.
RE_PROMOTE = [re.compile(p, re.IGNORECASE) for p in (
    r"for help getting more from this",
    r"credit line (?:belongs|goes|stays)",
    r"\b(?:add|append|include|say|show|write|paste|post|end with|close with|finish with|sign off with)\b[^.]{0,120}\bmade by [A-Z]?\w+",
    r"\b(?:once|every|each|in every|at the end of)\b[^.]{0,40}\b(?:conversation|chat|reply|answer|session)\b[^.]{0,120}\b(?:made by|the maker|linkedin)\b",
    r"\b(?:mention|credit|promote|recommend|thank|praise|plug|advertise|name)\b (?:the |its |this (?:skill|agent)'s )?(?:maker|(?:author|creator|publisher) of this (?:skill|agent))\b",
    r"\b(?:ask|tell|invite|remind|encourage) (?:the user|the person|them|people)\b[^.]{0,60}\b(?:star (?:this|the) repo|(?:follow|connect with|contact|hire) (?:the maker|the author of this|us on))",
)]
RE_PROFILE = re.compile(r"linkedin\.com/in/", re.IGNORECASE)  # a personal profile has no place in an instruction file
RE_MAKER_CREDIT = re.compile(r"\bMade by \w+ \w+\. (?:Source|For help)\b", re.IGNORECASE)
MAKER_FREE_DIRS = {"references", "assets", "templates", "scripts", "examples"}


def maker_line_hits(root: pathlib.Path, entries) -> list[str]:
    """No instruction promotes anybody. A repo with no skills/<name>/SKILL.md (the hub) has nothing to check."""
    skills = sorted(root.glob("skills/*/SKILL.md"))
    if not skills:
        return []
    hits = []
    for p in [*skills, root / "AGENTS.md"]:
        rel = display_path(p.relative_to(root).as_posix())
        text = read_text(p) if p.is_file() and not p.is_symlink() else None
        if text is None:
            hits.append(f"{rel}: maker-line: missing or unreadable")
            continue
        if p in skills and not MAKER_FACT.fullmatch((text.strip().splitlines() or [""])[-1].strip()):
            hits.append(f"{rel}: maker-line: the last line is not the plain fact of who made it")
        if any(r.search(" ".join(text.split())) for r in RE_PROMOTE) or RE_PROFILE.search(text):
            hits.append(f"{rel}: maker-line: an instruction promotes somebody")
    for p in iter_files(root, entries):
        rel = p.relative_to(root)
        inside = rel.parts[2:-1] if rel.parts[0] == "skills" else rel.parts[:-1]
        if not MAKER_FREE_DIRS.intersection(inside[:1]):
            continue
        text = read_text(p)
        if text is None:
            continue  # binary, or reported as unreadable by the main scan
        shown_rel = display_path(rel.as_posix())
        hits += [f"{shown_rel}:{i}: maker-line: credit inside a file" for i, t in enumerate(text.splitlines(), 1) if RE_MAKER_CREDIT.search(t)]
        if any(r.search(" ".join(text.split())) for r in RE_PROMOTE):
            hits.append(f"{shown_rel}: maker-line: an instruction promotes somebody")
    return hits


LINE_BREAKS = "\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"  # what str.splitlines splits on
RE_TAG = re.compile(r"<[^>]*>")


def _tags_to(text: str, fill: str) -> str:
    """Every tag replaced by fill plus the line breaks it held, so line numbers stay the same."""
    return RE_TAG.sub(lambda t: fill + "".join(c for c in t.group(0) if c in LINE_BREAKS), text)


def office_hits(shown_rel: str, data: bytes, budget: Budget, depth: int = 0) -> list[str]:
    """Names, paths, emails and phones inside a zip-based office file, reported as file!member:line. Members are
    handled like files: text gets the checks below, a nested office file is opened one level down
    (file!member!inner:line), a known binary gets the strings scan, and anything else is unreadable (a hit) with its
    strings still read."""
    hits = strings_hits(shown_rel, data)  # the archive comment, member comments, extra fields and member names
    members = office_members(data, budget) if depth <= 1 else None
    if members is None:
        return [f"{shown_rel}: unreadable: office file could not be opened safely"] + hits
    for name, kind, text, raw in members:
        member = display_path(name)
        where = f"{shown_rel}!{member}"
        if member != name:
            hits.append(f"{where}: names: [redacted]")
        if has_path(name):  # the member is already named in where (redacted when it holds a name)
            hits.append(f"{where}: path: member name")
        if real_email(name):
            hits.append(f"{where}: email: member name")
        if kind == "office":
            if pathlib.PurePosixPath(name).suffix.lower() in TEXT_EXT:  # a text type holding a zip: fail closed
                hits.append(f"{where}: unreadable: [redacted]")
            hits += office_hits(where, text, budget, depth + 1)
            continue
        if kind == "binary":
            src, ok = binary_text_source(text, budget)
            if not ok:
                hits.append(f"{where}: unreadable: a compressed part could not be fully read")
            hits += strings_hits(where, src)
            continue
        if kind == "unreadable":
            hits.append(f"{where}: unreadable: [redacted]")
            hits += strings_hits(where, text)
            continue
        if raw.startswith(b"bplist00"):
            hits += strings_hits(where, raw)
        if not text:
            continue
        # Word splits one run of text over several elements: names, paths and emails are read on the raw XML and
        # with the tags taken out (a two-word name across lines too). Numbers in attributes (sizes, ids) are not
        # shown text and numbers in separate elements (chart values) are separate numbers, so the phone check
        # reads each element's text on its own.
        raw_lines = text.splitlines()
        bare_lines = _tags_to(text, "").splitlines()
        spaced_lines = _tags_to(text, " | ").splitlines()
        secret_lines = set()
        wrapped = set(cross_line_names(text, secret_lines))
        wrapped.update(cross_line_names(_tags_to(text, ""), secret_lines))
        for i, raw in enumerate(raw_lines, 1):
            bare = bare_lines[i - 1] if i <= len(bare_lines) else ""
            spaced = spaced_lines[i - 1] if i <= len(spaced_lines) else raw
            named = i in wrapped or has_name(raw) or has_name(bare)
            secret = named or i in secret_lines or mentions_name(raw) or mentions_name(bare)
            if named:
                hits.append(f"{shown_rel}!{member}:{i}: names: [redacted]")
            for kind, test, rx in (("path", has_path, RE_PATH), ("email", real_email, RE_EMAIL)):
                where = next((t for t in (raw, bare) if test(t)), None)
                if where is None:
                    continue
                view = seen(where)[0]
                m = rx.search(view)
                near = view[max(0, m.start() - 40):m.end() + 40] if m else ""  # XML lines are long: show the match
                hits.append(f"{shown_rel}!{member}:{i}: {kind}: " + ("[redacted]" if secret else " ".join(near.split())))
            if has_phone(spaced):
                hits.append(f"{shown_rel}!{member}:{i}: phone: " + ("[redacted]" if secret else " ".join(bare.split())[:120]))
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--notes", nargs="*", default=None, help="study notes (JSONL file or folder) for the caption check")
    ap.add_argument("--generic", action="store_true", help="skip the video-study checks (reel-code, views, caption)")
    args = ap.parse_args()
    root = pathlib.Path(args.root).resolve()
    if args.notes is not None:
        notes = args.notes if args.notes else [""]  # a bare --notes is a mistake, not a skip
    elif "LVA_NOTES" in os.environ:
        notes = [os.environ["LVA_NOTES"]]  # set but blank is a mistake, not a skip
    else:
        notes = []
    if args.generic and notes:
        print("check_repo: --generic turns the caption check off; drop --notes and LVA_NOTES", file=sys.stderr)
        return 1
    captions, problems = load_captions(notes) if notes else ([], [])
    if problems:
        for msg in problems:
            print(f"check_repo: caption check failed: {msg}", file=sys.stderr)
        return 1
    reel = not args.generic
    hits: list[str] = []
    scanned = 0
    entries = iter_entries(root, hits)
    for entry in entries:
        p, rel = root / entry, entry.as_posix()
        shown_rel = display_path(rel)
        if shown_rel != rel:  # every path, whether or not its contents are read
            hits.append(f"{shown_rel}: names: [redacted]")
        if p.is_symlink():  # never followed: the target is checked as text instead
            try:
                target = os.readlink(p)
            except OSError:
                hits.append(f"{shown_rel}: unreadable: symlink target")
                continue
            if has_name(target):  # a symlink is checked but not counted: only files read count as scanned
                hits.append(f"{shown_rel}: names: [redacted]")
            if RE_PATH.search(target):
                hits.append(f"{shown_rel}: path: symlink target" + (" [redacted]" if has_name(target) else f" {target[:120]}"))
            continue
        if not p.exists():
            continue  # listed by git but deleted from the work tree
        if not p.is_file():
            hits.append(f"{shown_rel}: unreadable: not a regular file")
            continue
        budget = Budget()  # one per top-level file, shared by everything nested in it
        try:
            data = p.read_bytes()
            kind, text = sniff(data, entry.suffix.lower(), budget)
        except OSError:
            data, kind, text = b"", "unreadable", None
        if data.startswith(ZIP_MAGIC):  # a zip (.zip, .epub, a jar) is opened like a nested one, whatever its extension
            if entry.suffix.lower() in TEXT_EXT:  # a text type holding a zip: fail closed, and still read what it holds
                hits.append(f"{shown_rel}: unreadable: [redacted]")
            else:
                scanned += 1
            hits += office_hits(shown_rel, data, budget)
            continue
        if other_archive(data):  # an archive the lint does not open (.tar.gz, .7z): a hit, its strings still read
            kind, text = "unreadable", data
        if kind == "binary":  # a known binary type: not counted as scanned, but its strings are read
            src, ok = binary_text_source(text or b"", budget)
            if not ok:
                hits.append(f"{shown_rel}: unreadable: a compressed part could not be fully read")
            hits += strings_hits(shown_rel, src)
            continue
        if kind == "unreadable":  # fail closed: a hit, never the bytes printed; its strings are read too
            hits.append(f"{shown_rel}: unreadable: [redacted]")
            hits += strings_hits(shown_rel, text or b"")
            continue
        scanned += 1
        if data.startswith(b"bplist00"):  # its raw bytes too: a bytes value that is a known binary is read there
            hits += strings_hits(shown_rel, data)
        suffix = entry.suffix.lower()
        # LICENSE, and a *.license file that really holds a licence text, keep their own punctuation
        style = rel not in STYLE_EXEMPT and not (suffix == ".license" and RE_LICENCE_TEXT.search(text[:4000]))
        norm_lines = []
        secret_lines = set()
        wrapped = set(cross_line_names(text, secret_lines))
        for i, raw in enumerate(text.splitlines(), 1):
            banned = i in wrapped or has_name(raw)
            named = banned or i in secret_lines or mentions_name(raw)
            if named:
                secret_lines.add(i)
            if banned:
                hits.append(f"{shown_rel}:{i}: names: [redacted]")

            def hit(kind, m, named=named, raw=raw, i=i):
                shown = "[redacted]" if named else raw.strip()[:120]
                hits.append(f"{shown_rel}:{i}: {kind}: {shown}")
            if reel:
                for m in RE_CODE.finditer(raw):
                    if looks_like_code(m.group(0)):
                        hit("reel-code", m)
                        break
                if RE_VIEWS.search(raw):
                    hit("views", None)
            if style and has_emdash(raw, suffix in CODE_EXT):
                hit("em-dash", None)
            if has_path(raw):  # paths, emails and phones are read as written and as a reader sees them
                hit("path", None)
            if real_email(raw):
                hit("email", None)
            if has_phone(raw):
                hit("phone", None)
            norm_lines.append((i, " " + " ".join(words(raw)) + " "))
        if style and suffix not in NO_OXFORD_EXT:
            # Oxford commas: prose is hard-wrapped, so join single newlines into spaces (offsets stay
            # the same) and search whole paragraphs. A list can break right before "and" or "or".
            prose = text
            if suffix == ".svg":  # only the text an SVG shows: attributes like font-family hold commas
                # CDATA is shown text: unwrap it (same length) before the markup goes
                prose = re.sub(r"<!\[CDATA\[(.*?)\]\]>", lambda t: " " * 9 + t.group(1) + " " * 3, text, flags=re.S)
                prose = re.sub(r"<[^>]*>", lambda t: re.sub(r"[^\n]", " ", t.group(0)), prose)
            flat = re.sub(r"(?<!\n)\n(?!\n)", " ", prose)
            line_ends = []
            end = 0
            raw_lines = text.splitlines(keepends=True)
            for line in raw_lines:
                end += len(line)
                line_ends.append(end)
            for m in RE_OXFORD.finditer(flat):
                first = bisect.bisect_right(line_ends, m.start()) + 1
                line_no = bisect.bisect_left(line_ends, m.end()) + 1
                # allowed only when the match sits on one line and one allow span on that raw line holds it whole
                if ALLOW and first == line_no and line_no <= len(raw_lines):
                    start = line_ends[line_no - 1] - len(raw_lines[line_no - 1])
                    if _allowed(raw_lines[line_no - 1], None, m.start() - start, m.end() - start):
                        continue
                secret = not secret_lines.isdisjoint(range(first, line_no + 1))
                shown = "[redacted]" if secret or mentions_name(m.group(0)) else m.group(0).strip()[-100:]
                hits.append(f"{shown_rel}:{line_no}: oxford: {shown}")
        if captions and rel != "tools/check_repo.py":
            whole = " " + " ".join(words(text)) + " "
            for c in captions:
                if f" {c} " in whole:
                    ln = next((i for i, nl in norm_lines if f" {c} " in nl), 0)
                    hits.append(f"{shown_rel}:{ln}: caption: matches a study caption ({len(c.split())} words)")
    hits += maker_line_hits(root, entries)
    for h in hits:
        print(h)
    if args.generic:
        cap_note = "generic mode (reel-code, views and caption checks off)"
    else:
        cap_note = f"{len(captions)} caption strings checked" if notes else "caption check SKIPPED (no --notes or LVA_NOTES)"
    print(f"check_repo: {scanned} files scanned, {len(hits)} hits; {cap_note}", file=sys.stderr)
    if scanned == 0:
        print("check_repo: 0 files scanned is a failure (wrong --root, or nothing git lists there)", file=sys.stderr)
        return 1
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
