#!/usr/bin/env python3
"""Download PDF/TXT files linked from a Moodle course and its activity/topic pages.

Authentication is supplied through either a browser-style Cookie header or a
Netscape/curl cookie jar file. No third-party Python packages are required.
"""

from __future__ import annotations

import argparse
import hashlib
import html.parser
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from http.cookiejar import MozillaCookieJar
from pathlib import Path
from typing import Iterable


COURSE_URL = "https://kampus.umcs.pl/course/view.php?id=35012"
DEFAULT_OUT = "moodle_files"
ALLOWED_EXTENSIONS = (".pdf", ".txt")
ALLOWED_CONTENT_TYPES = (
    "application/pdf",
    "text/plain",
)
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
)


class LinkParser(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._text_stack: list[str] = []
        self._active_href: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {name.lower(): value for name, value in attrs if value is not None}
        if tag.lower() in {"a", "iframe", "embed", "object"}:
            href = attr.get("href") or attr.get("src") or attr.get("data")
            if href:
                self._active_href = href
                self._text_stack = []

    def handle_data(self, data: str) -> None:
        if self._active_href is not None:
            self._text_stack.append(data.strip())

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._active_href is not None:
            text = " ".join(part for part in self._text_stack if part)
            self.links.append((self._active_href, text))
            self._active_href = None
            self._text_stack = []


def normalize_url(base: str, href: str) -> str | None:
    if not href or href.startswith(("mailto:", "javascript:", "tel:")):
        return None
    url = urllib.parse.urljoin(base, href)
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return None
    clean = parsed._replace(fragment="").geturl()
    return clean


def filename_from_response(url: str, headers: urllib.request.addinfourl) -> str:
    disposition = headers.headers.get("Content-Disposition", "")
    match = re.search(r"filename\*=UTF-8''([^;]+)", disposition, re.I)
    if match:
        return urllib.parse.unquote(match.group(1))
    match = re.search(r'filename="?([^";]+)"?', disposition, re.I)
    if match:
        return urllib.parse.unquote(match.group(1))
    path_name = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).name
    if path_name and path_name.lower().endswith(".pdf"):
        return path_name
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    return f"moodle-{digest}.pdf"


def safe_name(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "_", name).strip(" ._")
    if not name:
        name = "document.pdf"
    if not name.lower().endswith(ALLOWED_EXTENSIONS):
        name += ".pdf"
    return name[:180]


def unique_path(directory: Path, filename: str) -> Path:
    path = directory / safe_name(filename)
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    for idx in range(2, 1000):
        candidate = directory / f"{stem}-{idx}{suffix}"
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Could not choose a unique filename for {filename}")


def looks_like_file_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path).lower()
    query = urllib.parse.unquote(parsed.query).lower()
    return any(
        path.endswith(ext) or ext in path or ext in query for ext in ALLOWED_EXTENSIONS
    )


def is_interesting_page(url: str, root_host: str, course_id: str, discovered: set[str]) -> bool:
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc != root_host:
        return False
    if parsed.path.startswith("/login/") or parsed.path.startswith("/local/staticpage/"):
        return False
    query = urllib.parse.parse_qs(parsed.query)
    if "lang" in query:
        return False
    allowed_mod_prefixes = (
        "/mod/resource/",
        "/mod/folder/",
        "/mod/book/",
        "/mod/page/",
    )
    if url in discovered:
        path = parsed.path
        if path.endswith("/course/view.php"):
            return query.get("id") == [course_id]
        if (
            path.startswith(allowed_mod_prefixes)
            or "pluginfile.php" in path
            or path.startswith("/course/")
        ):
            return True
        return False
    path = parsed.path
    if path.endswith("/course/view.php"):
        return query.get("id") == [course_id]
    if path.endswith("/course/resources.php") and query.get("id") == [course_id]:
        return True
    if path.endswith("/course/section.php") and query.get("id"):
        return True
    if path.startswith(allowed_mod_prefixes):
        return True
    if "pluginfile.php" in path:
        return True
    return False


def opener_from_args(args: argparse.Namespace) -> urllib.request.OpenerDirector:
    handlers: list[urllib.request.BaseHandler] = [
        urllib.request.HTTPRedirectHandler(),
        urllib.request.HTTPSHandler(),
    ]
    if args.cookie_file:
        jar = MozillaCookieJar(args.cookie_file)
        jar.load(ignore_discard=True, ignore_expires=True)
        handlers.insert(0, urllib.request.HTTPCookieProcessor(jar))
    return urllib.request.build_opener(*handlers)


def request(
    opener: urllib.request.OpenerDirector,
    url: str,
    cookie_header: str | None,
    timeout: int,
) -> urllib.response.addinfourl:
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if cookie_header:
        headers["Cookie"] = cookie_header
    req = urllib.request.Request(url, headers=headers)
    return opener.open(req, timeout=timeout)


def read_cookie_header(path: str | None) -> str | None:
    if not path:
        return None
    text = Path(path).read_text(encoding="utf-8").strip()
    if text.lower().startswith("cookie:"):
        text = text.split(":", 1)[1].strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) <= 1:
        return text

    ignored_attrs = {
        "domain",
        "expires",
        "httponly",
        "max-age",
        "path",
        "samesite",
        "secure",
    }
    cookies: list[str] = []
    seen_names: set[str] = set()
    for line in lines:
        first_part = line.split(";", 1)[0].strip()
        if "=" not in first_part:
            continue
        name, value = first_part.split("=", 1)
        name = name.strip()
        if not name or name.lower() in ignored_attrs or name in seen_names:
            continue
        seen_names.add(name)
        cookies.append(f"{name}={value.strip()}")
    if cookies:
        return "; ".join(cookies)
    return text


def extract_links(html: bytes, base: str) -> list[tuple[str, str]]:
    parser = LinkParser()
    parser.feed(html.decode("utf-8", errors="replace"))
    links: list[tuple[str, str]] = []
    for href, text in parser.links:
        url = normalize_url(base, href)
        if url:
            links.append((url, text))
    return links


def looks_like_login_page(url: str, html: bytes) -> bool:
    parsed = urllib.parse.urlparse(url)
    if parsed.path.startswith("/login/"):
        return True
    sample = html[:20000].decode("utf-8", errors="replace").lower()
    login_markers = (
        'name="username"',
        'name="password"',
        "/login/index.php",
        "casattras",
    )
    course_markers = (
        "course-content",
        "sectionname",
        "data-courseid",
    )
    return any(marker in sample for marker in login_markers) and not any(
        marker in sample for marker in course_markers
    )


def download_file(
    opener: urllib.request.OpenerDirector,
    url: str,
    out_dir: Path,
    cookie_header: str | None,
    timeout: int,
    source_page: str,
    dry_run: bool,
) -> dict[str, str] | None:
    with request(opener, url, cookie_header, timeout) as response:
        final_url = response.geturl()
        content_type = response.headers.get("Content-Type", "").lower()
        if not any(kind in content_type for kind in ALLOWED_CONTENT_TYPES) and not looks_like_file_url(final_url):
            return None
        filename = filename_from_response(final_url, response)
        target = unique_path(out_dir, filename)
        if dry_run:
            print(f"[file] {final_url} -> {target.name}")
            return {"url": final_url, "source_page": source_page, "file": str(target)}
        data = response.read()
        if (
            not data.startswith(b"%PDF")
            and not any(kind in content_type for kind in ALLOWED_CONTENT_TYPES)
            and not looks_like_file_url(final_url)
        ):
            return None
        target.write_bytes(data)
        print(f"[saved] {target.name}")
        return {"url": final_url, "source_page": source_page, "file": str(target)}


def crawl(args: argparse.Namespace) -> int:
    course = urllib.parse.urlparse(args.course_url)
    query = urllib.parse.parse_qs(course.query)
    course_id = query.get("id", [""])[0]
    if not course.netloc or not course_id:
        print("Course URL must look like https://host/course/view.php?id=123", file=sys.stderr)
        return 2

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)

    cookie_header = read_cookie_header(args.cookie_header_file)
    opener = opener_from_args(args)

    queue: deque[tuple[str, int, str]] = deque([(args.course_url, 0, args.course_url)])
    seen_pages: set[str] = set()
    discovered_from_course: set[str] = set()
    seen_files: set[str] = set()
    downloads: list[dict[str, str]] = []

    while queue:
        page_url, depth, source = queue.popleft()
        if page_url in seen_pages or depth > args.max_depth:
            continue
        seen_pages.add(page_url)
        try:
            with request(opener, page_url, cookie_header, args.timeout) as response:
                final_url = response.geturl()
                content_type = response.headers.get("Content-Type", "").lower()
                if any(kind in content_type for kind in ALLOWED_CONTENT_TYPES) or looks_like_file_url(final_url):
                    if final_url not in seen_files:
                        seen_files.add(final_url)
                        item = download_file(
                            opener,
                            final_url,
                            out_dir,
                            cookie_header,
                            args.timeout,
                            source,
                            args.dry_run,
                        )
                        if item:
                            downloads.append(item)
                    continue
                if "text/html" not in content_type:
                    continue
                html = response.read()
                if depth == 0 and looks_like_login_page(final_url, html):
                    print(
                        "Course page looks like a login page. "
                        "Export fresh cookies after opening the course while logged in.",
                        file=sys.stderr,
                    )
                    return 3
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"[skip] {page_url}: {exc}", file=sys.stderr)
            continue

        print(f"[page] depth={depth} {page_url}", flush=True)
        links = extract_links(html, page_url)
        if depth == 0:
            for link, _ in links:
                if urllib.parse.urlparse(link).netloc == course.netloc:
                    discovered_from_course.add(link)

        for link, _text in links:
            if looks_like_file_url(link):
                if link not in seen_files:
                    seen_files.add(link)
                    try:
                        item = download_file(
                            opener,
                            link,
                            out_dir,
                            cookie_header,
                            args.timeout,
                            page_url,
                            args.dry_run,
                        )
                        if item:
                            downloads.append(item)
                    except (
                        urllib.error.HTTPError,
                        urllib.error.URLError,
                        TimeoutError,
                        OSError,
                    ) as exc:
                        print(f"[skip file] {link}: {exc}", file=sys.stderr)
                continue

            if depth < args.max_depth and is_interesting_page(
                link, course.netloc, course_id, discovered_from_course
            ):
                queue.append((link, depth + 1, page_url))

        if args.delay:
            time.sleep(args.delay)

    manifest = out_dir / "manifest.json"
    manifest.write_text(
        json.dumps(downloads, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"\nDone. Files: {len(downloads)}. Manifest: {manifest}")
    return 0


def parse_args(argv: Iterable[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download PDF/TXT files from an authenticated Moodle course."
    )
    parser.add_argument("--course-url", default=COURSE_URL)
    parser.add_argument("--output", default=DEFAULT_OUT)
    parser.add_argument("--cookie-file", help="Netscape/curl cookie jar file")
    parser.add_argument(
        "--cookie-header-file",
        help="Text file containing a raw Cookie header, e.g. MoodleSession=...",
    )
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=45)
    parser.add_argument("--delay", type=float, default=0.2)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(list(argv))
    if not args.cookie_file and not args.cookie_header_file:
        parser.error("provide --cookie-file or --cookie-header-file")
    return args


if __name__ == "__main__":
    raise SystemExit(crawl(parse_args(sys.argv[1:])))
