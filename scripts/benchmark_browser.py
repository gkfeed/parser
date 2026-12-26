"""Time fresh Selenium sessions against two running WebDriver servers."""

import argparse
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from statistics import median, quantiles
from threading import Thread
from time import perf_counter

from bs4 import BeautifulSoup
from selenium import webdriver

from app.configs.selenium import _get_chrome_options, _remote_config

CHROMIUM = "http://127.0.0.1:19515"
HLTV = "https://www.hltv.org/team/7020/spirit"
PAGE = b"""<!doctype html><main></main><script>
const list = document.querySelector('main');
for (let i = 0; i < 500; i++) {
    const item = document.createElement('article');
    item.textContent = 'Item ' + i;
    list.appendChild(item);
}
</script>"""


class PageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, format, *args):
        pass


def measure(endpoint: str, token: str, url: str) -> float:
    options = webdriver.ChromeOptions()
    if endpoint == CHROMIUM:
        options = _get_chrome_options()
        options.add_argument("--headless")
    config = _remote_config(endpoint, token)
    start = perf_counter()
    with webdriver.Remote(endpoint, options=options, client_config=config) as driver:
        driver.get(url)
        html = driver.page_source
    elapsed = perf_counter() - start
    if url == HLTV:
        soup = BeautifulSoup(html, "html.parser")
        if not any(
            tag.get_text(strip=True).startswith("Upcoming matches for")
            for tag in soup.select("h2.standard-headline")
        ):
            raise ValueError(f"Missing HLTV schedule heading from {endpoint}")
    elif html.count("<article>") != 500 or "<article>Item 499</article>" not in html:
        raise ValueError(f"Incomplete DOM from {endpoint}")
    return elapsed * 1000


def benchmark(url: str, rounds: int) -> None:
    servers = [
        ("Chromium", CHROMIUM, ""),
        ("Blood", "http://127.0.0.1:19222", os.getenv("BLOOD_BROWSER_TOKEN", "")),
    ]
    timings: dict[str, list[float]] = {name: [] for name, _, _ in servers}
    for name, endpoint, token in servers:
        measure(endpoint, token, url)
    for _ in range(rounds):
        servers.reverse()
        for name, endpoint, token in servers:
            timings[name].append(measure(endpoint, token, url))
    for name, times in timings.items():
        p95 = quantiles(times, n=100, method="inclusive")[94]
        print(f"{name} n={len(times)} median={median(times):.1f} ms p95={p95:.1f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hltv", action="store_true", help="Load the live Spirit team page"
    )
    if parser.parse_args().hltv:
        benchmark(HLTV, 6)
        return

    with HTTPServer(("127.0.0.1", 0), PageHandler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            benchmark(f"http://127.0.0.1:{server.server_port}/", 30)
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
