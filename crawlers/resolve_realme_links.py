"""Resolve all realmeupdater.com /go/... URLs to direct official CDN download URLs."""

from __future__ import annotations

import base64
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from curl_cffi import requests as cffi_requests

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
_THREAD_LOCAL = threading.local()


def _get_session() -> cffi_requests.Session:
    if not hasattr(_THREAD_LOCAL, "sess"):
        _THREAD_LOCAL.sess = cffi_requests.Session(headers=HEADERS)
    return _THREAD_LOCAL.sess


def resolve_go_url(go_url: str, retries: int = 4, timeout: int = 15) -> dict:
    """Resolve a /go/... link by decoding its Location #hash payload."""
    last_err = ""
    sess = _get_session()
    for attempt in range(retries):
        try:
            resp = sess.get(go_url, allow_redirects=False, timeout=timeout)
            loc = resp.headers.get("Location", "") or resp.headers.get("location", "")
            if not loc and resp.status_code >= 500:
                last_err = f"HTTP {resp.status_code}"
                time.sleep(0.6 * (attempt + 1))
                continue
        except Exception as exc:
            last_err = str(exc)
            time.sleep(0.6 * (attempt + 1))
            continue

        if "#" in loc:
            try:
                b64_part = loc.split("#", 1)[1].split(".", 1)[0]
                b64_part += "=" * (-len(b64_part) % 4)
                payload = json.loads(base64.urlsafe_b64decode(b64_part).decode("utf-8", "ignore"))
                return {
                    "go_url": go_url,
                    "direct_urls": payload.get("u", []),
                    "filename": payload.get("f", ""),
                    "version": payload.get("v", ""),
                    "device_code": payload.get("c", ""),
                    "region": payload.get("r", ""),
                    "date": payload.get("d", ""),
                    "size": payload.get("s"),
                    "md5": payload.get("m"),
                }
            except Exception as exc:
                last_err = f"decode error: {exc}"
        else:
            last_err = f"no hash in Location: {loc}"
        time.sleep(0.5 * (attempt + 1))

    return {"go_url": go_url, "direct_urls": [], "error": last_err}


def main() -> None:
    det_path = Path("data/realmeupdater/realmeupdater_build_details.json")
    details = json.loads(det_path.read_text(encoding="utf-8"))

    unique_go: list[str] = sorted({
        dl["url"]
        for entry in details.values()
        for pkg in entry.get("packages", [])
        for dl in pkg.get("downloads", [])
        if dl.get("url")
    })
    print(f"[resolve_realme] unique /go/ URLs: {len(unique_go)}")

    out_dir = Path("data/realmeupdater")
    jsonl_path = out_dir / "realmeupdater_direct_links.jsonl"
    resolved: dict[str, dict] = {}
    if jsonl_path.exists():
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                if obj.get("direct_urls"):
                    resolved[obj["go_url"]] = obj

    remaining = [u for u in unique_go if u not in resolved]
    with jsonl_path.open("a", encoding="utf-8") as jf, ThreadPoolExecutor(max_workers=16) as pool:
        futures = {pool.submit(resolve_go_url, u): u for u in remaining}
        for idx, fut in enumerate(as_completed(futures), 1):
            res = fut.result()
            resolved[res["go_url"]] = res
            jf.write(json.dumps(res, ensure_ascii=False) + "\n")
            if idx % 200 == 0:
                jf.flush()
                print(f"[resolve_realme] {idx}/{len(remaining)} done")

    all_records = [resolved[u] for u in unique_go if u in resolved]
    ok_count = sum(1 for r in all_records if r.get("direct_urls"))
    err_count = len(all_records) - ok_count
    flat_urls = sorted({u for r in all_records for u in r.get("direct_urls", [])})

    (out_dir / "realmeupdater_direct_links.json").write_text(
        json.dumps(all_records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "realmeupdater_direct_urls_flat.json").write_text(
        json.dumps(flat_urls, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = {
        "unique_go_urls": len(unique_go),
        "resolved_ok": ok_count,
        "resolved_errors": err_count,
        "unique_direct_cdn_urls": len(flat_urls),
    }
    print("DONE:", json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
