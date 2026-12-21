"""config.py - API keys, file paths and configuration settings."""
import json
import os
import sys

APP_NAME = "Cheapest Gas Station Finder"
APP_VERSION = "1.0.0"


def _base_dir():
    """Folder next to the .exe when packaged, otherwise next to this file."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


BASE_DIR = _base_dir()
DB_PATH = os.path.join(BASE_DIR, "gas_stations.db")
SETTINGS_PATH = os.path.join(BASE_DIR, "settings.json")
TILE_CACHE_DIR = os.path.join(BASE_DIR, "map_cache")   # map tiles saved for fast reloads

# ---- Opinet API ---------------------------------------------------------
API_BASE = "http://www.opinet.co.kr/api"
REQUEST_TIMEOUT = 10          # seconds
MAX_RESULTS = 20              # lowTop10.do returns at most 20 stations

# Fuel product codes used by Opinet
PRODUCTS = {
    "Gasoline": "B027",
    "Premium": "B034",
    "Diesel": "D047",
    "LPG": "K015",
    "Kerosene": "C004",
}
PRODUCT_NAMES = {v: k for k, v in PRODUCTS.items()}

# Brand codes (POLL_DIV_CD)
BRANDS = {
    "SKE": "SK Energy", "GSC": "GS Caltex", "HDO": "HD Hyundai Oilbank",
    "SOL": "S-OIL", "RTE": "Al-tteul (Budget)", "RTX": "Expressway Al-tteul",
    "NHO": "NH Nonghyup", "ETC": "Independent", "E1G": "E1", "SKG": "SK Gas",
}

# Province (sido) codes - fallback if the area API cannot be reached
SIDO_FALLBACK = {
    "01": "Seoul", "02": "Gyeonggi", "03": "Gangwon", "04": "Chungbuk",
    "05": "Chungnam", "06": "Jeonbuk", "07": "Jeonnam", "08": "Gyeongbuk",
    "09": "Gyeongnam", "10": "Busan", "11": "Jeju", "14": "Daegu",
    "15": "Incheon", "16": "Gwangju", "17": "Daejeon", "18": "Ulsan",
    "19": "Sejong",
}

# Opinet returns KATEC coordinates -> converted to WGS84 (lat/lon) for the map
KATEC_PROJ = ("+proj=tmerc +lat_0=38 +lon_0=128 +k=0.9999 +x_0=400000 "
              "+y_0=600000 +ellps=bessel +units=m "
              "+towgs84=-115.80,474.99,674.11,1.16,-2.31,-1.63,6.43 +no_defs")
MAP_DEFAULT_CENTER = (37.5665, 126.9780)   # Seoul City Hall
MAP_DEFAULT_ZOOM = 11
MAP_STYLES = {
    "Google": "https://mt0.google.com/vt/lyrs=m&hl=en&x={x}&y={y}&z={z}&s=Ga",
    "Light": "https://a.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png",
    "Dark": "https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
}

# ---- User settings (saved next to the app, so they persist) -------------
DEFAULT_SETTINGS = {
    "api_key": os.environ.get("OPINET_API_KEY", ""),
    "product": "B027",
    "sido": "01",
    "sigun": "",
}


def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            settings.update(json.load(f))
    except (OSError, ValueError):
        pass
    if not settings.get("api_key"):
        settings["api_key"] = os.environ.get("OPINET_API_KEY", "")
    return settings


def save_settings(settings):
    try:
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except OSError:
        pass
