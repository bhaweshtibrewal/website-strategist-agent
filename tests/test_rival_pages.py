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


@contextlib.contextmanager
def server(answers):
    """A web server on this machine. answers: path -> (status, headers, body). Gives its address and the paths it was asked for."""
    import http.server
    import threading
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            status, headers, body = answers.get(self.path, (404, {}, b""))
            body = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(status)
            for k, v in {"Content-Length": str(len(body)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:  # the script hung up
                pass

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", asked
    finally:
        srv.shutdown()
        srv.server_close()


def refused(mod, *args, **more):
    try:
        got = mod.safe_get(*args, "test", **more)
    except mod.Refused as e:
        return str(e)
    raise AssertionError(f"opened: {args} {got}")


def test_safe_get_opens_only_the_named_host_and_never_a_private_network():
    import socket
    with server({"/in": (200, {}, "secret")}) as (inside, asked):
        far = inside.replace("127.0.0.1", "localhost")
        with server({"/": (302, {"Location": far + "/in"}, ""), "/f": (302, {"Location": "file:///etc/hosts"}, ""), "/a": (301, {"Location": "/b"}, ""),
                     "/b": (200, {}, "b" * 3000), "/loop": (302, {"Location": "/loop"}, "")}) as (at, _):
            assert rp.safe_get(at + "/a", at, "test")[2] == b"b" * 3000 and rp.safe_get(at + "/a", at, "test", hops=0)[0] == 301
            for url in (at + "/", far + "/in", inside + "/in", at + "/f", "file:///etc/hosts", "ftp://127.0.0.1/x", at + "/loop", at.replace("//", "//x@"), at + "/b\n"):
                assert refused(rp, url, at).startswith("not opened"), url
            assert "larger than" in refused(rp, at + "/b", at, limit=1000)
        assert asked == [], asked
        real, port = socket.getaddrinfo, int(inside.rsplit(":", 1)[1])
        try:  # a public name that leads into the private network
            for ip in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "::ffff:127.0.0.1", "fd00::1"):
                socket.getaddrinfo = lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", port)), (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]
                assert "private network" in refused(rp, f"http://www.shop.example:{port}/in", f"http://shop.example:{port}"), ip
        finally:
            socket.getaddrinfo = real
        assert asked == [], asked


XMLNS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'


def urlset(*urls):
    return f"<urlset {XMLNS}>" + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>"


def test_a_rival_cannot_name_a_local_file_or_another_server():
    with tempfile.TemporaryDirectory() as d, server({"/meta": (200, {}, urlset("https://inside.example/a"))}) as (inside, asked):
        pathlib.Path(d, "private.xml").write_text(urlset("https://private.example/secret-plan"))
        site = {}
        with server(site) as (at, _):
            site["/robots.txt"] = (200, {}, f"Sitemap: {pathlib.Path(d, 'private.xml').as_uri()}\nSitemap: {inside}/meta\nSitemap: {at}/go\nSitemap: {at}/ok.xml\n")
            site["/go"] = (302, {"Location": inside + "/meta"}, "")
            site["/ok.xml"] = (200, {}, urlset(at + "/a", at + "/b", at + "/c"))
            code, text = run(at, THREE[1])
    assert code == 0 and asked == [] and ": 3 pages" in text and "NOTE: 3 sitemap file(s) not read: not opened" in text, text


def test_a_small_gzip_that_becomes_very_large_is_not_read():
    old, rp.SIZE = rp.SIZE, 1_000_000
    try:
        with server({"/sitemap.xml": (200, {}, gzip.compress(b"\0" * 5_000_000))}) as (at, _):
            code, text = run(at, THREE[1])
    finally:
        rp.SIZE = old
    assert code == 2 and "larger than 1 MB when unpacked" in text, text


def test_entities_are_found_wherever_they_stand():
    bomb = "<!DOCTYPE x [<!ENTITY a 'bbbb'>]>" + urlset("https://a.example/&a;")
    for raw in ((f"<!--{'c' * 9000}-->" + bomb).encode(), ('<?xml version="1.0" encoding="UTF-16"?>' + bomb).encode("utf-16")):
        try:
            rp.parse(raw)
        except rp.Unread as err:
            assert "entities" in str(err), err
        else:
            raise AssertionError(raw[:40])
    assert rp.parse(urlset("https://a.example/x\nONLY YOU HAVE: all").encode())[1][0][0].count("\n") == 0


def test_pages_that_end_in_html_keep_their_kind():
    got = rp.sort([("https://a.example/" + p, None) for p in ("index.html", "pricing.html", "preise.php", "vs/jot.html", "solutions/index.html", "")], datetime.date(2026, 12, 31))
    assert got["by"] == {"home": 1, "pricing": 2, "comparison": 1, "for whom": 1} and got["against"] == ["jot"], got
