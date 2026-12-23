import csv
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any

import requests
from flask import Flask, jsonify, redirect, render_template, request, session, url_for

BASE_DIR = Path(__file__).resolve().parent
STOPS_FILE = BASE_DIR / "stops.txt"
TRUNK_STOPS_FILE = BASE_DIR / "trunk_line_stops.json"
TRANSITER_BASE_URL = os.environ.get("TRANSITER_BASE_URL", "https://demo.transiter.dev").rstrip("/")
REQUEST_TIMEOUT = float(os.environ.get("TRANSITER_TIMEOUT", "8"))
STOP_CACHE_TTL = 10  # seconds

app = Flask(__name__, template_folder="templates")
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Curated font presets so user preferences never inject arbitrary CSS or URLs.
FONT_PRESETS: dict[str, dict[str, str]] = {
    "inter": {
        "label": "Inter (Signage Grotesk)",
        "family": "'Inter', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif",
        "href": "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap",
    },
    "ibm_plex": {
        "label": "IBM Plex Sans",
        "family": "'IBM Plex Sans', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif",
        "href": "https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&display=swap",
    },
    "space_grotesk": {
        "label": "Space Grotesk",
        "family": "'Space Grotesk', -apple-system, BlinkMacSystemFont, sans-serif",
        "href": "https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&display=swap",
    },
    "jetbrains_mono": {
        "label": "JetBrains Mono (LED Board)",
        "family": "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace",
        "href": "https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600;700&display=swap",
    },
}

ACCENT_PRESETS = [
    {"name": "Countdown Amber", "hex": "#f5a623"},
    {"name": "Signal White", "hex": "#f1f3f5"},
    {"name": "Express Green", "hex": "#30c46c"},
    {"name": "Transit Blue", "hex": "#4b9cff"},
    {"name": "Downtown Red", "hex": "#f04c45"},
]

DEFAULT_SETTINGS = {
    "text_color": "#f5a623",
    "glow_strength": 0,
    "font_preset": "inter",
    "font_size": 16,
}

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# Ordered NYC Subway trunk line families with authentic MTA metadata.
TRUNK_LINES: list[dict[str, Any]] = [
    {
        "name": "Broadway–Seventh Avenue Line",
        "short_name": "Broadway–7 Av",
        "corridor": "Bronx · West Side · Brooklyn",
        "color": "#ee352e",
        "services": ["1", "2", "3"],
        "group": "subway",
    },
    {
        "name": "Lexington Avenue Line",
        "short_name": "Lexington Av",
        "corridor": "Bronx · East Side · Brooklyn",
        "color": "#00933c",
        "services": ["4", "5", "6"],
        "group": "subway",
    },
    {
        "name": "Flushing Line",
        "short_name": "Flushing",
        "corridor": "Queens · Midtown West",
        "color": "#b933ad",
        "services": ["7"],
        "group": "subway",
    },
    {
        "name": "Eighth Avenue Line",
        "short_name": "Eighth Av",
        "corridor": "Manhattan · Brooklyn · Queens",
        "color": "#0039a6",
        "services": ["A", "C", "E"],
        "group": "subway",
    },
    {
        "name": "Sixth Avenue Line",
        "short_name": "Sixth Av",
        "corridor": "Bronx · Queens · Brooklyn",
        "color": "#ff6319",
        "services": ["B", "D", "F", "M"],
        "group": "subway",
    },
    {
        "name": "Broadway Line",
        "short_name": "Broadway",
        "corridor": "Queens · Manhattan · Brooklyn",
        "color": "#fccc0a",
        "services": ["N", "Q", "R", "W"],
        "group": "subway",
    },
    {
        "name": "Nassau Street Line",
        "short_name": "Nassau St",
        "corridor": "Jamaica · Lower Manhattan",
        "color": "#996633",
        "services": ["J", "Z"],
        "group": "subway",
    },
    {
        "name": "Crosstown Line",
        "short_name": "Crosstown",
        "corridor": "Queens · Brooklyn",
        "color": "#6cbe45",
        "services": ["G"],
        "group": "subway",
    },
    {
        "name": "Canarsie Line",
        "short_name": "Canarsie",
        "corridor": "14 St · Williamsburg · Canarsie",
        "color": "#a7a9ac",
        "services": ["L"],
        "group": "subway",
    },
    {
        "name": "42nd Street Shuttle",
        "short_name": "42nd St Shuttle",
        "corridor": "Times Sq ↔ Grand Central",
        "color": "#808183",
        "services": ["GS"],
        "group": "shuttle",
    },
    {
        "name": "Franklin Avenue Shuttle",
        "short_name": "Franklin Av Shuttle",
        "corridor": "Franklin Av ↔ Prospect Park",
        "color": "#808183",
        "services": ["FS"],
        "group": "shuttle",
    },
    {
        "name": "Rockaway Park Shuttle",
        "short_name": "Rockaway Shuttle",
        "corridor": "Broad Channel ↔ Rockaway Park",
        "color": "#808183",
        "services": ["H"],
        "group": "shuttle",
    },
    {
        "name": "Staten Island Railway",
        "short_name": "Staten Island Railway",
        "corridor": "St George ↔ Tottenville",
        "color": "#0078c6",
        "services": ["SIR"],
        "group": "rail",
    },
]

SERVICE_DISPLAY_NAMES = {
    "GS": "42nd St Shuttle",
    "FS": "Franklin Av Shuttle",
    "H": "Rockaway Park Shuttle",
    "SIR": "Staten Island Railway",
    "SI": "Staten Island Railway",
    "6X": "6 Express",
    "7X": "7 Express",
    "FX": "F Express",
}

BADGE_ALIASES = {
    "6X": "6d",
    "7X": "7d",
    "FX": "f",
    "SI": "sir",
    "SIR": "sir",
    "GS": "gs",
    "FS": "fs",
    "H": "h",
}

TRUNK_BY_SERVICE: dict[str, dict[str, Any]] = {}
for _trunk in TRUNK_LINES:
    for _svc in _trunk["services"]:
        TRUNK_BY_SERVICE[_svc] = _trunk


def _badge_filename(route_id: str) -> str:
    """Map any GTFS/Transiter route ID to an existing SVG asset name in static/images."""
    clean = (route_id or "").strip().upper()
    if clean in BADGE_ALIASES:
        return f"{BADGE_ALIASES[clean]}.svg"
    candidate = f"{clean.lower()}.svg"
    if (BASE_DIR / "static" / "images" / candidate).exists():
        return candidate
    if clean:
        first = f"{clean[0].lower()}.svg"
        if (BASE_DIR / "static" / "images" / first).exists():
            return first
    return "s.svg"


def _load_static_data() -> tuple[
    dict[str, dict[str, Any]],
    dict[str, dict[str, list[str]]],
    dict[str, list[str]],
]:
    """Load GTFS stops.txt and trunk_line_stops.json once at startup."""
    stops_by_id: dict[str, dict[str, Any]] = {}
    with STOPS_FILE.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            stop_id = row["stop_id"].strip()
            if stop_id.endswith(("N", "S")):
                continue
            stops_by_id[stop_id] = {
                "stop_id": stop_id,
                "stop_name": row["stop_name"].strip(),
                "stop_lat": float(row["stop_lat"]),
                "stop_lon": float(row["stop_lon"]),
            }

    with TRUNK_STOPS_FILE.open(encoding="utf-8") as fh:
        trunk_stops: dict[str, dict[str, list[str]]] = json.load(fh)

    station_routes: dict[str, list[str]] = {}
    for trunk in TRUNK_LINES:
        svc_map = trunk_stops.get(trunk["name"], {})
        for svc in trunk["services"]:
            for stop_id in svc_map.get(svc, []):
                if stop_id in stops_by_id:
                    routes = station_routes.setdefault(stop_id, [])
                    if svc not in routes:
                        routes.append(svc)

    return stops_by_id, trunk_stops, station_routes


STOPS_BY_ID, TRUNK_STOPS, STATION_ROUTES = _load_static_data()

# Build flat sorted station list once for fast search.
ACTIVE_STATIONS: list[dict[str, Any]] = []
for _sid, _info in STOPS_BY_ID.items():
    _routes = STATION_ROUTES.get(_sid, [])
    if not _routes:
        continue
    ACTIVE_STATIONS.append(
        {
            "stop_id": _sid,
            "stop_name": _info["stop_name"],
            "routes": _routes,
            "badges": [{"id": r, "img": _badge_filename(r)} for r in _routes],
            "search_key": f"{_info['stop_name']} {_sid} {' '.join(_routes)}".lower(),
        }
    )
ACTIVE_STATIONS.sort(key=lambda s: (s["stop_name"].lower(), s["stop_id"]))

_http = requests.Session()
_http.headers.update({"User-Agent": "Headway-NYCT-Board/1.0"})
_stop_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _sanitize_stop_id(raw_id: str) -> str:
    clean = (raw_id or "").replace("/realtime", "").strip().upper()
    return re.sub(r"[^A-Z0-9]", "", clean)


def _fetch_stop_raw(stop_id: str) -> tuple[dict[str, Any] | None, str | None]:
    """Fetch a single stop payload from Transiter with short TTL caching."""
    now = time.monotonic()
    cached = _stop_cache.get(stop_id)
    if cached and (now - cached[0]) < STOP_CACHE_TTL:
        return cached[1], None

    url = f"{TRANSITER_BASE_URL}/systems/us-ny-subway/stops/{stop_id}"
    try:
        resp = _http.get(url, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 404:
            return None, "Station not found in Transiter feed."
        resp.raise_for_status()
        data = resp.json()
        _stop_cache[stop_id] = (now, data)
        return data, None
    except requests.RequestException as exc:
        app.logger.warning("Transiter error for stop %s: %s", stop_id, exc)
        return None, "Live arrival feed is temporarily unavailable."


def _direction_label(stop_time: dict[str, Any], parent_id: str) -> str:
    """Derive a clean readable direction label from a Transiter stopTime."""
    child_id = (stop_time.get("stop") or {}).get("id", "")
    headsign = (stop_time.get("headsign") or "").strip()
    if headsign:
        return headsign
    if child_id.endswith("N") and child_id[:-1] == parent_id:
        return "Northbound"
    if child_id.endswith("S") and child_id[:-1] == parent_id:
        return "Southbound"
    return "Departures"


def build_station_board(stop_id: str) -> tuple[dict[str, Any] | None, str | None]:
    """Fetch and normalize arrivals, transfers, and alerts for a station in one API call."""
    clean_id = _sanitize_stop_id(stop_id)
    if not clean_id:
        return None, "Invalid station ID."

    # Query parent stop ID when possible so one call returns both directions & transfers.
    parent_id = clean_id[:-1] if len(clean_id) > 1 and clean_id[-1] in ("N", "S") and clean_id[:-1] in STOPS_BY_ID else clean_id

    data, error = _fetch_stop_raw(parent_id)
    local_info = STOPS_BY_ID.get(parent_id)

    if data is None and local_info is None:
        return None, error or "Station not found."

    stop_name = (data or {}).get("name") or (local_info or {}).get("stop_name") or parent_id

    # Serving routes (prefer local curated list, merge live serviceMaps).
    serving_routes: list[str] = list(STATION_ROUTES.get(parent_id, []))
    if data:
        for smap in data.get("serviceMaps", []):
            if smap.get("configId") in ("weekday", "alltimes", "realtime"):
                for rt in smap.get("routes", []):
                    rid = "SIR" if rt.get("id") == "SI" else rt.get("id", "")
                    if rid and rid not in serving_routes:
                        serving_routes.append(rid)

    trunk = TRUNK_BY_SERVICE.get(serving_routes[0]) if serving_routes else None

    # Parse upcoming arrivals grouped by direction.
    now_ts = time.time()
    grouped: dict[str, list[dict[str, Any]]] = {}
    seen_trips: set[tuple[str, str, int]] = set()

    for st in (data or {}).get("stopTimes", []):
        dep_raw = (st.get("departure") or {}).get("time") or (st.get("arrival") or {}).get("time")
        if dep_raw is None:
            continue
        try:
            dep_ts = float(dep_raw)
        except (TypeError, ValueError):
            continue

        seconds_away = dep_ts - now_ts
        if seconds_away < -25:
            continue

        minutes = max(0, int(round(seconds_away / 60))) if seconds_away > 20 else 0

        trip = st.get("trip") or {}
        raw_route = (trip.get("route") or {}).get("id") or ""
        route_id = "SIR" if raw_route == "SI" else raw_route
        route_color = (trip.get("route") or {}).get("color")
        if route_color and not route_color.startswith("#"):
            route_color = f"#{route_color}"

        destination = (
            (st.get("destination") or {}).get("name")
            or (trip.get("destination") or {}).get("name")
            or st.get("headsign")
            or "In Service"
        )
        direction = _direction_label(st, parent_id)
        track = st.get("track")

        dedupe_key = (route_id, destination, int(dep_ts))
        if dedupe_key in seen_trips:
            continue
        seen_trips.add(dedupe_key)

        arrival_entry = {
            "route_id": route_id,
            "route_label": SERVICE_DISPLAY_NAMES.get(route_id, route_id),
            "badge": url_for("static", filename=f"images/{_badge_filename(route_id)}"),
            "route_color": route_color or (trunk["color"] if trunk else "#808183"),
            "destination": destination,
            "direction": direction,
            "minutes": minutes,
            "is_now": seconds_away <= 45,
            "departure_ts": int(dep_ts),
            "track": track,
        }
        grouped.setdefault(direction, []).append(arrival_entry)

    # Sort arrivals in each direction and keep up to 6 per direction.
    directions: list[dict[str, Any]] = []
    for direction_name, items in grouped.items():
        items.sort(key=lambda x: x["departure_ts"])
        directions.append({"label": direction_name, "arrivals": items[:6]})

    # Put Northbound / Uptown / Queens / Bronx first for intuitive reading.
    def _dir_sort_key(d: dict[str, Any]) -> tuple[int, str]:
        lbl = d["label"].lower()
        if any(k in lbl for k in ("uptown", "bronx", "manhattan", "north", "queens", "harlem", "inwood", "woodlawn", "flushing", "astoria")):
            return (0, lbl)
        return (1, lbl)

    directions.sort(key=_dir_sort_key)

    # Deduplicated transfers with clean route badges.
    transfers: list[dict[str, Any]] = []
    seen_targets: set[str] = set()
    for tr in (data or {}).get("transfers", []):
        to_stop = tr.get("toStop") or {}
        to_id = _sanitize_stop_id(to_stop.get("id", ""))
        if not to_id or to_id == parent_id or to_id in seen_targets:
            continue
        seen_targets.add(to_id)
        to_routes = STATION_ROUTES.get(to_id, [])
        if not to_routes:
            fallback_r = to_id[0]
            if fallback_r in TRUNK_BY_SERVICE:
                to_routes = [fallback_r]
        min_time = tr.get("minTransferTime")
        transfers.append(
            {
                "stop_id": to_id,
                "stop_name": to_stop.get("name") or (STOPS_BY_ID.get(to_id, {}).get("stop_name") or to_id),
                "minutes": max(1, round(min_time / 60)) if isinstance(min_time, (int, float)) and min_time > 0 else None,
                "badges": [
                    {
                        "id": r,
                        "img": url_for("static", filename=f"images/{_badge_filename(r)}"),
                    }
                    for r in to_routes
                ],
                "href": url_for("train_info", stop_id=to_id),
            }
        )

    # Active service alerts (unique headers).
    alerts: list[str] = []
    seen_alerts: set[str] = set()
    for al in (data or {}).get("alerts", []):
        header = (al.get("header") or "").strip()
        if header and header not in seen_alerts:
            seen_alerts.add(header)
            alerts.append(header)

    board = {
        "stop_id": parent_id,
        "stop_name": stop_name,
        "trunk_name": trunk["short_name"] if trunk else None,
        "trunk_color": trunk["color"] if trunk else "#f5a623",
        "primary_service": serving_routes[0] if serving_routes else None,
        "routes": [
            {
                "id": r,
                "label": SERVICE_DISPLAY_NAMES.get(r, r),
                "img": url_for("static", filename=f"images/{_badge_filename(r)}"),
                "href": url_for("service", service=r) if r in TRUNK_BY_SERVICE else None,
            }
            for r in serving_routes
        ],
        "directions": directions,
        "transfers": transfers,
        "alerts": alerts[:3],
        "error": error,
        "updated_at": time.strftime("%I:%M:%S %p").lstrip("0"),
    }
    return board, None


def get_settings() -> dict[str, Any]:
    """Return a clean, validated copy of the user's display settings."""
    raw = session.get("settings") or {}
    color = str(raw.get("text_color", DEFAULT_SETTINGS["text_color"]))
    if not HEX_COLOR_RE.match(color):
        color = DEFAULT_SETTINGS["text_color"]

    font_preset = str(raw.get("font_preset", DEFAULT_SETTINGS["font_preset"]))
    if font_preset not in FONT_PRESETS:
        font_preset = DEFAULT_SETTINGS["font_preset"]

    try:
        glow = max(0, min(24, int(raw.get("glow_strength", DEFAULT_SETTINGS["glow_strength"]))))
    except (TypeError, ValueError):
        glow = DEFAULT_SETTINGS["glow_strength"]

    try:
        font_size = max(13, min(20, int(raw.get("font_size", DEFAULT_SETTINGS["font_size"]))))
    except (TypeError, ValueError):
        font_size = DEFAULT_SETTINGS["font_size"]

    preset = FONT_PRESETS[font_preset]
    return {
        "text_color": color,
        "glow_strength": glow,
        "font_preset": font_preset,
        "font_family": preset["family"],
        "font_href": preset["href"],
        "font_size": font_size,
    }


@app.context_processor
def inject_globals() -> dict[str, Any]:
    cfg = get_settings()
    return {
        "settings": cfg,
        "badge_file": _badge_filename,
        "service_label": lambda s: SERVICE_DISPLAY_NAMES.get(s, f"{s} Train"),
    }


@app.route("/")
def index():
    subway_trunks = [t for t in TRUNK_LINES if t["group"] == "subway"]
    shuttle_trunks = [t for t in TRUNK_LINES if t["group"] == "shuttle"]
    rail_trunks = [t for t in TRUNK_LINES if t["group"] == "rail"]
    return render_template(
        "index.html",
        subway_trunks=subway_trunks,
        shuttle_trunks=shuttle_trunks,
        rail_trunks=rail_trunks,
        total_stations=len(ACTIVE_STATIONS),
    )


@app.route("/service/<service>")
def service(service: str):
    svc = service.strip().upper()
    if svc == "SI":
        svc = "SIR"
    trunk = TRUNK_BY_SERVICE.get(svc)
    if not trunk:
        return render_template("service.html", not_found=True, service=svc), 404

    stop_ids = TRUNK_STOPS.get(trunk["name"], {}).get(svc, [])
    stops = []
    for sid in stop_ids:
        info = STOPS_BY_ID.get(sid)
        if not info:
            continue
        other_routes = [r for r in STATION_ROUTES.get(sid, []) if r != svc]
        stops.append(
            {
                "stop_id": sid,
                "stop_name": info["stop_name"],
                "other_routes": other_routes,
            }
        )

    return render_template(
        "service.html",
        not_found=False,
        service=svc,
        service_title=SERVICE_DISPLAY_NAMES.get(svc, f"{svc} Train"),
        trunk=trunk,
        stops=stops,
    )


@app.route("/traininfo/<stop_id>")
def train_info(stop_id: str):
    board, err = build_station_board(stop_id)
    if board is None:
        return render_template("traininfo.html", board=None, error=err), 404
    return render_template("traininfo.html", board=board, error=board.get("error"))


@app.route("/stop/<stop_id>")
def stop_alias(stop_id: str):
    return redirect(url_for("train_info", stop_id=_sanitize_stop_id(stop_id)))


@app.route("/search", methods=["POST"])
def search():
    query = (request.form.get("parent_station") or "").strip()
    if not query:
        return redirect(url_for("index"))
    clean = _sanitize_stop_id(query)
    if clean in STOPS_BY_ID:
        return redirect(url_for("train_info", stop_id=clean))
    q_low = query.lower()
    for st in ACTIVE_STATIONS:
        if q_low in st["search_key"]:
            return redirect(url_for("train_info", stop_id=st["stop_id"]))
    return redirect(url_for("index", q=query))


@app.route("/api/stations")
def api_stations():
    q = (request.args.get("q") or "").strip().lower()
    if not q:
        return jsonify({"stations": []})
    matches = []
    for st in ACTIVE_STATIONS:
        if q in st["search_key"]:
            matches.append(
                {
                    "stop_id": st["stop_id"],
                    "stop_name": st["stop_name"],
                    "badges": [
                        {
                            "id": b["id"],
                            "img": url_for("static", filename=f"images/{b['img']}"),
                        }
                        for b in st["badges"]
                    ],
                    "href": url_for("train_info", stop_id=st["stop_id"]),
                }
            )
            if len(matches) >= 12:
                break
    return jsonify({"stations": matches})


@app.route("/api/stop/<stop_id>")
def api_stop(stop_id: str):
    board, err = build_station_board(stop_id)
    if board is None:
        return jsonify({"error": err or "Station not found"}), 404
    return jsonify(board)


@app.route("/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        if request.form.get("action") == "reset":
            session.pop("settings", None)
            return redirect(url_for("settings"))
        session["settings"] = {
            "text_color": request.form.get("text_color", DEFAULT_SETTINGS["text_color"]),
            "glow_strength": request.form.get("glow_strength", DEFAULT_SETTINGS["glow_strength"]),
            "font_preset": request.form.get("font_preset", DEFAULT_SETTINGS["font_preset"]),
            "font_size": request.form.get("font_size", DEFAULT_SETTINGS["font_size"]),
        }
        return redirect(url_for("index"))

    return render_template(
        "settings.html",
        font_presets=FONT_PRESETS,
        accent_presets=ACCENT_PRESETS,
        defaults=DEFAULT_SETTINGS,
    )


@app.route("/update_settings", methods=["POST"])
def update_settings():
    return settings()


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5002"))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug, host=host, port=port)
