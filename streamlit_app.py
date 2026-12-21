"""streamlit_app.py - Web version of GasFinder (runs on Streamlit Community Cloud).

Re-uses the same modules as the desktop app:
  config.py    -> settings, fuel/brand/region codes
  collector.py -> Opinet API calls
  processor.py -> SQLite storage, analysis, Korean -> English names
"""
import math
import os
import sys

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
from collector import OpinetCollector, OpinetError  # noqa: E402
from processor import Database, analyze, brand_name  # noqa: E402

st.set_page_config(page_title="GasFinder – Cheapest gas in Korea", page_icon="⛽",
                   layout="wide")

ACCENT, BLUE, AMBER = "#10b981", "#3b82f6", "#f59e0b"
BRAND_COLORS = {"SKE": "#ef4444", "GSC": "#0ea5e9", "HDO": "#2563eb", "SOL": "#f59e0b",
                "RTE": "#8b5cf6", "RTX": "#8b5cf6", "NHO": "#16a34a", "E1G": "#dc2626",
                "SKG": "#ef4444"}
FACILITIES = [("car_wash", "🚗 Car wash"), ("maint", "🔧 Repair"),
              ("cvs", "🏪 Store"), ("kpetro", "✔ Certified")]

st.markdown(f"""<style>
.block-container {{padding-top: 2rem;}}
.gf-card {{display:flex;align-items:center;gap:14px;padding:12px 16px;margin:8px 0;
  border-radius:14px;border:1px solid rgba(128,128,128,.25);background:rgba(128,128,128,.06)}}
.gf-card.best {{border:2px solid {ACCENT}}}
.gf-rank {{min-width:34px;height:34px;border-radius:17px;display:grid;place-items:center;
  font-weight:700;background:rgba(128,128,128,.2)}}
.gf-card.best .gf-rank {{background:{ACCENT};color:white}}
.gf-main {{flex:1;min-width:0}}
.gf-name {{font-weight:700;font-size:15px}}
.gf-meta {{font-size:12px;opacity:.75;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.gf-chip {{display:inline-block;padding:1px 7px;border-radius:6px;color:white;font-size:11px;
  font-weight:700;margin-right:6px}}
.gf-price {{text-align:right;font-weight:800;font-size:19px}}
.gf-card.best .gf-price {{color:{ACCENT}}}
.gf-tag {{font-size:10px;opacity:.7;text-align:right}}
.gf-card.best .gf-tag {{color:{ACCENT};opacity:1;font-weight:700}}
.gf-fac {{display:inline-block;padding:3px 10px;margin:3px 4px 0 0;border-radius:8px;
  font-size:12px;background:rgba(128,128,128,.18)}}
.gf-fac.yes {{background:{ACCENT};color:white;font-weight:700}}
</style>""", unsafe_allow_html=True)


# ---- data layer (cached) -------------------------------------------------------
def api_key():
    try:
        key = st.secrets.get("OPINET_API_KEY", "")
    except Exception:          # no secrets file when running locally
        key = ""
    return key or os.environ.get("OPINET_API_KEY", "") or config.load_settings()["api_key"]


@st.cache_resource
def get_db():
    return Database()


@st.cache_resource
def get_collector():
    return OpinetCollector(api_key())


@st.cache_data(ttl=24 * 3600, show_spinner="Loading cities and districts…")
def load_areas():
    db = get_db()
    if not db.has_all_districts():
        for parent, rows in get_collector().get_all_areas().items():
            db.save_areas(rows, parent)
    return db.area_index()


@st.cache_data(ttl=10 * 60, show_spinner="Getting today's prices from Opinet…")
def load_stations(area, prodcd):
    db = get_db()
    db.save_stations(get_collector().get_cheapest_stations(area, prodcd), area, prodcd)
    return db.get_stations(area, prodcd)


@st.cache_data(ttl=3600, show_spinner=False)
def load_national_avg(prodcd):
    db = get_db()
    db.save_national_avg(get_collector().get_national_average())
    row = db.get_national_avg(prodcd)
    return row["price"] if row else None


@st.cache_data(ttl=3600, show_spinner=False)
def load_detail(uni_id):
    db = get_db()
    d = get_collector().get_station_detail(uni_id)
    if d:
        db.save_detail(d)
    return db.get_detail(uni_id)


# ---- sidebar ---------------------------------------------------------------------
with st.sidebar:
    st.markdown("## ⛽ GasFinder")
    st.caption("Cheapest fuel in Korea · data: Opinet (KNOC)")
    if not api_key():
        st.error("No Opinet API key. Add OPINET_API_KEY in the app's Secrets.")
        st.stop()
    try:
        areas = load_areas()
    except OpinetError as e:
        st.error(f"Could not load the area list: {e}")
        st.stop()
    by_code = {a["code"]: a for a in areas}
    codes = sorted(by_code, key=lambda c: (not by_code[c]["is_sido"], by_code[c]["eng"]))

    def area_text(code):
        a = by_code[code]
        where = "whole province" if a["is_sido"] else a["parent_eng"]
        return f"{'🏙' if a['is_sido'] else '📍'} {a['eng']} · {a['name']} — {where}"

    default = st.query_params.get("area")
    area = st.selectbox("City or district", codes, format_func=area_text,
                        index=codes.index(default) if default in codes else None,
                        placeholder="Type a letter, e.g. G or 강")
    fuel = st.radio("Fuel", list(config.PRODUCTS), horizontal=True)
    sort = st.selectbox("Sort by", ["Price: low → high", "Price: high → low", "Name",
                                    "Brand"])
    keyword = st.text_input("Filter", placeholder="Station name or dong…")
    st.divider()
    st.caption("Desktop version (Windows .exe) is available on the project's GitHub "
               "Releases page.")

# ---- welcome screen ----------------------------------------------------------------
if not area:
    st.title("Find the cheapest gas station in Korea ⛽")
    st.markdown("Pick a **city or district** in the sidebar – just type the first letter "
                "(e.g. **G** → Gangnam-gu, Goyang-si, Gyeonggi…). Prices come live from "
                "the Korea National Oil Corporation's **Opinet** API.")
    c1, c2, c3 = st.columns(3)
    c1.info("🔍 **Smart search**\n\nEvery province, city and district in English and Korean.")
    c2.info("🗺️ **Live map**\n\nPrice markers – cheapest in green, top 5 in blue.")
    c3.info("📊 **Analysis**\n\nAverage, national comparison and savings per fill-up.")
    st.stop()

st.query_params["area"] = area
prodcd = config.PRODUCTS[fuel]
try:
    all_stations = load_stations(area, prodcd)
    live = True
except OpinetError as e:
    all_stations = get_db().get_stations(area, prodcd)
    live = False
    st.warning(f"Opinet is not reachable right now ({e}). Showing the last saved prices.")
try:
    nat = load_national_avg(prodcd)
except OpinetError:
    nat = None

a = by_code[area]
st.title(f"{a['eng']}, {a['parent_eng']}" if a["parent_eng"] else f"{a['eng']} (whole province)")
if not all_stations:
    st.info("Opinet returned no stations for this area and fuel type.")
    st.stop()
st.caption(f"{fuel} · {len(all_stations)} cheapest stations · updated "
           f"{all_stations[0]['updated_at']}{'' if live else ' (saved data)'}")

rank_of = {s["uni_id"]: i for i, s in enumerate(all_stations, 1)}
cheapest = all_stations[0]["price"]
stats = analyze(all_stations, nat)

m1, m2, m3, m4 = st.columns(4)
m1.metric("🏆 Cheapest price", f"₩{stats['min']:,.0f}", stats["cheapest"]["name"],
          delta_color="off")
m2.metric("📊 Area average", f"₩{stats['avg']:,.0f}", f"median ₩{stats['median']:,.0f}",
          delta_color="off")
if "vs_national" in stats:
    m3.metric("📍 vs national average", f"₩{stats['national_avg']:,.0f}",
              f"{stats['vs_national']:+,.0f} ₩ this area", delta_color="inverse")
else:
    m3.metric("📍 vs national average", "—")
m4.metric("💰 Save on a 50 L fill-up", f"₩{stats['tank_saving']:,}",
          f"₩{stats['spread']:,.0f}/L gap", delta_color="off")

# filtered + sorted view
key, asc = {"Price: low → high": ("price", True), "Price: high → low": ("price", False),
            "Name": ("name", True), "Brand": ("brand", True)}[sort]
stations = [s for s in all_stations if not keyword or keyword in s["name"]
            or keyword in (s["new_address"] or "") or keyword in (s["address"] or "")]
stations.sort(key=lambda s: (s[key] or ""), reverse=not asc)

tab_list, tab_analysis = st.tabs(["⛽ Stations & map", "📊 Analysis"])

with tab_list:
    left, right = st.columns([5, 6], gap="large")
    with left:
        if not stations:
            st.info("No station matches the filter.")
        for s in stations:
            best = s["price"] == cheapest
            addr = s["new_address"] or s["address"] or ""
            st.markdown(f"""<div class="gf-card {'best' if best else ''}">
              <div class="gf-rank">{rank_of[s['uni_id']]}</div>
              <div class="gf-main"><div class="gf-name">{s['name']}</div>
                <div class="gf-meta"><span class="gf-chip" style="background:
                {BRAND_COLORS.get(s['brand'], '#64748b')}">{brand_name(s['brand'])}</span>{addr}</div>
              </div>
              <div><div class="gf-price">₩{s['price']:,.0f}</div>
                <div class="gf-tag">{'CHEAPEST' if best else 'per litre'}</div></div>
            </div>""", unsafe_allow_html=True)

    with right:
        pts = [s for s in stations if s.get("lat") and s.get("lon")]
        if pts:
            def color(s):
                r = rank_of[s["uni_id"]]
                return [16, 185, 129] if r == 1 else [59, 130, 246] if r <= 5 else [245, 158, 11]
            df = pd.DataFrame([{
                "lat": s["lat"], "lon": s["lon"], "name": s["name"],
                "brand": brand_name(s["brand"]), "price": f"{s['price']:,.0f}",
                "address": s["new_address"] or s["address"], "color": color(s),
                "label": f"₩{s['price']:,.0f}" if rank_of[s["uni_id"]] <= 5 else ""}
                for s in pts])
            span = max(df.lat.max() - df.lat.min(), df.lon.max() - df.lon.min(), 0.005)
            zoom = max(8, min(15, math.log2(360 / span) - 1.2))
            st.pydeck_chart(pdk.Deck(
                map_style="light",
                initial_view_state=pdk.ViewState(latitude=df.lat.mean(),
                                                 longitude=df.lon.mean(), zoom=zoom),
                layers=[
                    pdk.Layer("ScatterplotLayer", df, get_position="[lon, lat]",
                              get_fill_color="color", get_radius=120, radius_min_pixels=7,
                              radius_max_pixels=16, stroked=True,
                              get_line_color=[255, 255, 255], line_width_min_pixels=2,
                              pickable=True),
                    pdk.Layer("TextLayer", df[df.label != ""], get_position="[lon, lat]",
                              get_text="label", get_size=14, get_color=[15, 23, 42],
                              get_pixel_offset=[0, -22], character_set="auto",
                              font_weight=700, background=True,
                              get_background_color=[255, 255, 255, 220]),
                ],
                tooltip={"html": "<b>{name}</b><br/>{brand}<br/>₩{price}/L<br/>{address}"},
            ), height=520)
            st.caption("● green = cheapest · ● blue = top 5 · ● orange = others — "
                       "hover a dot for details")

        st.markdown("#### Station details")
        pick = st.selectbox("Station", [s["uni_id"] for s in stations],
                            format_func=lambda u: next(
                                f"#{rank_of[s['uni_id']]}  {s['name']} – ₩{s['price']:,.0f}"
                                for s in stations if s["uni_id"] == u),
                            label_visibility="collapsed") if stations else None
        if pick:
            s = next(x for x in stations if x["uni_id"] == pick)
            try:
                d = load_detail(pick)
            except OpinetError:
                d = get_db().get_detail(pick)
            st.markdown(f"**{s['name']}** · {brand_name(s['brand'])}  \n"
                        f"📍 {s['new_address'] or s['address'] or '-'}")
            if d:
                st.markdown(f"☎ {d.get('tel') or '-'} · 🕘 hours not provided by Opinet")
                st.markdown("".join(
                    f"<span class='gf-fac {'yes' if d.get(k) == 'Y' else ''}'>{label}</span>"
                    for k, label in FACILITIES), unsafe_allow_html=True)
                if d["prices"]:
                    st.markdown("⛽ " + " · ".join(
                        f"{config.PRODUCT_NAMES.get(p['prodcd'], p['prodcd'])} "
                        f"**₩{p['price']:,.0f}**" for p in d["prices"]))
            if s.get("lat"):
                st.link_button("🧭 Directions (Kakao Map)",
                               f"https://map.kakao.com/link/to/{s['name']},"
                               f"{s['lat']},{s['lon']}")

with tab_analysis:
    c = stats["cheapest"]
    st.markdown(
        f"- 🏆 **Cheapest:** {c['name']} at **₩{stats['min']:,.0f}/L**\n"
        f"- 📈 Range ₩{stats['min']:,.0f} – ₩{stats['max']:,.0f} · average "
        f"₩{stats['avg']:,.1f} · median ₩{stats['median']:,.0f}\n"
        f"- 💰 Filling {stats['tank_litres']} L at the cheapest instead of the most expensive "
        f"station saves **₩{stats['tank_saving']:,}**"
        + (f"\n- 📍 This area is ₩{abs(stats['vs_national']):,.1f} "
           f"{'above' if stats['vs_national'] > 0 else 'below'} the national average "
           f"(₩{stats['national_avg']:,.1f})" if "vs_national" in stats else ""))
    g1, g2 = st.columns([3, 2], gap="large")
    top = pd.DataFrame([{"Station": s["name"], "Price": s["price"],
                         "Rank": "Cheapest" if i == 0 else "Others"}
                        for i, s in enumerate(all_stations[:10])])
    g1.altair_chart(alt.Chart(top, title="10 cheapest stations (₩/L)").mark_bar(
        cornerRadiusEnd=4).encode(
        x=alt.X("Price:Q", scale=alt.Scale(zero=False)),
        y=alt.Y("Station:N", sort="x", title=None),
        color=alt.Color("Rank:N", scale=alt.Scale(domain=["Cheapest", "Others"],
                                                  range=[ACCENT, BLUE]), legend=None),
        tooltip=["Station", "Price"]), width="stretch")
    brands = pd.DataFrame([{"Brand": b, "Stations": n} for b, n in stats["brands"].items()])
    g2.altair_chart(alt.Chart(brands, title="Stations by brand").mark_arc(
        innerRadius=60).encode(theta="Stations:Q", color=alt.Color("Brand:N"),
                               tooltip=["Brand", "Stations"]), width="stretch")
    st.download_button("⬇ Download as CSV", pd.DataFrame([{
        "Rank": rank_of[s["uni_id"]], "Station": s["name"], "Brand": brand_name(s["brand"]),
        "Price (KRW/L)": s["price"], "Address": s["new_address"] or s["address"]}
        for s in all_stations]).to_csv(index=False).encode("utf-8-sig"),
        file_name="gas_stations.csv", mime="text/csv")
