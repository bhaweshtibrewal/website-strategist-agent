#!/usr/bin/env python3
"""Which pages your rivals have and you do not, from the sitemaps they publish.

    python3 rival_pages.py https://rival-one.example https://rival-two.example https://rival-three.example --mine https://your-site.example
    python3 rival_pages.py saved/rival-one.xml saved/rival-two.xml --mine saved/mine.xml

It uses the network for the addresses you name: robots.txt and the sitemaps of each, at most 30 files per site, with an honest
name. It opens no page. A saved sitemap works too. For each site it sorts the addresses by kind (pricing, comparison, for whom,
integrations, free tools ...), shows with whom they compare themselves and where they added pages in the last 90 days.

The kinds come from words in the address, in English and the common ones of six more languages. What fits none is shown as "other"
with its largest folders: read those. It does not see: pages that are not in a sitemap, what is written on them or whether they work.
Exit 0: at least two rivals were read. Exit 2: fewer, so there is nothing to compare.
"""
import argparse
import collections
import datetime
import gzip
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = "rival-pages/1.0 (reads public sitemaps)"
FILES, PAGES = 30, 60000
KINDS = [
    ("comparison", r"vs|versus|compare|comparisons?|alternatives?|alternativen?|vergleich|comparatif|comparativa|confronto|vergelijken", r".-(vs|versus)-.|.-alternatives?$|^alternatives?-to-."),
    ("pricing", r"pricing|prices?|plans|preise|tarife|tarifs?|prix|precios|prezzi|precos|prijzen", None),
    ("integrations", r"integrations?|integrationen|integraciones|integrazioni|apps?|app-store|marketplace|connectors?|add-?ons", None),
    ("free tools and templates", r"templates?|vorlagen|modeles|plantillas|modelli|tools?|free-tools|calculators?|generators?|rechner|checklists?", r"-(calculator|generator|template|checklist|rechner)$"),
    ("for whom", r"for|solutions?|loesungen|industries|industry|use-?cases?|branchen|secteurs|soluciones|soluzioni|solucoes|oplossingen|who-its-for|teams", r"^for-"),
    ("customers", r"customers?|case-stud(y|ies)|stories|customer-stories|kunden|referenzen|clients?|clientes|clienti|testimonials|reviews", None),
    ("features", r"features?|products?|platform|funktionen|produkte?|fonctionnalites|funciones|funzionalita|how-it-works", None),
    ("help and docs", r"docs?|documentation|help|help-?center|support|guides?|kb|academy|learn|tutorials?|hilfe|aide|ayuda|faq|api|developers?", None),
    ("news and articles", r"blog|news|articles?|resources|insights|magazin|magazine|aktuelles|actualites|noticias|podcast|webinars?|events?|ebooks?|glossary|glossar", None),
    ("what is new", r"changelog|releases?|release-notes|whats-new|updates|roadmap", None),
    ("safety and trust", r"security|trust|trust-center|compliance|status|sicherheit|gdpr|dsgvo", None),
    ("company and legal", r"about|about-us|careers?|jobs|company|contact|press|team|legal|terms|privacy|imprint|impressum|datenschutz|agb|cookies?|kontakt|ueber-uns", None),
]
WANT = [k for k, _, _ in KINDS if k not in ("company and legal",)]
LANGUAGE = re.compile(r"(en|de|fr|es|it|pt|nl|pl|sv|da|no|nb|fi|cs|sk|hu|ro|bg|el|tr|ru|uk|ar|he|hi|bn|id|ms|th|vi|ja|ko|zh|ca|hr|sr|sl|lt|lv|et)"
                      r"([-_][a-z]{2,4})?$", re.I)  # not every two letters: /vs/ is no language


class Unread(ValueError):
    pass


def fetch(url):
    ask = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(ask, timeout=20) as answer:
            raw = answer.read(60_000_000)
    except urllib.error.HTTPError as err:
        raise Unread(f"answers {err.code}") from None
    except (OSError, ValueError) as err:
        raise Unread(f"not reached ({type(err).__name__})") from None
    if raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError):
            raise Unread("a damaged gzip file") from None
    return raw


def parse(raw):
    """(addresses of further sitemaps, [(page, day or None)])"""
    if b"<!ENTITY" in raw[:5000]:
        raise Unread("a file with entities, not read for safety")
    try:
        root = ET.fromstring(raw.strip())
    except ET.ParseError:
        raise Unread("not a sitemap (no valid XML)") from None
    more, pages = [], []
    for entry in root:
        loc = day = None
        for el in entry:
            tag = el.tag.rsplit("}", 1)[-1].lower()
            if tag == "loc" and el.text:
                loc = el.text.strip()
            elif tag == "lastmod" and el.text:
                day = el.text.strip()[:10]
        if loc:
            (more if root.tag.lower().endswith("sitemapindex") else pages).append(loc if root.tag.lower().endswith("sitemapindex") else (loc, day))
    return more, pages


def site(where):
    """(name, [(page, day)], notes)"""
    if not re.match(r"https?://", where, re.I):
        try:
            with open(where, "rb") as handle:
                more, pages = parse(handle.read())
        except OSError as err:
            raise Unread(type(err).__name__) from None
        if more and not pages:
            raise Unread("this is a list of sitemaps. Save the ones it names")
        return urllib.parse.urlsplit(pages[0][0]).netloc.removeprefix("www.") if pages else where, pages, []
    parts = urllib.parse.urlsplit(where)
    base, notes, queue = f"{parts.scheme}://{parts.netloc}", [], []
    try:
        robots = fetch(base + "/robots.txt").decode("utf-8", "replace")
        queue = [urllib.parse.urljoin(base, m.strip()) for m in re.findall(r"(?im)^\s*sitemap\s*:\s*(\S+)", robots)]
    except Unread:
        pass
    queue, seen, pages, wrong = queue or [base + "/sitemap.xml"], set(), [], []
    while queue and len(seen) < FILES and len(pages) < PAGES:
        one = queue.pop(0)
        if one in seen:
            continue
        seen.add(one)
        try:
            more, found = parse(fetch(one))
        except Unread as err:
            wrong.append(str(err))
            continue
        queue += more
        pages += found
    if wrong:
        notes.append(f"{len(wrong)} sitemap file(s) not read: {wrong[0]}")
    if queue:
        notes.append(f"{len(queue)} more sitemap file(s) left out, the limit is {FILES}")
    if not pages:
        raise Unread(notes[0] if notes else "its sitemap names no page")
    return parts.netloc.removeprefix("www."), pages, notes


def kind(path):
    bits = [urllib.parse.unquote(b).lower() for b in path.split("/") if b]
    if not bits:
        return "home"
    for bit in bits[:-1] or bits:  # the folder decides, the last part only when nothing else fits
        for name, words, _ in KINDS:
            if re.fullmatch(words, bit):
                return name
    for name, words, inside in KINDS:
        if re.fullmatch(words, bits[-1]) or (inside and re.search(inside, bits[-1])):
            return name
    return "other"


def sort(pages, now):
    """Counts per kind without translations, the comparison names, other folders and what is new."""
    seen, by, against, other, days = set(), collections.Counter(), [], collections.Counter(), []
    copies = 0
    for url, day in pages:
        bits = [b for b in urllib.parse.urlsplit(url).path.split("/") if b]
        host = urllib.parse.urlsplit(url).netloc.split(".")[0]
        if bits and LANGUAGE.fullmatch(bits[0]):
            bits = bits[1:]
        path = "/".join(([host] if host in ("docs", "help", "support", "blog", "developers", "status", "trust") else []) + bits).lower()
        if path in seen:
            copies += 1
            continue
        seen.add(path)
        k = kind(path)
        by[k] += 1
        if k == "comparison" and len(bits) > 0 and not re.fullmatch(KINDS[0][1], bits[-1].lower()):
            against.append(re.sub(r"\.html?$", "", bits[-1]))
        if k == "other":
            other[bits[0]] += 1
        try:
            days.append((datetime.date.fromisoformat(day or ""), k))
        except ValueError:
            pass
    fresh = collections.Counter(k for d, k in days if 0 <= (now - d).days <= 90)
    if len({d for d, _ in days}) < 3 or sum(fresh.values()) > 0.8 * len(seen):
        fresh = None  # every page carries the day of the last build
    return {"by": by, "against": against, "other": other, "fresh": fresh, "pages": len(seen), "copies": copies}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rivals", nargs="+")
    ap.add_argument("--mine")
    ap.add_argument("--date", help="count the 90 days back from this day (default today)")
    args = ap.parse_args(argv)
    try:
        now = datetime.date.fromisoformat(args.date) if args.date else datetime.date.today()
    except ValueError:
        print("rival_pages: --date must look like 2027-01-31", file=sys.stderr)
        return 2
    read, mine = [], None
    for where in args.rivals + ([args.mine] if args.mine else []):
        own = where is args.mine
        try:
            name, pages, notes = site(where)
        except Unread as err:
            print(f"NOT READ  {where}: {err}")
            continue
        got = sort(pages, now)
        print(f"{'you' if own else 'rival'}  {name}: {got['pages']} pages" + (f", {got['copies']} translations or doubles left out" if got["copies"] else "") + "".join(f". NOTE: {n}" for n in notes))
        if own:
            mine = got
        else:
            read.append((name, got))
    if len(read) < 2:
        print("rival_pages: fewer than two rivals were read, so there is nothing to compare", file=sys.stderr)
        return 2
    names = [n[:16] for n, _ in read] + (["YOU"] if mine else [])
    sites = [g for _, g in read] + ([mine] if mine else [])
    print("\n" + " " * 26 + "".join(f"{n:>18}" for n in names))
    for k in WANT + ["other"]:
        if any(g["by"][k] for g in sites):
            print(f"{k:<26}" + "".join(f"{g['by'][k] or '-':>18}" for g in sites))
    print("\nWith whom they compare themselves:")
    for n, g in read:
        print(f"  {n}: {', '.join(g['against'][:8]) or 'no such page found'}" + (f" and {len(g['against']) - 8} more" if len(g["against"]) > 8 else ""))
    print("\nWhere they added or changed pages in 90 days (by their own dates):")
    for n, g in read:
        print(f"  {n}: " + ("their dates say nothing" if g["fresh"] is None else ", ".join(f"{k} {c}" for k, c in g["fresh"].most_common(4)) or "nothing"))
    for n, g in read:
        if g["by"]["other"]:
            print(f"  look yourself, {n}: " + ", ".join(f"/{f} {c}" for f, c in g["other"].most_common(4)))
    if mine:
        gap = [(sum(g["by"][k] > 0 for _, g in read), k, sorted(g["by"][k] for _, g in read if g["by"][k])) for k in WANT if not mine["by"][k]]
        gap = [x for x in sorted(gap, key=lambda x: (-x[0], x[2][:1])) if x[0] * 2 > len(read)]
        print("\nMost of them have it and your sitemap does not:" + ("" if gap else " nothing"))
        for n, k, counts in gap:
            print(f"  {k}: {n} of {len(read)}, the smallest has {counts[0]} page(s)")
        nobody = [k for k in WANT if mine["by"][k] and not any(g["by"][k] for _, g in read)]
        if nobody:
            print("Only you have: " + ", ".join(nobody))
    print(f"\n{len(read)} of {len(args.rivals)} rivals read" + ("" if mine or not args.mine else ", YOUR SITE WAS NOT READ") + ". A gap is a question, not an order: a page they have may bring them nothing.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
