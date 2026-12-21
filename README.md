# GasFinder – Cheapest Gas Station Finder (Opinet API)

Python desktop app that finds the cheapest gas stations in any Korean city or district
using the Korea National Oil Corporation **Opinet** open API.

## Files
| File | Role |
|---|---|
| `config.py` | API key, file paths, fuel/brand/region codes, map styles, settings |
| `collector.py` | Calls the Opinet API (areas, cheapest stations, station details, national average) |
| `processor.py` | Cleans data, saves to SQLite (`gas_stations.db`), sorting, filtering, analysis, Korean→English names |
| `app.py` | Modern GUI (CustomTkinter): area search, station cards, map, details, analysis, favorites |

## Features
- Type a letter (e.g. `G` or `강`) → every province / city / district starting with it
- Fuel types: Gasoline, Premium, Diesel, LPG, Kerosene
- Up to 20 cheapest stations per area, shown as ranked cards
- Station details: address, phone, facilities, all fuel prices
- Map with price markers (cheapest / top 5 / others), 3 map styles, open in browser
- Sort (price, name, brand) and filter by station name or neighborhood (dong)
- Summary cards and Analysis tab: cheapest, average, vs national average, 50 L savings, brand chart
- Favorites, CSV export, dark / light mode
- SQLite persistence: last results load instantly after restart
- Fast map: map tiles are cached on disk (`map_cache/`)

## Run from source
```
pip install -r requirements.txt
python app.py
```
Enter your Opinet API key on first launch (or put it in `settings.json`).

## Build the .exe
Windows: double-click `setup_and_build.bat` → `dist\GasFinder.exe`

## Deploy to GitHub (live URL)
1. Create a public repo and upload all files (not `settings.json`).
2. Create a Release (e.g. `v1.0.0`) and attach `GasFinder.exe`.
3. Live URL: `https://github.com/<user>/<repo>/releases/latest`
