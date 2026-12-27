"""Crawl structured firmware metadata for OPPO, Realme, OnePlus pages on findmyrom.com."""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from crawlers.findmyrom_crawler import fetch_with_retry


def parse_fw_detail(item: dict) -> dict:
    """Extract structured firmware metadata from a findmyrom firmware detail page."""
    url = item["firmware_url"]
    time.sleep(0.25)
    sel, html = fetch_with_retry(url)
    title = (sel.css("title::text").get() or "").strip()
    main_els = sel.css("main")
    main_text = re.sub(r"\s+", " ", main_els[0].get_all_text()).strip() if main_els else ""

    verify_href = next((a.attrib.get("href", "") for a in sel.css('a[href^="/verify/"]')), "")
    extractor_href = next((a.attrib.get("href", "") for a in sel.css('a[href^="/extractor/"]')), "")
    pkg_id = verify_href.split("/")[-1] if verify_href else ""

    model_m = re.search(r"\bModel\s+([A-Za-z0-9\-_]+)", main_text)
    region_m = re.search(r"\bRegion\s+([A-Za-z0-9\-_]+)", main_text)
    system_m = re.search(r"\bSystem\s+(.+?)\s+Build &", main_text)
    size_m = re.search(r"(\d+(?:\.\d+)?\s*(?:GB|MB))", main_text, re.I)
    date_m = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", main_text)

    return {
        "brand": item["brand"],
        "codename": item["codename"],
        "firmware_url": url,
        "title": title,
        "model": model_m.group(1) if model_m else "",
        "region": region_m.group(1) if region_m else "",
        "system": system_m.group(1).strip() if system_m else "",
        "size": size_m.group(1) if size_m else "",
        "date": date_m.group(1) if date_m else "",
        "package_id": pkg_id,
        "verify_url": f"https://findmyrom.com{verify_href}" if verify_href else "",
        "extractor_url": f"https://findmyrom.com{extractor_href}" if extractor_href else "",
    }


def main() -> None:
    devs = json.loads(Path("data/findmyrom/findmyrom_devices.json").read_text(encoding="utf-8"))
    targets = [
        {"brand": d["brand"], "codename": d["codename"], "firmware_url": u}
        for d in devs
        if d.get("brand") in ("oppo", "realme", "oneplus")
        for u in d.get("firmware_urls", [])
    ]
    print(f"[findmyrom_fw_meta] OPLUS target firmware pages: {len(targets)}")

    out_dir = Path("data/findmyrom")
    jsonl_path = out_dir / "findmyrom_oplus_firmware_meta.jsonl"
    done: dict[str, dict] = {}
    if jsonl_path.exists():
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                done[obj["firmware_url"]] = obj

    remaining = [t for t in targets if t["firmware_url"] not in done]
    errors: list[dict] = []

    with jsonl_path.open("a", encoding="utf-8") as jf, ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(parse_fw_detail, t): t for t in remaining}
        for idx, fut in enumerate(as_completed(futures), 1):
            t = futures[fut]
            try:
                rec = fut.result()
                done[rec["firmware_url"]] = rec
                jf.write(json.dumps(rec, ensure_ascii=False) + "\n")
                jf.flush()
            except Exception as exc:
                errors.append({"firmware_url": t["firmware_url"], "error": str(exc)})
            if idx % 100 == 0:
                print(f"[findmyrom_fw_meta] {idx}/{len(remaining)} done, errors={len(errors)}")

    ordered = [done[t["firmware_url"]] for t in targets if t["firmware_url"] in done]
    (out_dir / "findmyrom_oplus_firmware_meta.json").write_text(
        json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({"total": len(targets), "collected": len(ordered), "errors": len(errors)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
