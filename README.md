# rom-scraper

Full ROM/firmware Scrapling crawlers and crawled datasets for:
- `https://findmyrom.com/`
- `https://realmeupdater.com/`

## Setup & Run

```powershell
pip install -r requirements.txt
python run_all.py
```

## Outputs

- `data/manifest.json`
- `data/findmyrom/` (`findmyrom_brands.json`, `findmyrom_devices.json`, `findmyrom_sitemap_firmware_urls.json`, `findmyrom_summary.json`)
- `data/realmeupdater/` (`realmeupdater_devices.json`, `realmeupdater_archives.json`, `realmeupdater_build_details.json`, `realmeupdater_summary.json`)
