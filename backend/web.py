"""
Web search and page reading for the assistant.

Search, in order:
1. Brave's official Search API, only if BRAVE_API_KEY is set in .env (most reliable).
2. The ddgs library: DuckDuckGo first, then other public search engines. No account or key,
   but it reads public result pages, so engines sometimes answer with a bot check or
   "too many requests", especially on shared office connections.
3. Wikipedia's official search API, as a fallback for facts.

Only the search words and the pages the assistant opens leave the PC; the model still runs
locally. Pages are only fetched from public internet addresses, never from this PC or the
local network, and their text is passed to the model marked as untrusted.
"""

import ipaddress
import logging
import os
import re
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

logger = logging.getLogger("localai.web")

APP_USER_AGENT = "LocalAI-desktop-assistant/1.0 (personal use)"
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Safari/537.36 LocalAI-assistant/1.0"
)
TIMEOUT_SECONDS = 15.0
MAX_PAGE_BYTES = 3_000_000
MAX_REDIRECTS = 5
PAGE_TEXT_CHARS = 6000

# Tests replace these.
_transport: httpx.BaseTransport | None = None


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


class WebError(Exception):
    """A problem the user (and the model) should see."""


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str


# --------------------------------------------------
# Search
# --------------------------------------------------

def _brave(query: str, count: int, key: str) -> list[SearchResult]:
    with httpx.Client(timeout=TIMEOUT_SECONDS, transport=_transport) as client:
        response = client.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": count},
            headers={"X-Subscription-Token": key, "Accept": "application/json"},
        )
        response.raise_for_status()
        results = response.json().get("web", {}).get("results", [])
    return [
        SearchResult(r.get("title", ""), r.get("url", ""), _plain(r.get("description", "")))
        for r in results if r.get("url")
    ][:count]


def _ddgs_search(query: str, count: int) -> list[dict]:
    from ddgs import DDGS

    return DDGS(timeout=int(TIMEOUT_SECONDS)).text(query, max_results=count, safesearch="moderate")


def _keyless(query: str, count: int) -> list[SearchResult]:
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            rows = _ddgs_search(query, count)
            results = [
                SearchResult(r.get("title", ""), r.get("href", ""), _plain(r.get("body", "")))
                for r in rows if r.get("href")
            ]
            if results:
                return results[:count]
        except Exception as error:  # the library raises its own exception types
            last_error = error
        if attempt == 0:
            time.sleep(1.5)
    raise WebError(f"Keyless search failed: {last_error}")


def _wikipedia(query: str, count: int) -> list[SearchResult]:
    language = "mn" if re.search(r"[А-Яа-яЁёӨөҮү]", query) else "en"  # Cyrillic: most likely Mongolian
    with httpx.Client(timeout=TIMEOUT_SECONDS, transport=_transport, headers={"User-Agent": APP_USER_AGENT}) as client:
        response = client.get(
            f"https://{language}.wikipedia.org/w/api.php",
            params={"action": "query", "list": "search", "srsearch": query, "srlimit": count,
                    "format": "json", "utf8": 1},
        )
        response.raise_for_status()
        hits = response.json().get("query", {}).get("search", [])
    return [
        SearchResult(
            hit["title"],
            f"https://{language}.wikipedia.org/wiki/{hit['title'].replace(' ', '_')}",
            _plain(hit.get("snippet", "")),
        )
        for hit in hits
    ]


def search(query: str, count: int = 5) -> tuple[list[SearchResult], str]:
    """Results and where they came from. Raises WebError when every source fails."""
    query = " ".join(query.split())
    if not query:
        raise WebError("The search needs some words to look for.")
    count = max(1, min(count, 10))

    sources = []
    key = os.environ.get("BRAVE_API_KEY", "").strip()
    if key:
        sources.append(("Brave Search", lambda: _brave(query, count, key)))
    sources.append(("DuckDuckGo and other search engines", lambda: _keyless(query, count)))
    sources.append(("Wikipedia", lambda: _wikipedia(query, count)))

    for name, run in sources:
        try:
            results = run()
        except Exception:
            logger.info("Search source %s failed", name, exc_info=True)
            continue
        if results:
            return results, name
    raise WebError(
        "Web search is not answering right now: the free search engines are limiting this connection. "
        "Try again in a minute. For dependable search, add a free BRAVE_API_KEY to the .env file."
    )


def _plain(html_snippet: str) -> str:
    text = re.sub(r"<[^>]+>", "", html_snippet or "")
    text = text.replace("&quot;", '"').replace("&amp;", "&").replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">")
    return " ".join(text.split())


# --------------------------------------------------
# Reading a page
# --------------------------------------------------

@dataclass
class Page:
    url: str
    title: str
    text: str


def _check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise WebError("Only http and https web pages can be opened.")
    host = (parts.hostname or "").strip().lower()
    if not host:
        raise WebError("That link has no website name.")
    private = WebError(
        "For safety, the assistant only opens public websites, not addresses on this PC or your local network."
    )
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        raise private
    try:
        addresses = _resolve(host)
    except OSError:
        raise WebError(f"Could not find the website {host}.")
    for address in addresses:
        if not ipaddress.ip_address(address.split("%")[0]).is_global:
            raise private
    return url


def read_page(url: str) -> Page:
    url = url.strip()
    if url and "://" not in url:
        url = "https://" + url
    current = _check_url(url)

    with httpx.Client(
        timeout=TIMEOUT_SECONDS,
        transport=_transport,
        follow_redirects=False,
        headers={"User-Agent": BROWSER_USER_AGENT, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9"},
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            with client.stream("GET", current) as response:
                if response.is_redirect:
                    location = response.headers.get("location", "")
                    current = _check_url(urljoin(current, location))  # every hop must be public too
                    continue
                kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) >= MAX_PAGE_BYTES:
                        break
                status = response.status_code
                break
        else:
            raise WebError("That link redirects too many times.")

    raw = bytes(body)
    if _is_bot_check(status, raw):
        raise WebError("This website blocks automated reading (it shows a bot check). Try another result.")
    if status >= 400:
        raise WebError(f"The website answered with an error (HTTP {status}).")
    if kind and kind not in ("text/html", "application/xhtml+xml", "text/plain"):
        raise WebError(f"That link is a file ({kind}), not a web page.")

    if kind == "text/plain":
        text, title = raw.decode("utf-8", errors="replace"), ""
    else:
        import trafilatura

        text = trafilatura.extract(raw, url=current, favor_recall=True, include_comments=False) or ""
        metadata = trafilatura.extract_metadata(raw)
        title = (metadata.title if metadata and metadata.title else "") or ""
    text = text.strip()
    if not text:
        raise WebError("Could not find readable text on this page (it may need JavaScript or a login).")
    if len(text) > PAGE_TEXT_CHARS:
        text = text[:PAGE_TEXT_CHARS] + "\n[... rest of the page not shown ...]"
    return Page(url=current, title=title.strip(), text=text)


def _is_bot_check(status: int, raw: bytes) -> bool:
    if status not in (202, 403, 429, 503):
        return False
    head = raw[:20000].decode("utf-8", errors="ignore").lower()
    return any(marker in head for marker in ("just a moment", "enable javascript and cookies", "captcha", "are you a robot"))
