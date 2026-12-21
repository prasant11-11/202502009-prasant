"""processor.py - Cleans data, stores it in SQLite and performs analysis."""
import json
import sqlite3
import statistics
from datetime import datetime

from config import BRANDS, DB_PATH, KATEC_PROJ

try:
    from pyproj import Transformer
    _TRANSFORMER = Transformer.from_crs(KATEC_PROJ, "EPSG:4326", always_xy=True)
except Exception:          # pyproj missing -> map markers are skipped
    _TRANSFORMER = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS areas (
    code TEXT PRIMARY KEY, name TEXT NOT NULL, parent TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS stations (
    uni_id TEXT, prodcd TEXT, area_code TEXT,
    name TEXT, brand TEXT, price REAL,
    address TEXT, new_address TEXT,
    x REAL, y REAL, lat REAL, lon REAL, updated_at TEXT,
    PRIMARY KEY (uni_id, prodcd, area_code)
);
CREATE TABLE IF NOT EXISTS station_details (
    uni_id TEXT PRIMARY KEY, name TEXT, brand TEXT, tel TEXT,
    address TEXT, new_address TEXT, lpg TEXT, car_wash TEXT, maint TEXT,
    cvs TEXT, kpetro TEXT, prices_json TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS search_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, area_code TEXT, prodcd TEXT,
    count INTEGER, min_price REAL, avg_price REAL, max_price REAL,
    searched_at TEXT
);
CREATE TABLE IF NOT EXISTS favorites (
    uni_id TEXT PRIMARY KEY, name TEXT, brand TEXT, address TEXT,
    lat REAL, lon REAL, added_at TEXT
);
CREATE TABLE IF NOT EXISTS national_avg (
    prodcd TEXT PRIMARY KEY, price REAL, diff REAL, trade_dt TEXT
);
"""

SORT_COLUMNS = {"price": "price", "name": "name", "brand": "brand",
                "address": "new_address"}


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def to_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def katec_to_wgs84(x, y):
    if _TRANSFORMER is None or not x or not y:
        return None, None
    lon, lat = _TRANSFORMER.transform(float(x), float(y))
    return round(lat, 6), round(lon, 6)


# ---- Korean -> English (Revised Romanization, simplified) -------------------
_CHO = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj",
        "ch", "k", "t", "p", "h"]
_JUNG = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe",
         "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i"]
_JONG = ["", "k", "k", "k", "n", "n", "n", "t", "l", "k", "m", "l", "l", "l", "p",
         "l", "m", "p", "p", "t", "t", "ng", "t", "t", "k", "t", "p", "t"]
_SUFFIX = {"구": "gu", "시": "si", "군": "gun", "도": "do", "읍": "eup", "면": "myeon"}


def _roman_word(word):
    out, prev = "", ""
    for ch in word:
        code = ord(ch) - 0xAC00
        if not 0 <= code < 11172:
            out, prev = out + ch, ""
            continue
        cho, jung, jong = code // 588, (code % 588) // 28, code % 28
        ini = _CHO[cho]
        if cho == 5 and out:                 # sound rules for initial ㄹ
            if prev == "n":
                out, ini = out[:-1] + "l", "l"
            elif prev == "l":
                ini = "l"
            elif prev in ("ng", "m"):
                ini = "n"
            elif prev == "k":
                out, ini = out[:-1] + "ng", "n"
        out += ini + _JUNG[jung] + _JONG[jong]
        prev = _JONG[jong]
    return out


def romanize(name):
    """'강남구' -> 'Gangnam-gu', '수원시 장안구' -> 'Suwon-si Jangan-gu'."""
    words = []
    for w in (name or "").split():
        if len(w) > 1 and w[-1] in _SUFFIX:
            words.append(f"{_roman_word(w[:-1]).capitalize()}-{_SUFFIX[w[-1]]}")
        else:
            words.append(_roman_word(w).capitalize())
    return " ".join(words)


def brand_name(code):
    return BRANDS.get(code or "", code or "Unknown")


class Database:
    def __init__(self, path=DB_PATH):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        self.conn.close()

    # -- areas -----------------------------------------------------------
    def save_areas(self, rows, parent=""):
        data = [(r["AREA_CD"], r["AREA_NM"], parent) for r in rows
                if r.get("AREA_CD")]
        self.conn.executemany(
            "INSERT OR REPLACE INTO areas(code, name, parent) VALUES (?,?,?)", data)
        self.conn.commit()

    def has_all_districts(self):
        sidos = self.get_areas("")
        if not sidos:
            return False
        n = self.conn.execute("SELECT COUNT(DISTINCT parent) FROM areas "
                              "WHERE parent != ''").fetchone()[0]
        return n >= len(sidos)

    def area_index(self):
        """Every province and district with English names, for the search box."""
        from config import SIDO_FALLBACK
        sidos = {r["code"]: r["name"] for r in self.get_areas("")}
        sido_eng = {c: SIDO_FALLBACK.get(c, romanize(n)) for c, n in sidos.items()}
        index = [{"code": c, "name": n, "eng": sido_eng[c], "parent_eng": "",
                  "is_sido": True} for c, n in sidos.items()]
        for r in self.conn.execute("SELECT code, name, parent FROM areas "
                                   "WHERE parent != '' ORDER BY code"):
            index.append({"code": r["code"], "name": r["name"],
                          "eng": romanize(r["name"]),
                          "parent_eng": sido_eng.get(r["parent"], ""),
                          "is_sido": False})
        return index

    def area_label(self, code):
        for a in self.area_index():
            if a["code"] == code:
                return (f"{a['eng']}, {a['parent_eng']}" if a["parent_eng"]
                        else f"{a['eng']} (whole province)")
        return code

    def get_areas(self, parent=""):
        cur = self.conn.execute(
            "SELECT code, name FROM areas WHERE parent=? ORDER BY code", (parent,))
        return [dict(r) for r in cur]

    # -- stations --------------------------------------------------------
    def save_stations(self, rows, area_code, prodcd):
        """Replace the saved list for this area+fuel with fresh API data."""
        ts = now()
        cleaned = []
        for r in rows:
            x, y = to_float(r.get("GIS_X_COOR")), to_float(r.get("GIS_Y_COOR"))
            lat, lon = katec_to_wgs84(x, y)
            new_adr = (r.get("NEW_ADR") or "").strip()
            cleaned.append((
                r.get("UNI_ID"), prodcd, area_code,
                (r.get("OS_NM") or "").strip(), r.get("POLL_DIV_CD", ""),
                to_float(r.get("PRICE")),
                (r.get("VAN_ADR") or "").strip(), new_adr,
                x, y, lat, lon, ts))
        with self.conn:
            self.conn.execute("DELETE FROM stations WHERE area_code=? AND prodcd=?",
                              (area_code, prodcd))
            self.conn.executemany(
                "INSERT OR REPLACE INTO stations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                cleaned)
        stats = analyze(self.get_stations(area_code, prodcd))
        if stats["count"]:
            with self.conn:
                self.conn.execute(
                    "INSERT INTO search_log(area_code, prodcd, count, min_price, "
                    "avg_price, max_price, searched_at) VALUES (?,?,?,?,?,?,?)",
                    (area_code, prodcd, stats["count"], stats["min"],
                     stats["avg"], stats["max"], ts))
        return len(cleaned)

    def get_stations(self, area_code, prodcd, sort_by="price",
                     ascending=True, keyword=""):
        column = SORT_COLUMNS.get(sort_by, "price")
        order = "ASC" if ascending else "DESC"
        sql = "SELECT * FROM stations WHERE area_code=? AND prodcd=?"
        params = [area_code, prodcd]
        if keyword:
            sql += " AND (name LIKE ? OR address LIKE ? OR new_address LIKE ?)"
            params += [f"%{keyword}%"] * 3
        sql += f" ORDER BY {column} {order}, price ASC"
        return [dict(r) for r in self.conn.execute(sql, params)]

    def last_search(self):
        row = self.conn.execute(
            "SELECT area_code, prodcd FROM search_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None

    # -- station detail --------------------------------------------------
    def save_detail(self, d):
        prices = [{"prodcd": p.get("PRODCD"), "price": to_float(p.get("PRICE")),
                   "date": p.get("TRADE_DT", ""), "time": p.get("TRADE_TM", "")}
                  for p in d.get("OIL_PRICE", []) or []]
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO station_details VALUES "
                "(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (d.get("UNI_ID"), d.get("OS_NM"), d.get("POLL_DIV_CO"),
                 d.get("TEL"), d.get("VAN_ADR"), d.get("NEW_ADR"),
                 d.get("LPG_YN"), d.get("CAR_WASH_YN"), d.get("MAINT_YN"),
                 d.get("CVS_YN"), d.get("KPETRO_YN"),
                 json.dumps(prices, ensure_ascii=False), now()))

    def get_detail(self, uni_id):
        row = self.conn.execute("SELECT * FROM station_details WHERE uni_id=?",
                                (uni_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["prices"] = json.loads(d.pop("prices_json") or "[]")
        return d

    # -- favorites -------------------------------------------------------
    def add_favorite(self, s):
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO favorites VALUES (?,?,?,?,?,?,?)",
                (s["uni_id"], s["name"], s["brand"],
                 s.get("new_address") or s.get("address"), s.get("lat"),
                 s.get("lon"), now()))

    def remove_favorite(self, uni_id):
        with self.conn:
            self.conn.execute("DELETE FROM favorites WHERE uni_id=?", (uni_id,))

    def is_favorite(self, uni_id):
        return self.conn.execute("SELECT 1 FROM favorites WHERE uni_id=?",
                                 (uni_id,)).fetchone() is not None

    def get_favorites(self, prodcd):
        cur = self.conn.execute(
            "SELECT f.*, (SELECT price FROM stations s WHERE s.uni_id=f.uni_id "
            "AND s.prodcd=? ORDER BY updated_at DESC LIMIT 1) AS price "
            "FROM favorites f ORDER BY added_at DESC", (prodcd,))
        return [dict(r) for r in cur]

    # -- national average / history -------------------------------------
    def save_national_avg(self, rows):
        with self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO national_avg VALUES (?,?,?,?)",
                [(r.get("PRODCD"), to_float(r.get("PRICE")),
                  to_float(r.get("DIFF")), r.get("TRADE_DT", "")) for r in rows])

    def get_national_avg(self, prodcd):
        row = self.conn.execute("SELECT * FROM national_avg WHERE prodcd=?",
                                (prodcd,)).fetchone()
        return dict(row) if row else None

    def price_history(self, area_code, prodcd, limit=10):
        cur = self.conn.execute(
            "SELECT searched_at, min_price, avg_price, max_price FROM search_log "
            "WHERE area_code=? AND prodcd=? ORDER BY id DESC LIMIT ?",
            (area_code, prodcd, limit))
        return [dict(r) for r in cur][::-1]


def export_csv(stations, path):
    import csv
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Rank", "Station", "Brand", "Price (KRW/L)", "Address",
                    "Latitude", "Longitude", "Updated"])
        for i, s in enumerate(stations, 1):
            w.writerow([i, s["name"], brand_name(s["brand"]), s["price"],
                        s["new_address"] or s["address"], s["lat"], s["lon"],
                        s["updated_at"]])


# ---- analysis ---------------------------------------------------------------
def analyze(stations, national_avg=None, tank_litres=50):
    prices = [s["price"] for s in stations if s.get("price")]
    if not prices:
        return {"count": 0}
    cheapest = min(stations, key=lambda s: s["price"] or float("inf"))
    brands = {}
    for s in stations:
        name = brand_name(s.get("brand"))
        brands[name] = brands.get(name, 0) + 1
    result = {
        "count": len(prices),
        "min": min(prices), "max": max(prices),
        "avg": round(statistics.mean(prices), 1),
        "median": statistics.median(prices),
        "spread": max(prices) - min(prices),
        "tank_saving": round((max(prices) - min(prices)) * tank_litres),
        "tank_litres": tank_litres,
        "cheapest": cheapest,
        "brands": dict(sorted(brands.items(), key=lambda kv: -kv[1])),
    }
    if national_avg:
        result["national_avg"] = national_avg
        result["vs_national"] = round(result["avg"] - national_avg, 1)
    return result
