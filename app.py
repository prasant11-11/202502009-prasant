"""app.py - GUI (CustomTkinter) and the main execution flow."""
import hashlib
import io
import json
import os
import tempfile
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox

import customtkinter as ctk
import requests
from requests.adapters import HTTPAdapter

import config
from collector import OpinetCollector
from processor import Database, analyze, brand_name, export_csv

try:
    import tkintermapview
except ImportError:
    tkintermapview = None

# ---- look & feel ------------------------------------------------------------
FONT = "Malgun Gothic"                      # shows Korean names correctly on Windows
BG = ("#eef1f6", "#0d111a")
SIDEBAR = ("#ffffff", "#131824")
CARD = ("#ffffff", "#1a2030")
CARD_ALT = ("#f1f5f9", "#222a3d")
BORDER = ("#e2e8f0", "#262f45")
TEXT = ("#0f172a", "#e8ecf4")
MUTED = ("#64748b", "#8b95a9")
ACCENT, ACCENT_DARK = "#10b981", "#059669"
BLUE, AMBER, RED = "#3b82f6", "#f59e0b", "#ef4444"
BRAND_COLORS = {"SKE": "#ef4444", "GSC": "#0ea5e9", "HDO": "#2563eb", "SOL": "#f59e0b",
                "RTE": "#8b5cf6", "RTX": "#8b5cf6", "NHO": "#16a34a", "E1G": "#dc2626",
                "SKG": "#ef4444"}
SORTS = {"Price ↑": ("price", True), "Price ↓": ("price", False),
         "Name": ("name", True), "Brand": ("brand", True)}
FACILITIES = [("car_wash", "🚗 Car wash"), ("maint", "🔧 Repair"),
              ("cvs", "🏪 Store"), ("kpetro", "✔ Certified")]

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("green")


# ---- faster map: shared connection + tiles saved on disk --------------------
_tile_session = requests.Session()
_tile_session.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=32))

if tkintermapview:
    class FastMapView(tkintermapview.TkinterMapView):
        """Re-uses one HTTP connection pool and caches every tile on disk, so a map
        area that was seen once loads instantly the next time."""

        def request_image_from_server(self, tile_server, zoom, x, y):
            url = (tile_server.replace("{x}", str(x)).replace("{y}", str(y))
                   .replace("{z}", str(zoom)))
            key = hashlib.md5(url.encode()).hexdigest()
            path = os.path.join(config.TILE_CACHE_DIR, key[:2], key + ".png")
            try:
                with open(path, "rb") as f:
                    return io.BytesIO(f.read())
            except OSError:
                pass
            resp = _tile_session.get(url, headers={"User-Agent": self.user_agent},
                                     timeout=10)
            resp.raise_for_status()
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(resp.content)
            except OSError:
                pass
            return io.BytesIO(resp.content)


class GasFinderApp(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BG)
        self.title(f"GasFinder – {config.APP_NAME}")
        self.geometry("1440x880")
        self.minsize(1220, 740)

        self.settings = config.load_settings()
        self.db = Database()
        self.collector = OpinetCollector(self.settings["api_key"])
        self.area_code = None
        self.stations, self.all_stations, self.area_index, self.matches = [], [], [], []
        self.rank_of = {}
        self.selected_id = None
        self.cards, self.markers = {}, {}
        self.busy = 0
        self._filter_job = None

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self._build_main()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self.startup)

    def font(self, size=13, weight="normal"):
        return ctk.CTkFont(family=FONT, size=size, weight=weight)

    def section(self, parent, text):
        return ctk.CTkLabel(parent, text=text, font=self.font(11, "bold"),
                            text_color=MUTED, anchor="w")

    # ================================================================ sidebar
    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, width=300, corner_radius=0, fg_color=SIDEBAR)
        sb.grid(row=0, column=0, sticky="nsew")
        sb.grid_propagate(False)
        sb.grid_columnconfigure(0, weight=1)
        sb.grid_rowconfigure(4, weight=1)

        logo = ctk.CTkFrame(sb, fg_color="transparent")
        logo.grid(row=0, column=0, padx=20, pady=(24, 18), sticky="w")
        ctk.CTkLabel(logo, text="⛽", width=44, height=44, corner_radius=12,
                     fg_color=ACCENT, text_color="white",
                     font=self.font(22)).grid(row=0, column=0, rowspan=2, padx=(0, 12))
        ctk.CTkLabel(logo, text="GasFinder", font=self.font(22, "bold"),
                     text_color=TEXT).grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(logo, text="Cheapest fuel in Korea", font=self.font(12),
                     text_color=MUTED).grid(row=1, column=1, sticky="w")

        self.section(sb, "FIND A CITY OR DISTRICT").grid(row=1, column=0, padx=20,
                                                          sticky="ew")
        entry = ctk.CTkEntry(sb, height=40,
                             corner_radius=10, border_color=BORDER,
                             placeholder_text="🔍  Type a letter, e.g. G or 강",
                             font=self.font(13))
        entry.grid(row=2, column=0, padx=20, pady=(6, 4), sticky="ew")
        self.search_entry = entry
        entry.bind("<KeyRelease>", lambda e: self.update_suggestions())
        entry.bind("<Return>", lambda e: self.matches and
                   self.select_area(self.matches[0]["code"]))
        self.sugg_title = ctk.CTkLabel(sb, text="", font=self.font(11),
                                       text_color=MUTED, anchor="w")
        self.sugg_title.grid(row=3, column=0, padx=22, sticky="ew")
        self.sugg = ctk.CTkScrollableFrame(sb, fg_color="transparent")
        self.sugg.grid(row=4, column=0, padx=12, pady=(0, 8), sticky="nsew")

        prefs = ctk.CTkFrame(sb, fg_color="transparent")
        prefs.grid(row=5, column=0, padx=20, pady=(4, 0), sticky="ew")
        prefs.grid_columnconfigure(0, weight=1)
        self.section(prefs, "APPEARANCE").grid(row=0, column=0, sticky="ew")
        self.theme_seg = ctk.CTkSegmentedButton(prefs, values=["Dark", "Light"],
                                                command=self.set_theme,
                                                font=self.font(12))
        self.theme_seg.set("Dark")
        self.theme_seg.grid(row=1, column=0, sticky="ew", pady=(4, 10))
        self.section(prefs, "MAP STYLE").grid(row=2, column=0, sticky="ew")
        self.style_seg = ctk.CTkSegmentedButton(prefs, values=list(config.MAP_STYLES),
                                                command=self.set_map_style,
                                                font=self.font(12))
        self.style_seg.set(self.settings.get("map_style", "Google"))
        self.style_seg.grid(row=3, column=0, sticky="ew", pady=(4, 10))

        tools = ctk.CTkFrame(sb, fg_color="transparent")
        tools.grid(row=6, column=0, padx=20, pady=(4, 6), sticky="ew")
        tools.grid_columnconfigure((0, 1), weight=1)
        for col, (text, cmd) in enumerate([("⬇  Export CSV", self.export),
                                           ("🔑  API key", self.ask_api_key)]):
            ctk.CTkButton(tools, text=text, height=34, corner_radius=10,
                          fg_color=CARD_ALT, hover_color=BORDER, text_color=TEXT,
                          font=self.font(12), command=cmd).grid(
                row=0, column=col, padx=(0 if col else 0, 4 if col == 0 else 0),
                sticky="ew")
        ctk.CTkLabel(sb, text=f"v{config.APP_VERSION} · data: Opinet (KNOC)",
                     font=self.font(10), text_color=MUTED).grid(row=7, column=0,
                                                                pady=(4, 14))

    # =================================================================== main
    def _build_main(self):
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=22, pady=(18, 10))
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(3, weight=1)

        # header
        head = ctk.CTkFrame(main, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        head.grid_columnconfigure(0, weight=1)
        self.title_lbl = ctk.CTkLabel(head, text="Welcome 👋", font=self.font(26, "bold"),
                                      text_color=TEXT, anchor="w")
        self.title_lbl.grid(row=0, column=0, sticky="w")
        self.subtitle_lbl = ctk.CTkLabel(
            head, text="Type a letter on the left and pick a city or district.",
            font=self.font(13), text_color=MUTED, anchor="w")
        self.subtitle_lbl.grid(row=1, column=0, sticky="w")
        self.refresh_btn = ctk.CTkButton(head, text="⟳  Refresh prices", height=40,
                                         corner_radius=10, fg_color=ACCENT,
                                         hover_color=ACCENT_DARK, font=self.font(13, "bold"),
                                         command=self.search)
        self.refresh_btn.grid(row=0, column=1, rowspan=2, sticky="e")
        self.progress = ctk.CTkProgressBar(head, mode="indeterminate", height=4,
                                           progress_color=ACCENT)
        self.progress.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.progress.grid_remove()

        # fuel chips
        self.fuel_seg = ctk.CTkSegmentedButton(main, values=list(config.PRODUCTS),
                                               height=34, font=self.font(13, "bold"),
                                               command=lambda v: self.on_fuel_change())
        self.fuel_seg.set(config.PRODUCT_NAMES.get(self.settings["product"], "Gasoline"))
        self.fuel_seg.grid(row=1, column=0, sticky="w", pady=(12, 12))

        # stat cards
        cards = ctk.CTkFrame(main, fg_color="transparent")
        cards.grid(row=2, column=0, sticky="ew")
        self.stat = {}
        for i, (key, icon, title, color) in enumerate([
                ("min", "🏆", "Cheapest price", ACCENT), ("avg", "📊", "Area average", BLUE),
                ("nat", "📍", "vs national avg", AMBER),
                ("save", "💰", "Save on a 50 L fill-up", ACCENT)]):
            cards.grid_columnconfigure(i, weight=1, uniform="cards")
            c = ctk.CTkFrame(cards, fg_color=CARD, corner_radius=14, border_width=1,
                             border_color=BORDER)
            c.grid(row=0, column=i, padx=(0 if i == 0 else 6, 0), sticky="ew")
            c.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(c, text=icon, width=40, height=40, corner_radius=10,
                         fg_color=CARD_ALT, font=self.font(18)).grid(
                row=0, column=0, rowspan=2, padx=(14, 10), pady=14)
            ctk.CTkLabel(c, text=title, font=self.font(12), text_color=MUTED,
                         anchor="w").grid(row=0, column=1, sticky="sw", pady=(12, 0))
            val = ctk.CTkLabel(c, text="—", font=self.font(22, "bold"), text_color=TEXT,
                               anchor="w")
            val.grid(row=1, column=1, sticky="nw", pady=(0, 12))
            note = ctk.CTkLabel(c, text="", font=self.font(11), text_color=color,
                                anchor="e")
            note.grid(row=0, column=2, rowspan=2, padx=14, sticky="e")
            self.stat[key] = (val, note)

        # tabs
        self.tabs = ctk.CTkTabview(main, fg_color=CARD, corner_radius=16,
                                   border_width=1, border_color=BORDER,
                                   segmented_button_selected_color=ACCENT,
                                   segmented_button_selected_hover_color=ACCENT_DARK,
                                   command=self.on_tab_change)
        self.tabs.grid(row=3, column=0, sticky="nsew", pady=(14, 0))
        for name in ("Stations", "Analysis", "Favorites"):
            self.tabs.add(name)
        self._build_stations_tab(self.tabs.tab("Stations"))
        self._build_analysis_tab(self.tabs.tab("Analysis"))
        self._build_favorites_tab(self.tabs.tab("Favorites"))

        self.status = ctk.CTkLabel(main, text="Ready", anchor="w", font=self.font(11),
                                   text_color=MUTED)
        self.status.grid(row=4, column=0, sticky="ew", pady=(6, 0))

    def _build_stations_tab(self, tab):
        tab.grid_columnconfigure(0, weight=0, minsize=440)
        tab.grid_columnconfigure(1, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        # left: list of station cards
        left = ctk.CTkFrame(tab, fg_color="transparent", width=440)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(left, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        bar.grid_columnconfigure(0, weight=1)
        self.filter_entry = ctk.CTkEntry(bar, height=32, corner_radius=8,
                                         placeholder_text="🔍 Filter by name or dong…",
                                         border_color=BORDER, font=self.font(12))
        self.filter_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.filter_entry.bind("<KeyRelease>", lambda e: self._debounced_refresh())
        self.sort_seg = ctk.CTkSegmentedButton(bar, values=list(SORTS), height=32,
                                               font=self.font(11),
                                               command=lambda v: self.refresh_view())
        self.sort_seg.set("Price ↑")
        self.sort_seg.grid(row=0, column=1)
        self.list_frame = ctk.CTkScrollableFrame(left, fg_color="transparent")
        self.list_frame.grid(row=1, column=0, sticky="nsew")

        # right: map + details
        right = ctk.CTkFrame(tab, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)
        mbar = ctk.CTkFrame(right, fg_color="transparent")
        mbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        for text, color in [("●  Cheapest", ACCENT), ("●  Top 5", BLUE),
                            ("●  Others", AMBER)]:
            ctk.CTkLabel(mbar, text=text, text_color=color,
                         font=self.font(12, "bold")).pack(side="left", padx=(0, 14))
        ctk.CTkButton(mbar, text="🌐  Open in browser", height=30, corner_radius=8,
                      fg_color=CARD_ALT, hover_color=BORDER, text_color=TEXT,
                      font=self.font(12), command=self.open_browser_map).pack(side="right")
        if tkintermapview:
            self.map = FastMapView(right, corner_radius=0)
            self.map.grid(row=1, column=0, sticky="nsew")
            self.map.set_tile_server(config.MAP_STYLES[self.style_seg.get()], max_zoom=19)
            self.map.set_position(*config.MAP_DEFAULT_CENTER)
            self.map.set_zoom(config.MAP_DEFAULT_ZOOM)
        else:
            self.map = None
            ctk.CTkLabel(right, text="Map library missing").grid(row=1, column=0)

        det = ctk.CTkFrame(right, fg_color=CARD_ALT, corner_radius=14)
        det.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        det.grid_columnconfigure(0, weight=1)
        self.det_name = ctk.CTkLabel(det, text="Select a station",
                                     font=self.font(16, "bold"), text_color=TEXT, anchor="w")
        self.det_name.grid(row=0, column=0, sticky="w", padx=16, pady=(12, 0))
        self.det_info = ctk.CTkLabel(det, text="Click a card or a map marker to see "
                                               "address, phone, facilities and prices.",
                                     font=self.font(12), text_color=MUTED, anchor="w",
                                     justify="left", wraplength=560)
        self.det_info.grid(row=1, column=0, sticky="w", padx=16)
        self.det_chips = ctk.CTkFrame(det, fg_color="transparent")
        self.det_chips.grid(row=2, column=0, sticky="w", padx=12, pady=(6, 12))
        self.det_price = ctk.CTkLabel(det, text="", font=self.font(26, "bold"),
                                      text_color=ACCENT)
        self.det_price.grid(row=0, column=1, rowspan=2, padx=16, pady=(10, 0), sticky="e")
        btns = ctk.CTkFrame(det, fg_color="transparent")
        btns.grid(row=2, column=1, padx=12, pady=(0, 12), sticky="e")
        self.fav_btn = ctk.CTkButton(btns, text="☆  Favorite", width=110, height=32,
                                     corner_radius=8, fg_color=AMBER, hover_color="#d97706",
                                     text_color="white", font=self.font(12, "bold"),
                                     command=self.toggle_favorite)
        self.fav_btn.pack(side="left", padx=4)
        ctk.CTkButton(btns, text="📋  Copy address", width=130, height=32, corner_radius=8,
                      fg_color=CARD, hover_color=BORDER, text_color=TEXT,
                      font=self.font(12), command=self.copy_address).pack(side="left")

    def _build_analysis_tab(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)
        self.analysis_lbl = ctk.CTkLabel(tab, text="", font=self.font(13), text_color=TEXT,
                                         justify="left", anchor="w", wraplength=1000)
        self.analysis_lbl.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 4))
        self.chart = tk.Canvas(tab, highlightthickness=0, bd=0)
        self.chart.grid(row=1, column=0, sticky="nsew", padx=8, pady=8)
        self.chart.bind("<Configure>", lambda e: self.draw_chart())

    def _build_favorites_tab(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(0, weight=1)
        self.fav_frame = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        self.fav_frame.grid(row=0, column=0, sticky="nsew")

    # ================================================================ helpers
    def run_bg(self, func, on_done, *args, quiet=False):
        """Network work runs in a thread so the window never freezes."""
        self.busy += 1
        self.progress.grid()
        self.progress.start()
        self.refresh_btn.configure(state="disabled")
        self.set_status("Loading data from Opinet…")

        def worker():
            try:
                result, error = func(*args), None
            except Exception as e:
                result, error = None, e
            self.after(0, lambda: self._bg_done(on_done, result, error, quiet))
        threading.Thread(target=worker, daemon=True).start()

    def _bg_done(self, on_done, result, error, quiet):
        self.busy -= 1
        if self.busy <= 0:
            self.busy = 0
            self.progress.stop()
            self.progress.grid_remove()
            self.refresh_btn.configure(state="normal")
        if error:
            self.set_status(f"⚠  {error}")
            if not quiet:
                messagebox.showwarning("GasFinder", str(error))
            return
        on_done(result)

    def set_status(self, text):
        self.status.configure(text=text)

    def prodcd(self):
        return config.PRODUCTS.get(self.fuel_seg.get(), "B027")

    def bind_click(self, widgets, callback):
        for w in widgets:
            w.bind("<Button-1>", lambda e: callback())
            try:
                w.configure(cursor="hand2")
            except (tk.TclError, ValueError):
                pass

    def clear(self, frame):
        for w in frame.winfo_children():
            w.destroy()

    # ================================================================ startup
    def startup(self):
        self.area_index = self.db.area_index()
        if not self.area_index:
            self.area_index = [{"code": c, "name": n, "eng": n, "parent_eng": "",
                                "is_sido": True} for c, n in config.SIDO_FALLBACK.items()]
        self.update_suggestions()
        if not self.settings["api_key"]:
            self.ask_api_key()
        if self.settings["api_key"] and not self.db.has_all_districts():
            self.run_bg(self.collector.get_all_areas, self.on_areas_loaded, quiet=True)
        if self.settings["api_key"] and not self.db.get_national_avg(self.prodcd()):
            self.run_bg(self.collector.get_national_average, self.on_national_avg,
                        quiet=True)
        last = self.db.last_search()
        if last:
            self.fuel_seg.set(config.PRODUCT_NAMES.get(last["prodcd"], "Gasoline"))
            self.select_area(last["area_code"], search=False)
        else:
            self.render_list()

    def on_areas_loaded(self, data):
        for parent, rows in data.items():
            self.db.save_areas(rows, parent)
        self.area_index = self.db.area_index()
        self.update_suggestions()
        self.set_status(f"✔  {len(self.area_index)} cities and districts ready.")

    def on_national_avg(self, rows):
        self.db.save_national_avg(rows)
        self.update_stats()
        self.update_analysis()

    def ask_api_key(self):
        key = ctk.CTkInputDialog(title="Opinet API key",
                                 text="Enter your Opinet API key\n"
                                      "(opinet.co.kr → Customer Center → Open API)"
                                 ).get_input()
        if not key:
            return
        self.settings["api_key"] = key.strip()
        config.save_settings(self.settings)
        self.collector = OpinetCollector(self.settings["api_key"])
        self.set_status("✔  API key saved.")
        if not self.db.has_all_districts():
            self.run_bg(self.collector.get_all_areas, self.on_areas_loaded, quiet=True)

    # ======================================================== area search box
    def update_suggestions(self):
        q = self.search_entry.get().strip()
        ql = q.lower()
        if not q:
            matches = [a for a in self.area_index if a["is_sido"]]
            self.sugg_title.configure(text="All provinces – or type to search")
        else:
            matches = [a for a in self.area_index
                       if a["eng"].lower().startswith(ql) or a["name"].startswith(q)
                       or any(w.lower().startswith(ql) for w in a["eng"].split(" ")[1:])]
            self.sugg_title.configure(text=f"{len(matches)} result(s) for “{q}”")
        matches.sort(key=lambda a: (not a["is_sido"], a["eng"]))
        self.matches = matches[:60]
        self.clear(self.sugg)
        for a in self.matches:
            sub = "Whole province" if a["is_sido"] else a["parent_eng"]
            row = ctk.CTkFrame(self.sugg, fg_color="transparent", corner_radius=8)
            row.pack(fill="x", pady=1)
            row.grid_columnconfigure(1, weight=1)
            icon = ctk.CTkLabel(row, text="🏙" if a["is_sido"] else "📍", width=26,
                                font=self.font(13))
            icon.grid(row=0, column=0, rowspan=2, padx=(6, 4), pady=4)
            name = ctk.CTkLabel(row, text=f"{a['eng']}  ·  {a['name']}", anchor="w",
                                font=self.font(13, "bold"), text_color=TEXT)
            name.grid(row=0, column=1, sticky="w", pady=(4, 0))
            subl = ctk.CTkLabel(row, text=sub, anchor="w", font=self.font(11),
                                text_color=MUTED)
            subl.grid(row=1, column=1, sticky="w", pady=(0, 4))
            widgets = (row, icon, name, subl)
            self.bind_click(widgets, lambda c=a["code"]: self.select_area(c))
            for w in widgets:
                w.bind("<Enter>", lambda e, r=row: r.configure(fg_color=CARD_ALT))
                w.bind("<Leave>", lambda e, r=row: r.configure(fg_color="transparent"))
        if q and not matches:
            ctk.CTkLabel(self.sugg, text="No city or district starts with that.",
                         font=self.font(12), text_color=MUTED).pack(pady=10)

    def select_area(self, code, search=True):
        self.area_code = code
        self.selected_id = None
        self.title_lbl.configure(text=self.db.area_label(code))
        self.settings.update(sido=code[:2], sigun=code if len(code) > 2 else "")
        config.save_settings(self.settings)
        if search and self.settings["api_key"]:
            self.search()
        else:
            self.refresh_view(fit=True)

    # ================================================================= search
    def on_fuel_change(self):
        self.settings["product"] = self.prodcd()
        config.save_settings(self.settings)
        if not self.area_code:
            return
        if not self.db.get_stations(self.area_code, self.prodcd()) and self.settings["api_key"]:
            self.search()
        else:
            self.refresh_view(fit=True)

    def search(self):
        if not self.area_code:
            messagebox.showinfo("GasFinder", "Pick a city or district on the left first.")
            return
        area, prodcd = self.area_code, self.prodcd()

        def done(rows):
            n = self.db.save_stations(rows, area, prodcd)
            self.refresh_view(fit=True)
            self.set_status(f"✔  {n} stations loaded and saved to the local database.")
        self.run_bg(self.collector.get_cheapest_stations, done, area, prodcd)

    def _debounced_refresh(self):
        if self._filter_job:
            self.after_cancel(self._filter_job)
        self._filter_job = self.after(250, self.refresh_view)

    def refresh_view(self, fit=False):
        if not self.area_code:
            return
        key, asc = SORTS[self.sort_seg.get()]
        # all stations of the area (ranks, cheapest, stats) + the filtered view
        self.all_stations = self.db.get_stations(self.area_code, self.prodcd())
        self.rank_of = {s["uni_id"]: i for i, s in enumerate(self.all_stations, 1)}
        self.stations = self.db.get_stations(self.area_code, self.prodcd(), key, asc,
                                             self.filter_entry.get().strip())
        if self.all_stations:
            self.subtitle_lbl.configure(
                text=f"{self.fuel_seg.get()} · {len(self.all_stations)} stations · "
                     f"updated {self.all_stations[0]['updated_at']}")
        else:
            self.subtitle_lbl.configure(text=f"{self.fuel_seg.get()} · no saved data – "
                                             "press Refresh prices")
        self.render_list()
        self.update_map(fit)
        self.update_stats()
        self.update_analysis()
        self.render_favorites()

    # ========================================================== station cards
    def render_list(self):
        self.clear(self.list_frame)
        self.cards = {}
        if not self.stations:
            msg = ("No stations yet.\nPick a city or district on the left."
                   if not self.area_code else "No stations match.\nPress “Refresh prices”.")
            ctk.CTkLabel(self.list_frame, text=msg, font=self.font(13),
                         text_color=MUTED, justify="center").pack(pady=60)
            return
        cheapest = self.all_stations[0]["price"]
        for s in self.stations:
            self.cards[s["uni_id"]] = self.station_card(s, self.rank_of[s["uni_id"]],
                                                        s["price"] == cheapest)

    def station_card(self, s, rank, best):
        sel = s["uni_id"] == self.selected_id
        card = ctk.CTkFrame(self.list_frame, fg_color=CARD_ALT, corner_radius=12,
                            border_width=2, border_color=ACCENT if sel else CARD_ALT)
        card.pack(fill="x", padx=2, pady=4)
        card.grid_columnconfigure(1, weight=1)
        badge = ctk.CTkLabel(card, text=str(rank), width=32, height=32, corner_radius=16,
                             fg_color=ACCENT if best else BORDER,
                             text_color="white" if best else TEXT,
                             font=self.font(13, "bold"))
        badge.grid(row=0, column=0, rowspan=2, padx=(12, 10), pady=12)
        star = "★ " if self.db.is_favorite(s["uni_id"]) else ""
        name = ctk.CTkLabel(card, text=star + s["name"], font=self.font(14, "bold"),
                            text_color=TEXT, anchor="w")
        name.grid(row=0, column=1, sticky="sw", pady=(10, 0))
        meta = ctk.CTkFrame(card, fg_color="transparent")
        meta.grid(row=1, column=1, sticky="nw", pady=(2, 10))
        chip = ctk.CTkLabel(meta, text=f" {brand_name(s['brand'])} ", height=18,
                            corner_radius=6, fg_color=BRAND_COLORS.get(s["brand"], "#64748b"),
                            text_color="white", font=self.font(10, "bold"))
        chip.pack(side="left")
        addr = (s["new_address"] or s["address"] or "").replace("  ", " ")
        addr_lbl = ctk.CTkLabel(meta, text="  " + (addr[:34] + "…" if len(addr) > 35 else addr),
                                font=self.font(11), text_color=MUTED)
        addr_lbl.pack(side="left")
        price = ctk.CTkLabel(card, text=f"₩{s['price']:,.0f}", font=self.font(18, "bold"),
                             text_color=ACCENT if best else TEXT)
        price.grid(row=0, column=2, padx=14, pady=(10, 0), sticky="se")
        tag = ctk.CTkLabel(card, text="CHEAPEST" if best else "per litre",
                           font=self.font(10, "bold" if best else "normal"),
                           text_color=ACCENT if best else MUTED)
        tag.grid(row=1, column=2, padx=14, pady=(0, 10), sticky="ne")
        self.bind_click((card, badge, name, meta, chip, addr_lbl, price, tag),
                        lambda: self.select_station(s["uni_id"]))
        return card

    # ================================================================ details
    def station_by_id(self, uid):
        return next((s for s in self.stations if s["uni_id"] == uid), None)

    def select_station(self, uid, from_map=False):
        s = self.station_by_id(uid)
        if not s:
            return
        old = self.cards.get(self.selected_id)
        if old and old.winfo_exists():
            old.configure(border_color=CARD_ALT)
        self.selected_id = uid
        card = self.cards.get(uid)
        if card:
            card.configure(border_color=ACCENT)
            if from_map:
                self.scroll_to_card(card)
        self.highlight_marker(uid)
        if self.map and s.get("lat"):
            self.map.set_position(s["lat"], s["lon"])
            if self.map.zoom < 14:
                self.map.set_zoom(15)
        cached = self.db.get_detail(uid)
        self.show_detail(s, cached)
        if not cached and self.settings["api_key"]:
            def done(d):
                if d:
                    self.db.save_detail(d)
                if self.selected_id == uid:
                    self.show_detail(s, self.db.get_detail(uid))
            self.run_bg(self.collector.get_station_detail, done, uid, quiet=True)

    def scroll_to_card(self, card):
        try:
            canvas = self.list_frame._parent_canvas
            self.update_idletasks()
            total = self.list_frame.winfo_height()
            if total > 0:
                canvas.yview_moveto(max(card.winfo_y() - 10, 0) / total)
        except (AttributeError, tk.TclError):
            pass

    def show_detail(self, s, d):
        self.det_name.configure(text=s["name"])
        self.det_price.configure(text=f"₩{s['price']:,.0f}")
        info = [f"{brand_name(s['brand'])}  ·  {s['new_address'] or s['address'] or '-'}"]
        if d:
            info.append(f"☎  {d.get('tel') or '-'}     🕘  Hours: not provided by Opinet")
            prices = "   ".join(f"{config.PRODUCT_NAMES.get(p['prodcd'], p['prodcd'])} "
                                f"₩{p['price']:,.0f}" for p in d["prices"])
            if prices:
                info.append("⛽  " + prices)
        elif self.settings["api_key"]:
            info.append("Loading details…")
        self.det_info.configure(text="\n".join(info))
        self.clear(self.det_chips)
        if d:
            for key, label in FACILITIES:
                yes = d.get(key) == "Y"
                ctk.CTkLabel(self.det_chips, text=f" {label} ", height=24, corner_radius=8,
                             fg_color=ACCENT if yes else BORDER,
                             text_color="white" if yes else MUTED,
                             font=self.font(11, "bold" if yes else "normal")).pack(
                    side="left", padx=4)
        fav = self.db.is_favorite(s["uni_id"])
        self.fav_btn.configure(text="★  Saved" if fav else "☆  Favorite")

    def toggle_favorite(self):
        s = self.station_by_id(self.selected_id)
        if not s:
            return
        if self.db.is_favorite(s["uni_id"]):
            self.db.remove_favorite(s["uni_id"])
            self.set_status("Removed from favorites.")
        else:
            self.db.add_favorite(s)
            self.set_status("★  Added to favorites.")
        self.show_detail(s, self.db.get_detail(s["uni_id"]))
        self.render_list()
        self.render_favorites()

    def copy_address(self):
        s = self.station_by_id(self.selected_id)
        if s:
            self.clipboard_clear()
            self.clipboard_append(s["new_address"] or s["address"])
            self.set_status("📋  Address copied.")

    # ==================================================================== map
    def set_map_style(self, name):
        self.settings["map_style"] = name
        config.save_settings(self.settings)
        if self.map:
            self.map.set_tile_server(config.MAP_STYLES[name], max_zoom=19)

    def marker_color(self, s, rank):
        return ACCENT if rank == 1 else BLUE if rank <= 5 else AMBER

    def update_map(self, fit=False):
        if not self.map:
            return
        self.map.delete_all_marker()
        self.markers = {}
        pts = [s for s in self.stations if s.get("lat") and s.get("lon")]
        if not pts:
            return
        for s in pts:
            rank = self.rank_of[s["uni_id"]]
            color = self.marker_color(s, rank)
            self.markers[s["uni_id"]] = self.map.set_marker(
                s["lat"], s["lon"], text=f"₩{s['price']:,.0f}" if rank <= 5 else "",
                data=s["uni_id"], font=(FONT, 10, "bold"), text_color=color,
                marker_color_circle="white", marker_color_outside=color,
                command=lambda m: self.select_station(m.data, from_map=True))
        if self.selected_id in self.markers:
            self.highlight_marker(self.selected_id)
        if fit:
            self.after(120, lambda: self.fit_map(pts))

    def highlight_marker(self, uid):
        for mid, m in self.markers.items():
            s = self.station_by_id(mid)
            if not s:
                continue
            if mid == uid:
                m.set_text(f"{s['name'][:14]}  ₩{s['price']:,.0f}")
            else:
                m.set_text(f"₩{s['price']:,.0f}" if self.rank_of[mid] <= 5 else "")

    def fit_map(self, pts):
        lats, lons = [p["lat"] for p in pts], [p["lon"] for p in pts]
        if max(lats) - min(lats) < 0.003 and max(lons) - min(lons) < 0.003:
            self.map.set_position(lats[0], lons[0])
            self.map.set_zoom(15)
            return
        pad = 0.008
        try:
            self.map.fit_bounding_box((max(lats) + pad, min(lons) - pad),
                                      (min(lats) - pad, max(lons) + pad))
        except Exception:
            self.map.set_position(sum(lats) / len(lats), sum(lons) / len(lons))
            self.map.set_zoom(12)

    def open_browser_map(self):
        """Interactive full-screen map in the web browser (Leaflet)."""
        pts = [s for s in self.stations if s.get("lat")]
        if not pts:
            messagebox.showinfo("GasFinder", "Search a city or district first.")
            return
        cheapest = min(s["price"] for s in pts)
        data = [{"lat": s["lat"], "lon": s["lon"], "name": s["name"],
                 "price": f"{s['price']:,.0f}", "brand": brand_name(s["brand"]),
                 "addr": s["new_address"] or s["address"],
                 "best": s["price"] == cheapest} for s in pts]
        html = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>GasFinder map</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#m{height:100%;margin:0;font-family:'Malgun Gothic',sans-serif}
.p{font-weight:bold;padding:3px 8px;border-radius:8px;color:#fff;white-space:nowrap;
box-shadow:0 2px 6px rgba(0,0,0,.3)}</style></head><body><div id="m"></div><script>
var d=__DATA__,m=L.map('m');
L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png',
{attribution:'&copy; OpenStreetMap &copy; CARTO'}).addTo(m);var g=[];
d.forEach(function(s){var c=s.best?'#10b981':'#3b82f6';
L.marker([s.lat,s.lon],{icon:L.divIcon({className:'',html:'<div class="p" style="background:'
+c+'">&#8361;'+s.price+'</div>'})}).addTo(m).bindPopup('<b>'+s.name+'</b><br>'+s.brand+
'<br>&#8361;'+s.price+'/L<br>'+s.addr);g.push([s.lat,s.lon]);});
m.fitBounds(g,{padding:[40,40]});</script></body></html>"""
        path = os.path.join(tempfile.gettempdir(), "gasfinder_map.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html.replace("__DATA__", json.dumps(data, ensure_ascii=False)))
        webbrowser.open("file:///" + path.replace("\\", "/"))

    # ========================================================== stats/analysis
    def update_stats(self):
        nat = self.db.get_national_avg(self.prodcd())
        a = analyze(self.all_stations, nat["price"] if nat else None)
        if not a["count"]:
            for val, note in self.stat.values():
                val.configure(text="—")
                note.configure(text="")
            return
        self.stat["min"][0].configure(text=f"₩{a['min']:,.0f}")
        self.stat["min"][1].configure(text=a["cheapest"]["name"][:12])
        self.stat["avg"][0].configure(text=f"₩{a['avg']:,.0f}")
        self.stat["avg"][1].configure(text=f"{a['count']} stations")
        if "vs_national" in a:
            d = a["vs_national"]
            self.stat["nat"][0].configure(text=f"{'+' if d > 0 else '−'}₩{abs(d):,.0f}")
            self.stat["nat"][1].configure(text="above avg" if d > 0 else "below avg",
                                          text_color=RED if d > 0 else ACCENT)
        else:
            self.stat["nat"][0].configure(text="—")
            self.stat["nat"][1].configure(text="")
        self.stat["save"][0].configure(text=f"₩{a['tank_saving']:,}")
        self.stat["save"][1].configure(text=f"₩{a['spread']:,.0f}/L gap")

    def on_tab_change(self):
        if self.tabs.get() == "Analysis":
            self.after(50, self.draw_chart)

    def update_analysis(self):
        nat = self.db.get_national_avg(self.prodcd())
        a = analyze(self.all_stations, nat["price"] if nat else None)
        if not a["count"]:
            self.analysis_lbl.configure(text="No data yet – pick a city or district first.")
            self.draw_chart()
            return
        c = a["cheapest"]
        lines = [f"🏆  Cheapest: {c['name']} – ₩{a['min']:,.0f}/L",
                 f"📈  Range ₩{a['min']:,.0f} – ₩{a['max']:,.0f}  ·  average ₩{a['avg']:,.1f}"
                 f"  ·  median ₩{a['median']:,.0f}",
                 f"💰  Filling {a['tank_litres']} L at the cheapest instead of the most "
                 f"expensive station saves ₩{a['tank_saving']:,}"]
        if "vs_national" in a:
            word = "above" if a["vs_national"] > 0 else "below"
            lines.append(f"🇰🇷  ₩{abs(a['vs_national']):,.1f} {word} the national average "
                         f"(₩{a['national_avg']:,.1f})")
        hist = self.db.price_history(self.area_code, self.prodcd())
        if len(hist) > 1:
            lines.append("🕘  Lowest price in your past searches: " + " → ".join(
                f"₩{h['min_price']:,.0f}" for h in hist))
        self.analysis_lbl.configure(text="\n".join(lines))
        self.draw_chart()

    def draw_chart(self):
        cv = self.chart
        cv.delete("all")
        dark = ctk.get_appearance_mode() == "Dark"
        bg = CARD[1] if dark else CARD[0]
        fg, muted, grid = ((TEXT[1], MUTED[1], BORDER[1]) if dark
                           else (TEXT[0], MUTED[0], BORDER[0]))
        cv.configure(bg=bg)
        w, h = cv.winfo_width(), cv.winfo_height()
        data = self.all_stations[:10]
        if not data or w < 300 or h < 150:
            return
        half = int(w * 0.58)
        left, top = 190, 44
        cv.create_text(12, 16, anchor="w", fill=fg, font=(FONT, 13, "bold"),
                       text="10 cheapest stations (₩/L)")
        lo, hi = min(s["price"] for s in data) - 40, max(s["price"] for s in data)
        bh = max(12, min(26, (h - top - 10) / len(data) - 8))
        for i, s in enumerate(data):
            y = top + i * (bh + 8)
            length = (half - left - 70) * (s["price"] - lo) / max(hi - lo, 1)
            cv.create_text(left - 10, y + bh / 2, anchor="e", fill=muted, font=(FONT, 10),
                           text=s["name"][:16])
            cv.create_rectangle(left, y, left + max(length, 6), y + bh, width=0,
                                fill=ACCENT if i == 0 else BLUE)
            cv.create_text(left + length + 8, y + bh / 2, anchor="w", fill=fg,
                           font=(FONT, 10, "bold"), text=f"{s['price']:,.0f}")
        a = analyze(self.all_stations)
        x0 = half + 40
        cv.create_line(half + 14, 16, half + 14, h - 16, fill=grid)
        cv.create_text(x0, 16, anchor="w", fill=fg, font=(FONT, 13, "bold"),
                       text="Stations by brand")
        total = max(a["count"], 1)
        palette = [ACCENT, BLUE, AMBER, "#8b5cf6", "#ef4444", "#0ea5e9", "#64748b"]
        for i, (b, n) in enumerate(list(a["brands"].items())[:7]):
            y = top + i * 36
            bw = (w - x0 - 230) * n / total
            cv.create_text(x0, y + 11, anchor="w", fill=muted, font=(FONT, 10), text=b[:18])
            cv.create_rectangle(x0 + 140, y, x0 + 140 + max(bw, 6), y + 22, width=0,
                                fill=palette[i % len(palette)])
            cv.create_text(x0 + 148 + bw, y + 11, anchor="w", fill=fg,
                           font=(FONT, 10, "bold"), text=f"{n}  ({n * 100 // total}%)")

    # ============================================================== favorites
    def render_favorites(self):
        self.clear(self.fav_frame)
        favs = self.db.get_favorites(self.prodcd())
        if not favs:
            ctk.CTkLabel(self.fav_frame, text="No favorites yet.\nSelect a station and "
                                              "press ☆ Favorite.", font=self.font(13),
                         text_color=MUTED).pack(pady=60)
            return
        for f in favs:
            row = ctk.CTkFrame(self.fav_frame, fg_color=CARD_ALT, corner_radius=12)
            row.pack(fill="x", padx=4, pady=4)
            row.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(row, text="★", font=self.font(20), text_color=AMBER).grid(
                row=0, column=0, rowspan=2, padx=14)
            ctk.CTkLabel(row, text=f["name"], font=self.font(14, "bold"), text_color=TEXT,
                         anchor="w").grid(row=0, column=1, sticky="w", pady=(10, 0))
            ctk.CTkLabel(row, text=f"{brand_name(f['brand'])}  ·  {f['address'] or ''}",
                         font=self.font(11), text_color=MUTED, anchor="w").grid(
                row=1, column=1, sticky="w", pady=(0, 10))
            price = f"₩{f['price']:,.0f}" if f["price"] else "—"
            ctk.CTkLabel(row, text=price, font=self.font(17, "bold"), text_color=TEXT).grid(
                row=0, column=2, rowspan=2, padx=10)
            ctk.CTkButton(row, text="Map", width=56, height=28, corner_radius=8,
                          font=self.font(11), command=lambda f=f: self.fav_on_map(f)).grid(
                row=0, column=3, rowspan=2, padx=4)
            ctk.CTkButton(row, text="✕", width=32, height=28, corner_radius=8,
                          fg_color=RED, hover_color="#b91c1c", font=self.font(12),
                          command=lambda f=f: self.remove_fav(f["uni_id"])).grid(
                row=0, column=4, rowspan=2, padx=(0, 12))

    def fav_on_map(self, f):
        if self.map and f.get("lat"):
            self.tabs.set("Stations")
            if f["uni_id"] in self.markers:
                self.select_station(f["uni_id"], from_map=True)
            else:
                self.markers[f["uni_id"]] = self.map.set_marker(
                    f["lat"], f["lon"], text=f"★ {f['name'][:14]}", font=(FONT, 10, "bold"),
                    text_color=AMBER, marker_color_outside=AMBER, marker_color_circle="white")
                self.map.set_position(f["lat"], f["lon"])
                self.map.set_zoom(15)

    def remove_fav(self, uid):
        self.db.remove_favorite(uid)
        self.render_favorites()
        self.render_list()

    # ================================================================== misc
    def set_theme(self, mode):
        ctk.set_appearance_mode(mode.lower())
        self.after(50, self.draw_chart)

    def export(self):
        if not self.stations:
            messagebox.showinfo("GasFinder", "Nothing to export yet.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            initialfile="gas_stations.csv",
                                            filetypes=[("CSV file", "*.csv")])
        if path:
            export_csv(self.stations, path)
            self.set_status(f"⬇  Exported {len(self.stations)} stations to {path}")

    def on_close(self):
        config.save_settings(self.settings)
        self.db.close()
        self.destroy()


def main():
    GasFinderApp().mainloop()


if __name__ == "__main__":
    main()
