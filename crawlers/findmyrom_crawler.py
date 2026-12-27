"""Full Scrapling crawler for https://findmyrom.com/."""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

from scrapling.parser import Selector

BASE_URL = "https://findmyrom.com/"
HEADERS = {"User-Agent": "Mozilla/5.0"}


def fetch_raw(url: str, retries: int = 5, timeout: int = 25) -> bytes:
    """Fetch raw bytes via urllib with 429-aware exponential backoff."""
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code == 429:
                wait = int(exc.headers.get("Retry-After", 0) or 0) or (4 * (attempt + 1))
                time.sleep(min(wait, 30))
                continue
        except Exception as exc:
            last_err = exc
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed after {retries} attempts: {url} ({last_err})")


def fetch_with_retry(url: str, retries: int = 5, timeout: int = 25) -> tuple[Selector, str]:
    """Fetch SSR HTML and parse with Scrapling Selector."""
    raw = fetch_raw(url, retries=retries, timeout=timeout)
    html = raw.decode("utf-8", "ignore")
    return Selector(raw), html


def parse_brand_page(brand_url: str) -> dict:
    """Extract all device links and names from a /brands/<brand> page."""
    time.sleep(0.25)
    sel, _ = fetch_with_retry(brand_url)
    brand = brand_url.rstrip("/").split("/")[-1]
    devices = []
    seen = set()
    for a in sel.css('a[href^="/devices/"]'):
        href = a.attrib.get("href", "")
        if not href or "/firmware/" in href or href in seen:
            continue
        seen.add(href)
        devices.append({
            "codename": href.rstrip("/").split("/")[-1],
            "name": re.sub(r"\s+", " ", a.get_all_text()).strip(),
            "url": urljoin(BASE_URL, href),
        })
    return {"brand": brand, "brand_url": brand_url, "device_count": len(devices), "devices": devices}


def parse_device_page(url: str) -> dict:
    """Extract device metadata and firmware links from a findmyrom SSR device page."""
    time.sleep(0.25)
    sel, html = fetch_with_retry(url)
    codename = url.rstrip("/").split("/")[-1]
    title = (sel.css("title::text").get() or "").strip()
    h1_el = sel.css("h1")
    h1_text = re.sub(r"\s+", " ", h1_el[0].get_all_text()).strip() if h1_el else ""

    brands = list(dict.fromkeys(sel.css('a[href^="/brands/"]::attr(href)').getall()))
    brand = brands[0].rstrip("/").split("/")[-1] if brands else ""

    fw_hrefs = list(dict.fromkeys(
        sel.css('a[href*="/firmware/"]::attr(href)').getall()
        + re.findall(r'href=["\'](/devices/[^"\']+/firmware/[^"\']+)["\']', html)
    ))
    firmware_urls = [urljoin(BASE_URL, h) for h in fw_hrefs]

    builds = []
    for card in sel.css("details.card.firmware, .card.firmware"):
        region = (card.css(".region::text").get() or "").strip()
        build = (card.css(".build::text").get() or "").strip()
        meta = [m.strip() for m in card.css(".fw-meta span::text").getall() if m.strip()]
        links = [urljoin(BASE_URL, a) for a in card.css("a::attr(href)").getall()]
        if region or build or links:
            builds.append({"region": region, "build": build, "meta": meta, "links": links})

    return {
        "codename": codename,
        "url": url,
        "title": title,
        "name": h1_text,
        "brand": brand,
        "firmware_count": len(firmware_urls),
        "firmware_urls": firmware_urls,
        "builds": builds,
    }


def run_full_crawl(
    out_dir: Path,
    max_workers: int = 3,
    device_limit: int | None = None,
    brands: list[str] | None = None,
) -> dict:
    """Crawl sitemap, all brand pages, and device pages (optionally filtered by brand) on findmyrom.com."""
    out_dir.mkdir(parents=True, exist_ok=True)
    sm_text = fetch_raw(urljoin(BASE_URL, "sitemap.xml"), timeout=30).decode("utf-8", "ignore")
    locs = re.findall(r"<loc>(.*?)</loc>", sm_text)

    brand_urls = sorted({u for u in locs if "/brands/" in u})
    device_urls = sorted({u for u in locs if "/devices/" in u and "/firmware/" not in u})
    sitemap_firmware_urls = sorted({u for u in locs if "/firmware/" in u})

    brands_cache = out_dir / "findmyrom_brands.json"
    if brands_cache.exists():
        brands_data = json.loads(brands_cache.read_text(encoding="utf-8"))
    else:
        brands_data = [parse_brand_page(u) for u in brand_urls]
        brands_cache.write_text(json.dumps(brands_data, ensure_ascii=False, indent=2), encoding="utf-8")

    if brands:
        wanted = {b.lower() for b in brands}
        targets = sorted({
            d["url"]
            for b in brands_data
            if b["brand"].lower() in wanted
            for d in b["devices"]
        })
    else:
        targets = device_urls

    if device_limit:
        targets = targets[:device_limit]
    jsonl_path = out_dir / "findmyrom_devices.jsonl"
    done_urls: set[str] = set()
    devices: list[dict] = []
    if jsonl_path.exists():
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                done_urls.add(obj["url"])
                devices.append(obj)

    remaining = [u for u in targets if u not in done_urls]
    errors: list[dict] = []

    with jsonl_path.open("a", encoding="utf-8") as jf, ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(parse_device_page, u): u for u in remaining}
        for idx, fut in enumerate(as_completed(futures), 1):
            u = futures[fut]
            try:
                rec = fut.result()
                devices.append(rec)
                jf.write(json.dumps(rec, ensure_ascii=False) + "\n")
                jf.flush()
            except Exception as exc:
                errors.append({"url": u, "error": str(exc)})
            if idx % 50 == 0:
                print(f"[findmyrom] {idx}/{len(remaining)} devices done, errors={len(errors)}")

    devices.sort(key=lambda d: d["codename"])
    summary = {
        "source": BASE_URL,
        "sitemap_total_urls": len(locs),
        "brand_count": len(brands_data),
        "brand_device_total": sum(b["device_count"] for b in brands_data),
        "device_count": len(devices),
        "total_firmware_urls_discovered": sum(d["firmware_count"] for d in devices),
        "sitemap_firmware_url_count": len(sitemap_firmware_urls),
        "error_count": len(errors),
    }

    (out_dir / "findmyrom_devices.json").write_text(json.dumps(devices, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "findmyrom_sitemap_firmware_urls.json").write_text(json.dumps(sitemap_firmware_urls, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "findmyrom_errors.json").write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "findmyrom_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Crawl findmyrom.com devices and firmware links.")
    parser.add_argument("--brands", nargs="*", help="Filter by brand slugs, e.g. oppo realme oneplus")
    parser.add_argument("--workers", type=int, default=3, help="Concurrent worker count")
    parser.add_argument("--limit", type=int, default=None, help="Optional device cap")
    args = parser.parse_args()
    print(json.dumps(run_full_crawl(Path("data/findmyrom"), max_workers=args.workers, device_limit=args.limit, brands=args.brands), ensure_ascii=False, indent=2))
