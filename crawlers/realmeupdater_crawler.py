"""Full Scrapling crawler for https://realmeupdater.com/."""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

from scrapling.fetchers import Fetcher

BASE_URL = "https://realmeupdater.com/"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def fetch_with_retry(url: str, retries: int = 4, timeout: int = 25):
    """Fetch URL via Scrapling Fetcher with exponential backoff (handles 502 tunnel drops)."""
    last_err = None
    for attempt in range(retries):
        try:
            resp = Fetcher.get(url, headers=HEADERS, timeout=timeout)
            if resp.status == 200:
                return resp
            last_err = RuntimeError(f"HTTP {resp.status} for {url}")
        except Exception as exc:
            last_err = exc
        time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"Failed after {retries} attempts: {url} ({last_err})")


def parse_archive_page(device_code: str) -> dict:
    """Extract all archived firmware rows for a single RMX device."""
    archive_url = urljoin(BASE_URL, f"/archive/{device_code}/")
    resp = fetch_with_retry(archive_url)
    title = (resp.css("title::text").get() or "").strip()

    rows: list[dict] = []
    for tr in resp.css("table tr"):
        cells = [re.sub(r"\s+", " ", td.get_all_text()).strip() for td in tr.css("td")]
        if not cells:
            continue
        hrefs = [urljoin(BASE_URL, h) for h in tr.css("a::attr(href)").getall() if h]
        rows.append({
            "region": cells[0] if len(cells) > 0 else "",
            "type": cells[1] if len(cells) > 1 else "",
            "version": cells[2] if len(cells) > 2 else "",
            "android": cells[3] if len(cells) > 3 else "",
            "date": cells[4] if len(cells) > 4 else "",
            "build_url": hrefs[0] if hrefs else "",
        })

    return {
        "device_code": device_code,
        "title": title,
        "archive_url": archive_url,
        "build_count": len(rows),
        "builds": rows,
    }


def parse_build_page(build_url: str) -> dict:
    """Extract filename, size, MD5, and /go/ download links from a firmware build page."""
    resp = fetch_with_retry(build_url)
    packages: list[dict] = []
    for li in resp.css("main li, .list-group-item"):
        text = re.sub(r"\s+", " ", li.get_all_text()).strip()
        if "MD5" not in text and ".ozip" not in text and ".zip" not in text:
            continue
        dl_links = [
            {"label": re.sub(r"\s+", " ", a.get_all_text()).strip(), "url": urljoin(BASE_URL, a.attrib.get("href", ""))}
            for a in li.css("a")
            if a.attrib.get("href", "").startswith("/go/") or "download" in (a.get_all_text() or "").lower()
        ]
        md5_m = re.search(r"\b([a-f0-9]{32})\b", text, re.I)
        file_m = re.search(r"([A-Za-z0-9_.\-]+\.(?:ozip|zip))", text, re.I)
        size_m = re.search(r"(\d+(?:\.\d+)?\s*(?:GB|MB))", text, re.I)
        packages.append({
            "filename": file_m.group(1) if file_m else "",
            "size": size_m.group(1) if size_m else "",
            "md5": md5_m.group(1) if md5_m else "",
            "downloads": dl_links,
            "raw": text,
        })
    return {"build_url": build_url, "packages": packages}


def run_full_crawl(out_dir: Path, max_workers: int = 6, fetch_build_details: bool = True) -> dict:
    """Crawl all devices and firmware builds from realmeupdater.com."""
    out_dir.mkdir(parents=True, exist_ok=True)
    devices_page = fetch_with_retry(urljoin(BASE_URL, "/devices/"), timeout=30)
    hrefs = devices_page.css('a[href^="/RMX"]::attr(href)').getall()
    device_codes = sorted({h.strip("/").split("/")[0] for h in hrefs if h.strip("/")})

    archives: list[dict] = []
    errors: list[dict] = []

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(parse_archive_page, code): code for code in device_codes}
        for idx, fut in enumerate(as_completed(futures), 1):
            code = futures[fut]
            try:
                archives.append(fut.result())
            except Exception as exc:
                errors.append({"stage": "archive", "target": code, "error": str(exc)})
            if idx % 50 == 0:
                print(f"[realmeupdater] archives {idx}/{len(device_codes)} done, errors={len(errors)}")

    archives.sort(key=lambda a: a["device_code"])

    build_details: dict[str, dict] = {}
    if fetch_build_details:
        unique_build_urls = sorted({
            b["build_url"]
            for a in archives
            for b in a["builds"]
            if b.get("build_url")
        })
        print(f"[realmeupdater] fetching {len(unique_build_urls)} unique build pages...")
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(parse_build_page, u): u for u in unique_build_urls}
            for idx, fut in enumerate(as_completed(futures), 1):
                u = futures[fut]
                try:
                    build_details[u] = fut.result()
                except Exception as exc:
                    errors.append({"stage": "build", "target": u, "error": str(exc)})
                if idx % 200 == 0:
                    print(f"[realmeupdater] builds {idx}/{len(unique_build_urls)} done, errors={len(errors)}")

    total_builds = sum(a["build_count"] for a in archives)
    summary = {
        "source": BASE_URL,
        "device_count": len(device_codes),
        "archive_count": len(archives),
        "total_archive_rows": total_builds,
        "unique_build_pages": len(build_details),
        "error_count": len(errors),
    }

    (out_dir / "realmeupdater_devices.json").write_text(json.dumps(device_codes, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "realmeupdater_archives.json").write_text(json.dumps(archives, ensure_ascii=False, indent=2), encoding="utf-8")
    if fetch_build_details:
        (out_dir / "realmeupdater_build_details.json").write_text(json.dumps(build_details, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "realmeupdater_errors.json").write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "realmeupdater_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run_full_crawl(Path("data/realmeupdater")), ensure_ascii=False, indent=2))
