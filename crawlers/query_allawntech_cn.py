"""Query ColorOS 16 & 17 CN OTA links from component-ota-cn.allawntech.com/update/v6."""

from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

OTA_DIR = Path(r"F:\真我\bin\固件链接整合\网站\oplus-rom-site-codex-20261025\ota")
sys.path.insert(0, str(OTA_DIR))
import oplus_v6  # noqa: E402

SEEDS_PATH = OTA_DIR / "ota_seeds.json"


def query_model_chain(entry: dict, max_hops: int = 8) -> list[dict]:
    """Chain-query a CN model's OTA seeds to collect ColorOS 16/17 allawntech links."""
    model = entry["型号"]
    brand = entry.get("品牌", "")
    device_name = entry.get("机型", "")
    seeds = entry.get("OTA版本", [])
    if not seeds:
        return []

    # Try latest seeds + oldest seed to trigger multi-hop upgrades to ColorOS 16/17
    probe_seeds = list(dict.fromkeys(seeds[:3] + [seeds[-1]]))
    seen_ota: set[str] = set()
    seen_versions: set[str] = set()
    found: list[dict] = []

    for start_ota in probe_seeds:
        cur = start_ota
        for _ in range(max_hops):
            if not cur or cur in seen_ota:
                break
            seen_ota.add(cur)
            try:
                res = oplus_v6.query_v6(model, cur, "10010111", 1, timeout=20)
            except Exception:
                break

            ver_name = res.get("versionName", "") or ""
            real_os = res.get("realOsVersion", "") or ""
            real_android = res.get("realAndroidVersion", "") or ""
            real_ota = res.get("realOtaVersion", "") or ""

            is_16_17 = (
                "16." in ver_name
                or "17." in ver_name
                or "ColorOS 16" in real_os
                or "ColorOS 17" in real_os
                or "Android 16" in real_android
                or "Android 17" in real_android
            )

            if is_16_17 and ver_name not in seen_versions:
                seen_versions.add(ver_name)
                pkts = []
                for comp in res.get("components", []):
                    pkt = comp.get("componentPackets", {})
                    u = pkt.get("url", "")
                    mu = pkt.get("manualUrl", "")
                    if "component-ota-cn.allawntech.com" in u or "component-ota-cn.allawntech.com" in mu:
                        pkts.append({
                            "componentName": comp.get("componentName", ""),
                            "url": u,
                            "manualUrl": mu,
                            "size": pkt.get("size"),
                            "md5": pkt.get("md5", ""),
                        })
                if pkts:
                    found.append({
                        "brand": brand,
                        "device": device_name,
                        "model": model,
                        "versionName": ver_name,
                        "realOsVersion": real_os,
                        "realAndroidVersion": real_android,
                        "realOtaVersion": real_ota,
                        "securityPatch": res.get("securityPatch", ""),
                        "packets": pkts,
                    })

            if not real_ota or real_ota == cur:
                break
            cur = real_ota
            time.sleep(0.05)

    return found


def main() -> None:
    seeds_data = json.loads(SEEDS_PATH.read_text(encoding="utf-8"))
    models = seeds_data.get("机型", [])
    print(f"[allawntech_cn] querying {len(models)} CN models via update/v6...")

    all_records: list[dict] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(query_model_chain, m): m["型号"] for m in models}
        for idx, fut in enumerate(as_completed(futures), 1):
            try:
                all_records.extend(fut.result())
            except Exception:
                pass
            if idx % 50 == 0:
                print(f"[allawntech_cn] {idx}/{len(models)} models done, found={len(all_records)}")

    # Deduplicate by (model, versionName)
    dedup: dict[tuple[str, str], dict] = {}
    for r in all_records:
        dedup[(r["model"], r["versionName"])] = r
    ordered = sorted(dedup.values(), key=lambda x: (x["brand"], x["model"], x["versionName"]))

    c16 = [r for r in ordered if "16." in r["versionName"] or "16" in r["realOsVersion"]]
    c17 = [r for r in ordered if "17." in r["versionName"] or "17" in r["realOsVersion"]]
    flat_urls = sorted({
        u
        for r in ordered
        for p in r["packets"]
        for u in (p.get("url", ""), p.get("manualUrl", ""))
        if "component-ota-cn.allawntech.com" in u
    })

    out_dir = Path("data/allawntech")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "coloros16_17_cn.json").write_text(json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "coloros16_17_urls.json").write_text(json.dumps(flat_urls, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {
        "models_queried": len(models),
        "total_coloros16_17_builds": len(ordered),
        "coloros16_builds": len(c16),
        "coloros17_builds": len(c17),
        "unique_allawntech_urls": len(flat_urls),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("DONE:", json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
