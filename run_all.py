"""Run full Scrapling crawls for findmyrom.com and realmeupdater.com."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from crawlers.findmyrom_crawler import run_full_crawl as crawl_findmyrom
from crawlers.realmeupdater_crawler import run_full_crawl as crawl_realmeupdater


def main() -> None:
    data_root = Path("data")
    started = datetime.now(timezone.utc).isoformat()
    f_summary = crawl_findmyrom(data_root / "findmyrom", max_workers=8)
    r_summary = crawl_realmeupdater(data_root / "realmeupdater", max_workers=6, fetch_build_details=True)

    manifest = {
        "generated_at_utc": started,
        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "findmyrom": f_summary,
        "realmeupdater": r_summary,
    }
    (data_root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("DONE:", json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
