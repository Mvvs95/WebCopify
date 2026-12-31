"""Site cloning engines used by the web front end.

Two engines share the same post-processing pipeline:
  - "native": in-process Python implementation of the RedTiger Phishing-Attack
    algorithm (requests + BeautifulSoup, CSS/JS inlining), hardened with size
    limits, charset handling and asset URL rewriting.
  - "redtiger": drives the original Program/Phishing-Attack.py unchanged and
    collects the HTML it drops in 1-Output/PhishingAttack.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
MAX_HTML_BYTES = 8 * 1024 * 1024
MAX_ASSET_BYTES = 4 * 1024 * 1024
MAX_INLINE_TOTAL = 24 * 1024 * 1024
MAX_ASSETS = 60
FETCH_TIMEOUT = 8
MAX_WORKERS = 8
REDIRECT_SCHEMES = ("http", "https")
SKIP_SCHEMES = ("data", "javascript", "mailto", "tel", "blob", "#")


@dataclass
class CloneResult:
    html: str
    title: str
    target_url: str
    final_url: str
    engine: str
    stats: dict = field(default_factory=dict)


def normalize_url(raw: str) -> str:
    """Normalize and validate an http(s) URL supplied by the operator."""
    if not isinstance(raw, str):
        raise ValueError("URL invalide.")
    value = raw.strip()
    if not value:
        raise ValueError("URL vide.")
    if not re.match(r"^https?://", value, re.IGNORECASE):
        value = "https://" + value
    parsed = urlparse(value)
    if not parsed.netloc or "." not in parsed.netloc or any(
        ch.isspace() for ch in parsed.netloc
    ):
        raise ValueError("URL invalide : nom d'hote manquant.")
    return value


def safe_filename(title: str, fallback: str = "Phishing") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", (title or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = cleaned.strip(".-_ ")
    return cleaned[:90] or fallback


def _bounded_get(session: requests.Session, url: str, limit: int, timeout: int):
    """Fetch one URL with a hard byte cap; returns (body, content_type, final_url)."""
    response = session.get(
        url, timeout=timeout, allow_redirects=True, stream=True
    )
    try:
        if response.status_code != 200:
            return None
        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_content(65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > limit:
                return None
            chunks.append(chunk)
        return (
            b"".join(chunks),
            response.headers.get("Content-Type", ""),
            response.url,
        )
    finally:
        response.close()


def _decode(body: bytes, content_type: str) -> str:
    match = re.search(r"charset=([^\s;]+)", content_type or "", re.IGNORECASE)
    encoding = match.group(1).strip("\"'") if match else "utf-8"
    try:
        return body.decode(encoding, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _rewrite_css_urls(css: str, css_url: str) -> str:
    """Resolve relative url(...) references inside fetched stylesheets."""
    def repl(match: re.Match) -> str:
        raw = match.group(2).strip().strip("\"'")
        if not raw or raw.lower().startswith(SKIP_SCHEMES):
            return match.group(0)
        quote = match.group(1) or ""
        return f"url({quote}{urljoin(css_url, raw)}{quote})"

    return re.sub(
        r"url\(\s*(['\"]?)(.*?)\1\s*\)",
        repl,
        css,
        flags=re.IGNORECASE | re.DOTALL,
    )


def _is_resolvable(value: str) -> bool:
    if not value:
        return False
    low = value.strip().lower()
    return not low.startswith(SKIP_SCHEMES) and urlparse(value).scheme in (
        "",
        *REDIRECT_SCHEMES,
    )


def _resolve_relative_assets(soup: BeautifulSoup, base_url: str) -> int:
    """Point remaining relative src/href/action/poster/srcset at the origin."""
    count = 0
    for tag in soup.find_all(True):
        for attr in ("src", "href", "action", "poster", "data"):
            value = tag.get(attr)
            if isinstance(value, str) and _is_resolvable(value):
                tag[attr] = urljoin(base_url, value.strip())
                count += 1
        srcset = tag.get("srcset")
        if isinstance(srcset, str):
            parts = []
            for entry in srcset.split(","):
                pieces = entry.strip().split()
                if pieces and _is_resolvable(pieces[0]):
                    pieces[0] = urljoin(base_url, pieces[0])
                    count += 1
                parts.append(" ".join(pieces))
            tag["srcset"] = ", ".join(parts)
    return count


def _inline_assets(
    soup: BeautifulSoup,
    session: requests.Session,
    base_url: str,
    user_agent: str,
) -> dict:
    """Inline external stylesheets and scripts, mirroring Phishing-Attack.py."""
    css_links = [
        link
        for link in soup.find_all("link")
        if "stylesheet" in (link.get("rel") or [])
    ]
    script_links = soup.find_all("script", src=True)
    css_urls = [
        urljoin(base_url, link["href"])
        for link in css_links
        if link.get("href") and not link["href"].strip().lower().startswith(SKIP_SCHEMES)
    ]
    js_urls = [
        urljoin(base_url, script["src"])
        for script in script_links
        if script.get("src") and not script["src"].strip().lower().startswith(SKIP_SCHEMES)
    ]
    css_urls = list(dict.fromkeys(css_urls))[:MAX_ASSETS]
    js_urls = list(dict.fromkeys(js_urls))[:MAX_ASSETS]
    budget = MAX_INLINE_TOTAL
    stats = {"css_inlined": 0, "js_inlined": 0, "assets_failed": 0}

    if css_urls or js_urls:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futures = {
                pool.submit(_bounded_get, session, url, MAX_ASSET_BYTES, FETCH_TIMEOUT): (
                    "css",
                    url,
                )
                for url in css_urls
            }
            for url in js_urls:
                futures[
                    pool.submit(_bounded_get, session, url, MAX_ASSET_BYTES, FETCH_TIMEOUT)
                ] = ("js", url)

            css_parts: list[str] = []
            js_parts: list[str] = []
            for future in as_completed(futures):
                kind, asset_url = futures[future]
                try:
                    result = future.result()
                except requests.RequestException:
                    result = None
                if result is None:
                    stats["assets_failed"] += 1
                    continue
                body, ctype, resolved_url = result
                if len(body) > budget:
                    stats["assets_failed"] += 1
                    continue
                budget -= len(body)
                text = _decode(body, ctype)
                if kind == "css":
                    css_parts.append(_rewrite_css_urls(text, resolved_url))
                else:
                    js_parts.append(text)

        if css_parts:
            style_tag = soup.new_tag("style")
            style_tag.string = "\n".join(css_parts)
            if soup.head:
                soup.head.append(style_tag)
            else:
                soup.insert(0, style_tag)
            for link in css_links:
                if link.get("href") and urljoin(base_url, link["href"]) in css_urls:
                    link.decompose()
            stats["css_inlined"] = len(css_parts)

        if js_parts:
            script_tag = soup.new_tag("script")
            script_tag.string = "\n".join(js_parts)
            if soup.body:
                soup.body.append(script_tag)
            else:
                soup.append(script_tag)
            for script in script_links:
                if script.get("src") and urljoin(base_url, script["src"]) in js_urls:
                    script.decompose()
            stats["js_inlined"] = len(js_parts)

    return stats


def finalize_html(
    soup: BeautifulSoup,
    base_url: str,
    user_agent: str,
) -> tuple[str, dict]:
    """Common hardening pass for HTML coming from either engine."""
    stats: dict = {}
    for base in soup.find_all("base", href=True):
        base.decompose()
    stats["urls_rewritten"] = _resolve_relative_assets(soup, base_url)
    stats.update(_inline_assets(soup, requests.Session(), base_url, user_agent))
    if soup.head and not soup.find("meta", attrs={"charset": True}):
        charset = soup.new_tag("meta", attrs={"charset": "utf-8"})
        soup.head.insert(0, charset)
    return str(soup), stats


def clone_native(url: str, user_agent: str | None = None) -> CloneResult:
    """In-process clone using the Phishing-Attack.py CSS/JS inlining method."""
    target = normalize_url(url)
    ua = user_agent.strip() if user_agent and user_agent.strip() else DEFAULT_UA
    session = requests.Session()
    session.headers.update({"User-Agent": ua})
    fetched = _bounded_get(session, target, MAX_HTML_BYTES, FETCH_TIMEOUT)
    if fetched is None:
        raise RuntimeError("Page cible inaccessible, vide ou trop volumineuse.")
    body, ctype, final_url = fetched
    soup = BeautifulSoup(body, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else safe_filename("", "Phishing")
    html, stats = finalize_html(soup, final_url, ua)
    return CloneResult(
        html=html,
        title=title,
        target_url=target,
        final_url=final_url,
        engine="native",
        stats=stats,
    )


def clone_redtiger(
    url: str,
    redtiger_root: str | Path,
    timeout: float = 45.0,
) -> CloneResult:
    """Run the original RedTiger Phishing-Attack.py and harvest its output."""
    target = normalize_url(url)
    root = Path(redtiger_root)
    script = root / "Program" / "Phishing-Attack.py"
    out_dir = root / "1-Output" / "PhishingAttack"
    if not script.is_file():
        raise RuntimeError(f"Script RedTiger introuvable : {script}")

    out_dir.mkdir(parents=True, exist_ok=True)
    before = {p.name: p.stat().st_mtime_ns for p in out_dir.glob("*.html")}

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    child_env = dict(os.environ, PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen(
        [sys.executable, str(script)],
        cwd=str(root),
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=child_env,
        creationflags=creationflags,
    )
    try:
        assert proc.stdin is not None
        proc.stdin.write((target + "\n\n").encode("utf-8", errors="replace"))
        proc.stdin.flush()
        deadline = time.monotonic() + timeout
        found: Path | None = None
        while time.monotonic() < deadline:
            for candidate in out_dir.glob("*.html"):
                stamp = candidate.stat().st_mtime_ns
                if candidate.name not in before or stamp > before[candidate.name]:
                    if candidate.stat().st_size > 0:
                        found = candidate
                        break
            if found is not None or proc.poll() is not None:
                break
            time.sleep(0.2)
        if found is None:
            raise RuntimeError("Le script RedTiger n'a pas produit de fichier HTML.")
        raw = found.read_text(encoding="utf-8", errors="replace")
        if len(raw.encode("utf-8")) > MAX_HTML_BYTES:
            raise RuntimeError("Sortie RedTiger trop volumineuse.")
    finally:
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass

    soup = BeautifulSoup(raw, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else found.stem
    html, stats = finalize_html(soup, target, DEFAULT_UA)
    return CloneResult(
        html=html,
        title=title,
        target_url=target,
        final_url=target,
        engine="redtiger",
        stats=stats,
    )
