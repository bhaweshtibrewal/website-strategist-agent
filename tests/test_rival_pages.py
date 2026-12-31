"""rival_pages.py on the invented sitemaps, on hard inputs and on a local server."""
import contextlib
import datetime
import gzip
import http.server
import importlib.util
import io
import pathlib
import tempfile
import threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAPS = ROOT / "examples/sitemaps"
spec = importlib.util.spec_from_file_location("rival_pages", ROOT / "skills/website-strategist-agent/scripts/rival_pages.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)
THREE = [MAPS / "classkit.xml", MAPS / "gymdesk-pro.xml", MAPS / "rosterly.xml"]


def run(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = rp.main([str(a) for a in args])
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue()


def test_example():
    code, text = run(*THREE, "--mine", MAPS / "mine.xml", "--date", "2026-12-31")
    assert code == 0 and "3 of 3 rivals read" in text
    for words in ("pricing: 3 of 3", "comparison: 3 of 3", "for whom: 3 of 3", "1 translations or doubles left out", "rosterly.example: classkit-alternative"):
        assert words in text, (words, text)
    assert "integrations: 1 of 3" not in text  # one of three is no pattern


def test_kinds():
    for path, want in (("pricing", "pricing"), ("vs/a", "comparison"), ("acme-vs-other", "comparison"), ("other-alternative", "comparison"),
                       ("routing-for-alternative-medicine", "other"), ("some-user-vs", "other"), ("blog/pricing", "news and articles"), ("", "home"),
                       ("loan-calculator", "free tools and templates"), ("preise", "pricing"), ("docs/api/vs", "help and docs")):
        assert rp.kind(path) == want, (path, rp.kind(path))


def test_same_date_everywhere_says_nothing():
    pages = [(f"https://a.example/blog/{n}", "2026-12-30") for n in range(9)]
    assert rp.sort(pages, datetime.date(2026, 12, 31))["fresh"] is None


def test_fewer_than_two_rivals_is_not_a_result():
    with tempfile.TemporaryDirectory() as d:
        bad = {"empty.xml": b"", "page.xml": b"<html><p>no</html>", "index.xml": b"<sitemapindex><sitemap><loc>https://a.example/s.xml</loc></sitemap></sitemapindex>",
               "bomb.xml": b"<!DOCTYPE x [<!ENTITY a 'b'>]><urlset></urlset>"}
        for name, body in bad.items():
            pathlib.Path(d, name).write_bytes(body)
            code, text = run(THREE[0], pathlib.Path(d, name))
            assert code == 2 and "NOT READ" in text, (name, text)
        code, text = run(*THREE, "--mine", pathlib.Path(d, "gone.xml"))
        assert code == 0 and "YOUR SITE WAS NOT READ" in text and "does not:" not in text


def test_index_gzip_and_a_broken_child_over_http():
    leaf = (MAPS / "classkit.xml").read_bytes()

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            base = f"http://127.0.0.1:{self.server.server_port}"
            files = {"/robots.txt": f"User-agent: *\nSitemap: {base}/index.xml\n".encode(), "/leaf.xml.gz": gzip.compress(leaf),
                     "/index.xml": f"<sitemapindex><sitemap><loc>{base}/leaf.xml.gz</loc></sitemap><sitemap><loc>{base}/gone.xml</loc></sitemap></sitemapindex>".encode()}
            body = files.get(self.path)
            self.send_response(200 if body else 404)
            self.send_header("Content-Length", str(len(body or b"")))
            self.end_headers()
            self.wfile.write(body or b"")

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        code, text = run(f"http://127.0.0.1:{server.server_port}", THREE[1])
    finally:
        server.shutdown()
        server.server_close()
    assert code == 0 and "13 pages" in text and "NOTE: 1 sitemap file(s) not read: answers 404" in text, text
