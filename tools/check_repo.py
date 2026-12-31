#!/usr/bin/env python3
"""Lint this repo for leaks and house-style breaks. Exits 1 on any hit.

Usage:
    python3 tools/check_repo.py [--root .] [--notes NOTES ...] [--generic]

Checks every text file in the repo (skips .git, node_modules, out, build output):

  names       private words that must never appear. They are never stored in this repo:
              point CHECK_BANNED_WORDS at a local text file with one word per line
              (# starts a comment). The check refuses to run without it or with an
              empty list. A names hit prints only file:line and [redacted], and any
              other hit on such a line is redacted too. CHECK_ALLOW_PATTERNS may point
              at a local file of regexes (one per line): a name inside a span they
              match is allowed. Set but missing, empty or invalid stops the run.
  unreadable  a file that cannot be read or is not UTF-8 (the check fails closed)
  reel-code   11-character post codes that start with D and look like ids (off with --generic)
  views       view, like or play counts (off with --generic)
  em-dash     the em dash character
  oxford      a comma before the final "and" or "or" in a list of three or more
  path        local machine paths (home folders)
  email       email addresses
  phone       phone numbers (10 or more digits)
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

LICENSE is excluded from the em-dash and oxford checks: it is the verbatim Apache
2.0 text and must not be edited.

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys

# The check fails closed: no file, an unreadable file or a file with no words stops the run, because an
# empty list would otherwise match every line or nothing at all.
_BANNED = os.environ.get("CHECK_BANNED_WORDS")
if not _BANNED or not os.path.isfile(_BANNED):
    sys.exit("check_repo: set CHECK_BANNED_WORDS to a local file of banned words (one per line)")
try:
    with open(_BANNED, encoding="utf-8") as _fh:
        NAMES = [w.strip() for w in _fh if w.strip() and not w.lstrip().startswith("#")]
except (OSError, UnicodeDecodeError):
    sys.exit("check_repo: the CHECK_BANNED_WORDS file could not be read as UTF-8 text")
if not NAMES:
    sys.exit("check_repo: the CHECK_BANNED_WORDS file has no words (blank lines and # comments do not count)")

# Optional allowlist. CHECK_ALLOW_PATTERNS names a local file of regular expressions, one per line (# starts a
# comment). A names hit that sits wholly inside a span one of them matches does not count: the spans are blanked
# and the names check runs again on what is left, so another word on the same line is still caught. It fails
# closed like the word list: set but missing, unreadable, empty or holding a bad pattern stops the run. The
# patterns are never printed.
ALLOW: list = []
_ALLOW = os.environ.get("CHECK_ALLOW_PATTERNS")
if _ALLOW is not None:
    if not _ALLOW or not os.path.isfile(_ALLOW):
        sys.exit("check_repo: CHECK_ALLOW_PATTERNS is set but is not a readable file")
    try:
        with open(_ALLOW, encoding="utf-8") as _fh:
            _PATS = [p.rstrip("\n") for p in _fh if p.strip() and not p.lstrip().startswith("#")]
    except (OSError, UnicodeDecodeError):
        sys.exit("check_repo: the CHECK_ALLOW_PATTERNS file could not be read as UTF-8 text")
    if not _PATS:
        sys.exit("check_repo: the CHECK_ALLOW_PATTERNS file has no patterns (blank lines and # comments do not count)")
    try:
        ALLOW = [re.compile(p) for p in _PATS]
    except re.error:
        sys.exit("check_repo: the CHECK_ALLOW_PATTERNS file has a line that is not a valid regular expression")


def unallowed(line: str) -> str:
    """The line with every allowlisted span blanked out, so only names outside those spans count."""
    if not ALLOW:
        return line
    chars = list(line)
    for pat in ALLOW:
        for m in pat.finditer(line):
            chars[m.start():m.end()] = " " * (m.end() - m.start())
    return "".join(chars)

SKIP_DIRS = {".git", "node_modules", "out", "dist", "build", "__pycache__", ".venv"}
TEXT_EXT = {".md", ".py", ".json", ".jsonl", ".txt", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".yml", ".yaml", ".toml", ".html", ".css", ""}
STYLE_EXEMPT = {"LICENSE"}

RE_NAMES = re.compile("|".join(re.escape(n) for n in NAMES), re.I)
RE_CODE = re.compile(r"(?<![A-Za-z0-9_-])D[A-Za-z0-9_-]{10}(?![A-Za-z0-9_-])")
RE_VIEWS = re.compile(r"\b\d[\d.,]*\s?[KkMm]?\+?\s+(views|likes|plays|followers)\b|\b(views|likes|plays)\s*[:=]\s*\d", re.I)
RE_EMDASH = re.compile(chr(0x2014))
RE_OXFORD = re.compile(r"[^,.;:!?()\n|]+,[^,.;:!?()\n|]+,\s+(and|or)\s", re.I)
RE_PATH = re.compile("/" + "Users" + "/|/" + "home" + r"/[a-z]|[A-Z]:\\\\" + "Users")
RE_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
RE_PHONE = re.compile(r"(?<![\w.#/:-])\+?\d[\d ()-]{8,}\d(?![\w.])")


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


def iter_files(root: pathlib.Path):
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for fn in fns:
            p = pathlib.Path(dp) / fn
            if p.suffix.lower() in TEXT_EXT and fn != "package-lock.json":
                yield p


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


def maker_line_hits(root: pathlib.Path) -> list[str]:
    """No instruction promotes anybody. A repo with no skills/<name>/SKILL.md (the hub) has nothing to check."""
    skills = sorted(root.glob("skills/*/SKILL.md"))
    if not skills:
        return []
    hits = []
    for p in [*skills, root / "AGENTS.md"]:
        rel = p.relative_to(root).as_posix()
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            hits.append(f"{rel}: maker-line: missing or unreadable")
            continue
        if p in skills and not MAKER_FACT.fullmatch((text.strip().splitlines() or [""])[-1].strip()):
            hits.append(f"{rel}: maker-line: the last line is not the plain fact of who made it")
        if any(r.search(" ".join(text.split())) for r in RE_PROMOTE) or RE_PROFILE.search(text):
            hits.append(f"{rel}: maker-line: an instruction promotes somebody")
    for p in iter_files(root):
        rel = p.relative_to(root)
        inside = rel.parts[2:-1] if rel.parts[0] == "skills" else rel.parts[:-1]
        if not MAKER_FREE_DIRS.intersection(inside[:1]):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # reported as unreadable by the main scan
        hits += [f"{rel.as_posix()}:{i}: maker-line: credit inside a file" for i, t in enumerate(text.splitlines(), 1) if RE_MAKER_CREDIT.search(t)]
        if any(r.search(" ".join(text.split())) for r in RE_PROMOTE):
            hits.append(f"{rel.as_posix()}: maker-line: an instruction promotes somebody")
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
    for p in iter_files(root):
        rel = p.relative_to(root).as_posix()
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            hits.append(f"{rel}: unreadable: [redacted]")  # fail closed, never print the bytes
            continue
        scanned += 1
        style = rel not in STYLE_EXEMPT
        norm_lines = []
        for i, line in enumerate(text.splitlines(), 1):
            named = RE_NAMES.search(unallowed(line)) is not None

            def hit(kind, m, named=named, line=line, i=i):
                shown = "[redacted]" if named else line.strip()[:120]
                hits.append(f"{rel}:{i}: {kind}: {shown}")
            if named:
                hit("names", None)
            if reel:
                for m in RE_CODE.finditer(line):
                    if looks_like_code(m.group(0)):
                        hit("reel-code", m)
                        break
                if RE_VIEWS.search(line):
                    hit("views", None)
            if style and RE_EMDASH.search(line):
                hit("em-dash", None)
            if RE_PATH.search(line):
                hit("path", None)
            if RE_EMAIL.search(line):
                hit("email", None)
            for m in RE_PHONE.finditer(line):
                if len(re.sub(r"\D", "", m.group(0))) >= 10:
                    hit("phone", m)
                    break
            norm_lines.append((i, " " + " ".join(words(line)) + " "))
        if style:
            # Oxford commas: prose is hard-wrapped, so join single newlines into spaces (offsets stay
            # the same) and search whole paragraphs. A list can break right before "and" or "or".
            flat = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
            for m in RE_OXFORD.finditer(flat):
                line_no = text.count("\n", 0, m.end() - 1) + 1
                shown = "[redacted]" if RE_NAMES.search(m.group(0)) else m.group(0).strip()[-100:]
                hits.append(f"{rel}:{line_no}: oxford: {shown}")
        if captions and rel != "tools/check_repo.py":
            whole = " " + " ".join(words(text)) + " "
            for c in captions:
                if f" {c} " in whole:
                    ln = next((i for i, nl in norm_lines if f" {c} " in nl), 0)
                    hits.append(f"{rel}:{ln}: caption: matches a study caption ({len(c.split())} words)")
    hits += maker_line_hits(root)
    for h in hits:
        print(h)
    if args.generic:
        cap_note = "generic mode (reel-code, views and caption checks off)"
    else:
        cap_note = f"{len(captions)} caption strings checked" if notes else "caption check SKIPPED (no --notes or LVA_NOTES)"
    print(f"check_repo: {scanned} files scanned, {len(hits)} hits; {cap_note}", file=sys.stderr)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
