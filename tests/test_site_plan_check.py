"""Tests for scripts/site_plan_check.py. Plain asserts, standard library only."""
import copy
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "website-strategist-agent" / "scripts" / "site_plan_check.py"
_spec = importlib.util.spec_from_file_location("site_plan_check", SCRIPT)
spc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spc)

GOOD = {
    "site": "Notewell",
    "menu": ["Product", "How it works", "Compare", "Pricing", "Docs"],
    "rivals": ["Jotbox"],
    "avoid_words": ["second brain"],
    "pages": [
        {
            "slug": "/", "type": "home", "job": "Say what it is and start a trial",
            "audience": "Students who record lectures",
            "hero": {"headline": "Lecture notes that write themselves",
                     "subline": "A note app for students that turns a recording into a study sheet.",
                     "button": "Try it on a sample lecture"},
            "sections": ["hero", "problem", "how it works", "three wins", "proof", "faq"],
            "first_screen_concepts": ["recording", "study sheet"],
            "creative_device": "a live sample lecture that becomes a sheet",
            "next_step": "Try it on a sample lecture",
        },
        {"slug": "/pricing", "type": "pricing", "job": "Pick a plan", "audience": "Students ready to pay",
         "words": "Team plan in beta.", "next_step": "Start free"},
        {
            "slug": "/vs/jotbox", "type": "compare", "job": "Help a buyer choose", "audience": "Students comparing",
            "title": "Notewell vs Jotbox - Which note app fits your lecture notes? | An in-depth comparison",
            "next_step": "Try it on a sample lecture",
            "cells": [
                {"row": "Offline mode", "us": "Yes", "them": "Partly",
                 "source": "https://example.com/jotbox/features", "read": "2026-03-02"},
                {"row": "Exam mode", "us": "Coming", "them": "Not stated"},
            ],
        },
    ],
}


def rules(plan):
    return [f["rule"] for f in spc.check_plan(plan)]


def test_good_plan_has_no_findings():
    assert spc.check_plan(GOOD) == []


def test_menu_too_long():
    p = copy.deepcopy(GOOD)
    p["menu"] = [f"Item {i}" for i in range(9)]
    assert "menu-size" in rules(p)


def test_long_headline_and_vague_button():
    p = copy.deepcopy(GOOD)
    p["pages"][0]["hero"]["headline"] = "The smart way for every student to take lecture notes faster today"
    p["pages"][0]["hero"]["button"] = "Learn more"
    r = rules(p)
    assert "hero-headline" in r and "hero-button" in r


def test_homepage_sections_concepts_and_device():
    p = copy.deepcopy(GOOD)
    home = p["pages"][0]
    home["sections"] = ["hero", "faq"]
    home["first_screen_concepts"] = ["a", "b", "c", "d"]
    home["creative_device"] = ""
    r = rules(p)
    assert {"home-sections", "first-screen-concepts", "creative-device"} <= set(r)


def test_next_step_must_be_exactly_one():
    p = copy.deepcopy(GOOD)
    p["pages"][1]["next_step"] = ["Start free", "Book a call"]
    assert "one-next-step" in rules(p)


def test_status_word_only_on_pricing():
    p = copy.deepcopy(GOOD)
    p["pages"][0]["hero"]["subline"] = "Exam mode is coming soon for every student."
    r = rules(p)
    assert r.count("status-word") == 1  # pricing page "beta" is allowed


def test_rival_and_avoid_words_outside_compare():
    p = copy.deepcopy(GOOD)
    p["pages"][0]["words"] = "Faster than Jotbox. Your second brain. The best notes."
    r = rules(p)
    assert "rival-outside-compare" in r
    assert r.count("avoid-word") == 2


def test_compare_title_and_cells():
    p = copy.deepcopy(GOOD)
    cmp_page = p["pages"][2]
    cmp_page["title"] = "Notewell vs Jotbox - Choose the best note app"
    cmp_page["slug"] = "/compare/jotbox"
    cmp_page["cells"][0]["source"] = ""
    cmp_page["cells"][0]["read"] = "March"
    cmp_page["cells"][1]["them"] = "Maybe"
    r = rules(p)
    assert {"compare-title", "compare-slug", "cell-source", "cell-date", "cell-value"} <= set(r)


def test_duplicate_slug():
    p = copy.deepcopy(GOOD)
    p["pages"][1]["slug"] = "/"
    assert "duplicate-slug" in rules(p)


def test_cli_exit_codes():
    with tempfile.TemporaryDirectory() as d:
        good = pathlib.Path(d) / "good.json"
        good.write_text(json.dumps(GOOD), encoding="utf-8")
        bad = pathlib.Path(d) / "bad.json"
        p = copy.deepcopy(GOOD)
        p["menu"] = []
        bad.write_text(json.dumps(p), encoding="utf-8")
        broken = pathlib.Path(d) / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        run = lambda f: subprocess.run([sys.executable, "-I", str(SCRIPT), str(f)], capture_output=True, text=True)
        assert run(good).returncode == 0
        assert run(bad).returncode == 1
        assert run(broken).returncode == 2
        out = subprocess.run([sys.executable, "-I", str(SCRIPT), str(bad), "--json"], capture_output=True, text=True)
        assert json.loads(out.stdout)["count"] >= 1


def test_words_are_counted_in_any_script():
    p = copy.deepcopy(GOOD)
    hero = p["pages"][0]["hero"]
    for fine in ("Don’t type notes, let the lecture write them", "Notizen für Übungen schreiben sich für Schüler von selbst"):
        hero["headline"] = fine
        assert rules(p) == [], (fine, spc.check_plan(p))
    hero["headline"] = "आज ही अपने नोट्स बनाना शुरू करें और हर दिन समय बचाएं"
    assert rules(p) == ["hero-headline"]


def test_a_sign_or_a_curly_mark_hides_no_word():
    p = copy.deepcopy(GOOD)
    p["pages"][0]["words"] = "The world’s first app."
    assert rules(p) == ["avoid-word"]
    del p["pages"][0]["words"]
    for button in ("Learn more →", "Learn More.", "Read more »"):
        p["pages"][0]["hero"]["button"] = button
        assert rules(p) == ["hero-button"], button
