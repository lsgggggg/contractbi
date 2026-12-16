#!/usr/bin/env python3
"""Check service readiness, its real HTML and each referenced JS/CSS asset."""
import argparse
from html.parser import HTMLParser
import json
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler


class EntryPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = set()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "script":
            ref = fields.get("src")
        elif tag == "link" and fields.get("rel") in {"stylesheet", "modulepreload"}:
            ref = fields.get("href")
        else:
            return
        parsed = urlsplit(ref or "")
        if parsed.path.startswith("/assets/") and not parsed.netloc and not parsed.scheme:
            self.assets.add(ref)


def verify(url):
    opener = build_opener(ProxyHandler({}))
    with opener.open(url + "/health/ready", timeout=5) as response:
        assert response.status == 200
        health = json.load(response)
        assert health["status"] == "ready", health
    with opener.open(url + "/", timeout=5) as response:
        assert response.status == 200
        assert response.headers.get_content_type() == "text/html"
        html = response.read().decode()
    parser = EntryPage()
    parser.feed(html)
    assert "<title>ContractBI</title>" in html
    assert any(urlsplit(ref).path.endswith(".js") for ref in parser.assets)
    assert any(urlsplit(ref).path.endswith(".css") for ref in parser.assets)
    print("GET /health/ready 200 ready")
    print(f"GET / 200 text/html ({len(html.encode())} bytes)")
    for ref in sorted(parser.assets):
        with opener.open(url + ref, timeout=5) as response:
            assert response.status == 200 and response.read(1)
            print(f"GET {ref} 200 {response.headers.get_content_type()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    verify(parser.parse_args().url.rstrip("/"))
