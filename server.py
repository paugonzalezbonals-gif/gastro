#!/usr/bin/env python3
"""HTTP API & SQLite backend for Gastro Intelligence (locals, restaurants, and price observations)."""

from __future__ import annotations

import csv
import datetime
import io
import json
import os
import sqlite3
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from data_sources import (
    VENUE_TYPE_LABELS,
    _approx_distance_m,
    collect_menu_prices,
    fetch_bcn_all,
    fetch_bcn_locals,
    fetch_bcn_restaurants,
    fetch_overpass_locals,
    normalize_key,
)

ROOT = Path(__file__).parent
DB = ROOT / "gastro.db"

ESTABLISHMENT_EXTRA_COLS = {
    "venue_type": "TEXT NOT NULL DEFAULT 'restaurant'",
    "official_neighborhood": "TEXT NOT NULL DEFAULT ''",
    "address": "TEXT NOT NULL DEFAULT ''",
    "postal_code": "TEXT NOT NULL DEFAULT ''",
    "lat": "REAL",
    "lon": "REAL",
    "phone": "TEXT NOT NULL DEFAULT ''",
    "website": "TEXT NOT NULL DEFAULT ''",
    "opening_hours": "TEXT NOT NULL DEFAULT ''",
    "external_id": "TEXT NOT NULL DEFAULT ''",
    "commercial_axis": "TEXT NOT NULL DEFAULT ''",
    "has_tasting": "INTEGER NOT NULL DEFAULT 0",
    "is_nightlife": "INTEGER NOT NULL DEFAULT 0",
    "verified": "INTEGER NOT NULL DEFAULT 0",
    "updated_at": "TEXT NOT NULL DEFAULT ''",
}

CSV_LOCAL_FIELDS = [
    "id",
    "name",
    "venue_type",
    "neighborhood",
    "official_neighborhood",
    "category",
    "price",
    "address",
    "postal_code",
    "lat",
    "lon",
    "phone",
    "website",
    "opening_hours",
    "commercial_axis",
    "has_tasting",
    "is_nightlife",
    "source",
    "source_url",
    "external_id",
    "verified",
    "updated_at",
]


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init() -> None:
    with connect() as d:
        d.executescript(
            """
            CREATE TABLE IF NOT EXISTS establishments(
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                neighborhood TEXT NOT NULL,
                category TEXT NOT NULL,
                price TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'Usuario',
                source_url TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS observations(
                id INTEGER PRIMARY KEY,
                product TEXT NOT NULL,
                establishment_id INTEGER NOT NULL REFERENCES establishments(id) ON DELETE CASCADE,
                category TEXT NOT NULL,
                price REAL NOT NULL,
                source TEXT NOT NULL,
                observed_on TEXT NOT NULL,
                source_url TEXT NOT NULL DEFAULT '',
                verified INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS sync_runs(
                id INTEGER PRIMARY KEY,
                provider TEXT NOT NULL,
                scope TEXT NOT NULL DEFAULT '',
                fetched INTEGER NOT NULL DEFAULT 0,
                inserted INTEGER NOT NULL DEFAULT 0,
                updated INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'ok',
                message TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )

        existing_est_cols = {r[1] for r in d.execute("PRAGMA table_info(establishments)")}
        for col, definition in ESTABLISHMENT_EXTRA_COLS.items():
            if col not in existing_est_cols:
                d.execute(f"ALTER TABLE establishments ADD COLUMN {col} {definition}")

        existing_obs_cols = {r[1] for r in d.execute("PRAGMA table_info(observations)")}
        if "source_url" not in existing_obs_cols:
            d.execute("ALTER TABLE observations ADD COLUMN source_url TEXT NOT NULL DEFAULT ''")
        if "verified" not in existing_obs_cols:
            d.execute("ALTER TABLE observations ADD COLUMN verified INTEGER NOT NULL DEFAULT 0")

        d.execute(
            "CREATE INDEX IF NOT EXISTS idx_est_external_id ON establishments(external_id)"
        )
        d.execute(
            "CREATE INDEX IF NOT EXISTS idx_est_neighborhood ON establishments(neighborhood, venue_type)"
        )
        d.execute(
            "CREATE INDEX IF NOT EXISTS idx_obs_est ON observations(establishment_id)"
        )
        d.execute(
            "UPDATE establishments SET external_id = REPLACE(external_id, char(65279), '') "
            "WHERE instr(external_id, char(65279)) > 0"
        )


def parse_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "si", "sí", "on")


def serialize_establishment(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    vtype = item.get("venue_type") or "restaurant"
    item["venue_type_label"] = VENUE_TYPE_LABELS.get(vtype, vtype)
    item["is_restaurant"] = vtype == "restaurant"
    return item


def fetch_observations_map(
    db: sqlite3.Connection, establishment_ids: list[int] | None = None
) -> dict[int, list[dict[str, Any]]]:
    if establishment_ids is not None and not establishment_ids:
        return {}
    sql = (
        "SELECT id, product, establishment_id, category, price, source, source_url, "
        "verified, observed_on AS date FROM observations "
    )
    params: list[Any] = []
    if establishment_ids is not None:
        placeholders = ",".join("?" for _ in establishment_ids)
        sql += f"WHERE establishment_id IN ({placeholders}) "
        params.extend(establishment_ids)
    sql += "ORDER BY verified DESC, observed_on DESC, id DESC"
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in db.execute(sql, params):
        rec = dict(row)
        grouped.setdefault(rec["establishment_id"], []).append(rec)
    return grouped


def query_establishments(
    db: sqlite3.Connection,
    params: dict[str, list[str]],
    default_type: str | None = None,
) -> dict[str, Any]:
    def first(key: str, default: str = "") -> str:
        vals = params.get(key)
        return vals[0].strip() if vals and vals[0] is not None else default

    clauses: list[str] = []
    args: list[Any] = []

    raw_type = first("type") or first("venue_type")
    if parse_bool(first("all"), False):
        raw_type = ""
    elif not raw_type and default_type:
        raw_type = default_type

    if raw_type:
        types = [t.strip() for t in raw_type.split(",") if t.strip()]
        if types:
            placeholders = ",".join("?" for _ in types)
            clauses.append(f"venue_type IN ({placeholders})")
            args.extend(types)

    neighborhood = first("neighborhood") or first("zone")
    if neighborhood and neighborhood.lower() not in ("all", "todos", "todos los barrios"):
        clauses.append("LOWER(neighborhood) = LOWER(?)")
        args.append(neighborhood)

    official_neighborhood = first("official_neighborhood") or first("barri")
    if official_neighborhood:
        clauses.append("LOWER(official_neighborhood) LIKE LOWER(?)")
        args.append(f"%{official_neighborhood}%")

    category = first("category") or first("cuisine")
    if category and category.lower() not in ("all", "todas", "todas las categorías"):
        clauses.append("LOWER(category) LIKE LOWER(?)")
        args.append(f"%{category}%")

    price = first("price")
    if price:
        clauses.append("price = ?")
        args.append(price)

    source = first("source")
    if source:
        clauses.append("LOWER(source) LIKE LOWER(?)")
        args.append(f"%{source}%")

    if first("has_coords") in ("1", "true", "yes"):
        clauses.append("lat IS NOT NULL AND lon IS NOT NULL")

    if first("has_tasting") in ("1", "true", "yes"):
        clauses.append("has_tasting = 1")

    if first("is_nightlife") in ("1", "true", "yes"):
        clauses.append("is_nightlife = 1")

    verified = first("verified")
    if verified in ("0", "1"):
        clauses.append("verified = ?")
        args.append(int(verified))

    search = first("q") or first("search")
    if search:
        like = f"%{search}%"
        clauses.append(
            "(LOWER(name) LIKE LOWER(?) OR LOWER(address) LIKE LOWER(?) "
            "OR LOWER(category) LIKE LOWER(?) OR LOWER(official_neighborhood) LIKE LOWER(?) "
            "OR LOWER(commercial_axis) LIKE LOWER(?))"
        )
        args.extend([like, like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    sort_map = {
        "name": "name ASC, id ASC",
        "neighborhood": "neighborhood ASC, name ASC",
        "category": "category ASC, name ASC",
        "updated_at": "updated_at DESC, name ASC",
        "id": "id ASC",
    }
    order_sql = sort_map.get(first("sort", "name"), "name ASC, id ASC")

    try:
        limit = max(1, min(5000, int(first("limit", "1000"))))
    except ValueError:
        limit = 1000
    try:
        offset = max(0, int(first("offset", "0")))
    except ValueError:
        offset = 0

    total = db.execute(f"SELECT COUNT(*) FROM establishments {where_sql}", args).fetchone()[0]
    rows = db.execute(
        f"SELECT * FROM establishments {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
        [*args, limit, offset],
    ).fetchall()
    items = [serialize_establishment(r) for r in rows]

    include_obs = parse_bool(first("include_observations") or first("expand"), False)
    if include_obs and items:
        obs_map = fetch_observations_map(db, [x["id"] for x in items])
        for item in items:
            item["observations"] = obs_map.get(item["id"], [])

    return {
        "total": total,
        "count": len(items),
        "limit": limit,
        "offset": offset,
        "filters": {
            "type": raw_type or None,
            "neighborhood": neighborhood or None,
            "official_neighborhood": official_neighborhood or None,
            "category": category or None,
            "price": price or None,
            "q": search or None,
        },
        "items": items,
    }


def compute_stats(db: sqlite3.Connection) -> dict[str, Any]:
    total_locals = db.execute("SELECT COUNT(*) FROM establishments").fetchone()[0]
    total_restaurants = db.execute(
        "SELECT COUNT(*) FROM establishments WHERE venue_type='restaurant'"
    ).fetchone()[0]
    total_obs = db.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    avg_obs = db.execute("SELECT AVG(price) FROM observations").fetchone()[0]
    with_website = db.execute(
        "SELECT COUNT(*) FROM establishments WHERE website != '' "
        "AND website NOT LIKE '%opendata-ajuntament.barcelona.cat%'"
    ).fetchone()[0]
    with_observations = db.execute(
        "SELECT COUNT(DISTINCT establishment_id) FROM observations"
    ).fetchone()[0]

    by_neighborhood = [
        {"neighborhood": r[0], "count": r[1]}
        for r in db.execute(
            "SELECT neighborhood, COUNT(*) AS c FROM establishments GROUP BY neighborhood ORDER BY c DESC"
        )
    ]
    by_official_neighborhood = [
        {"official_neighborhood": r[0] or "Sin especificar", "count": r[1]}
        for r in db.execute(
            "SELECT official_neighborhood, COUNT(*) AS c FROM establishments GROUP BY official_neighborhood ORDER BY c DESC"
        )
    ]
    by_venue_type = [
        {
            "venue_type": r[0],
            "label": VENUE_TYPE_LABELS.get(r[0], r[0]),
            "count": r[1],
        }
        for r in db.execute(
            "SELECT venue_type, COUNT(*) AS c FROM establishments GROUP BY venue_type ORDER BY c DESC"
        )
    ]
    by_category = [
        {"category": r[0], "count": r[1]}
        for r in db.execute(
            "SELECT category, COUNT(*) AS c FROM establishments GROUP BY category ORDER BY c DESC LIMIT 20"
        )
    ]
    by_source = [
        {"source": r[0], "count": r[1]}
        for r in db.execute(
            "SELECT source, COUNT(*) AS c FROM establishments GROUP BY source ORDER BY c DESC"
        )
    ]
    sync_runs = [
        dict(r)
        for r in db.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 10")
    ]

    return {
        "total_locals": total_locals,
        "total_restaurants": total_restaurants,
        "total_other_locals": total_locals - total_restaurants,
        "with_website": with_website,
        "with_observations": with_observations,
        "total_observations": total_obs,
        "average_observed_price": round(avg_obs, 2) if avg_obs is not None else None,
        "by_neighborhood": by_neighborhood,
        "by_official_neighborhood": by_official_neighborhood,
        "by_venue_type": by_venue_type,
        "by_category": by_category,
        "by_source": by_source,
        "sync_runs": sync_runs,
    }


def upsert_establishments(
    db: sqlite3.Connection,
    items: list[dict[str, Any]],
    provider: str,
    scope: str,
) -> dict[str, Any]:
    existing_rows = [dict(r) for r in db.execute("SELECT * FROM establishments")]
    by_ext = {r["external_id"]: r for r in existing_rows if r.get("external_id")}
    by_name: dict[str, list[dict[str, Any]]] = {}
    for r in existing_rows:
        by_name.setdefault(normalize_key(r["name"]), []).append(r)

    inserted = 0
    updated = 0

    for item in items:
        ext_id = (item.get("external_id") or "").strip()
        matched = by_ext.get(ext_id) if ext_id else None

        if matched is None:
            for cand in by_name.get(normalize_key(item["name"]), []):
                if cand.get("lat") is not None and item.get("lat") is not None:
                    if _approx_distance_m(cand["lat"], cand["lon"], item["lat"], item["lon"]) < 100.0:
                        matched = cand
                        break
                elif cand.get("neighborhood", "").lower() == item.get("neighborhood", "").lower():
                    matched = cand
                    break

        if matched is not None:
            # Enrich missing fields without overwriting curated values
            new_category = matched["category"]
            if new_category in ("Restauración", "") and item.get("category") not in ("Restauración", ""):
                new_category = item["category"]
            db.execute(
                """
                UPDATE establishments SET
                    venue_type = CASE WHEN venue_type='' OR venue_type='restaurant' THEN ? ELSE venue_type END,
                    neighborhood = CASE WHEN neighborhood='' THEN ? ELSE neighborhood END,
                    official_neighborhood = COALESCE(NULLIF(official_neighborhood,''), ?),
                    category = ?,
                    address = COALESCE(NULLIF(address,''), ?),
                    postal_code = COALESCE(NULLIF(postal_code,''), ?),
                    lat = COALESCE(lat, ?),
                    lon = COALESCE(lon, ?),
                    phone = COALESCE(NULLIF(phone,''), ?),
                    website = COALESCE(NULLIF(website,''), ?),
                    opening_hours = COALESCE(NULLIF(opening_hours,''), ?),
                    external_id = COALESCE(NULLIF(external_id,''), ?),
                    commercial_axis = COALESCE(NULLIF(commercial_axis,''), ?),
                    has_tasting = MAX(has_tasting, ?),
                    is_nightlife = MAX(is_nightlife, ?),
                    source_url = CASE
                        WHEN source_url='' OR source_url LIKE '%opendata-ajuntament.barcelona.cat%'
                        THEN COALESCE(NULLIF(?,''), source_url)
                        ELSE source_url
                    END,
                    verified = MAX(verified, ?),
                    updated_at = COALESCE(NULLIF(?, ''), updated_at)
                WHERE id = ?
                """,
                (
                    item.get("venue_type", "restaurant"),
                    item.get("neighborhood", "Sant Gervasi"),
                    item.get("official_neighborhood", ""),
                    new_category,
                    item.get("address", ""),
                    item.get("postal_code", ""),
                    item.get("lat"),
                    item.get("lon"),
                    item.get("phone", ""),
                    item.get("website", ""),
                    item.get("opening_hours", ""),
                    ext_id,
                    item.get("commercial_axis", ""),
                    int(item.get("has_tasting", 0)),
                    int(item.get("is_nightlife", 0)),
                    item.get("source_url", ""),
                    int(item.get("verified", 1)),
                    item.get("updated_at", ""),
                    matched["id"],
                ),
            )
            updated += 1
        else:
            cur = db.execute(
                """
                INSERT INTO establishments(
                    name, neighborhood, category, price, source, source_url,
                    venue_type, official_neighborhood, address, postal_code,
                    lat, lon, phone, website, opening_hours, external_id,
                    commercial_axis, has_tasting, is_nightlife, verified, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    item["name"].strip(),
                    item.get("neighborhood", "Sant Gervasi"),
                    item.get("category", "Restauración"),
                    item.get("price", "€€"),
                    item.get("source", "Barcelona Open Data"),
                    item.get("source_url", ""),
                    item.get("venue_type", "restaurant"),
                    item.get("official_neighborhood", ""),
                    item.get("address", ""),
                    item.get("postal_code", ""),
                    item.get("lat"),
                    item.get("lon"),
                    item.get("phone", ""),
                    item.get("website", ""),
                    item.get("opening_hours", ""),
                    ext_id,
                    item.get("commercial_axis", ""),
                    int(item.get("has_tasting", 0)),
                    int(item.get("is_nightlife", 0)),
                    int(item.get("verified", 1)),
                    item.get("updated_at", datetime.date.today().isoformat()),
                ),
            )
            new_row = dict(item)
            new_row["id"] = cur.lastrowid
            if ext_id:
                by_ext[ext_id] = new_row
            by_name.setdefault(normalize_key(item["name"]), []).append(new_row)
            inserted += 1

    now_iso = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    db.execute(
        "INSERT INTO sync_runs(provider, scope, fetched, inserted, updated, status, message, created_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (provider, scope, len(items), inserted, updated, "ok", "", now_iso),
    )
    return {
        "provider": provider,
        "scope": scope,
        "fetched": len(items),
        "inserted": inserted,
        "updated": updated,
    }


def run_provider_fetch(
    provider: str = "bcn_all",
    district: str = "Sarrià-Sant Gervasi",
    include_bakeries: bool = True,
    include_hotels: bool = False,
) -> list[dict[str, Any]]:
    prov = (provider or "bcn_all").strip().lower()
    if prov == "bcn_restaurants":
        return fetch_bcn_restaurants(district=district)
    if prov == "bcn_locals":
        return fetch_bcn_locals(
            district=district,
            include_bakeries=include_bakeries,
            include_hotels=include_hotels,
        )
    if prov == "overpass":
        return fetch_overpass_locals()
    if prov == "all":
        items = fetch_bcn_all(
            district=district,
            include_bakeries=include_bakeries,
            include_hotels=include_hotels,
        )
        try:
            items.extend(fetch_overpass_locals())
        except Exception:
            pass
        return items
    return fetch_bcn_all(
        district=district,
        include_bakeries=include_bakeries,
        include_hotels=include_hotels,
    )


def rows_to_csv(rows: list[dict[str, Any]], fields: list[str]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8-sig")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, directory=str(ROOT), **kw)

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.end_headers()

    def send_json(self, obj: Any, status: int = 200) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_csv(self, data: bytes, filename: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8")) if raw else {}

    def _split_url(self) -> tuple[str, dict[str, list[str]]]:
        parsed = urllib.parse.urlsplit(self.path)
        return parsed.path.rstrip("/") or "/", urllib.parse.parse_qs(parsed.query)

    def _parse_id_route(self, path: str) -> int | None:
        for prefix in ("/api/establishments/", "/api/locals/", "/api/restaurants/"):
            if path.startswith(prefix):
                tail = path[len(prefix) :]
                if tail.isdigit():
                    return int(tail)
        return None

    def do_GET(self) -> None:
        path, params = self._split_url()
        fmt = (params.get("format", ["json"])[0] or "json").lower()

        if path == "/api/health":
            with connect() as d:
                est_count = d.execute("SELECT COUNT(*) FROM establishments").fetchone()[0]
                obs_count = d.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
                last_sync = d.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
            return self.send_json(
                {
                    "ok": True,
                    "database": "sqlite",
                    "establishments": est_count,
                    "observations": obs_count,
                    "last_sync": dict(last_sync) if last_sync else None,
                }
            )

        if path == "/api/docs":
            return self.send_json(
                {
                    "name": "Gastro Intelligence API",
                    "version": "1.0",
                    "endpoints": {
                        "GET /api/locals": "List & filter all locals and restaurants (params: type, neighborhood, official_neighborhood, category, price, source, q, has_coords, has_tasting, is_nightlife, verified, include_observations, sort, limit, offset, format=json|csv)",
                        "GET /api/restaurants": "List & filter restaurants (defaults type=restaurant unless all=1; supports same params as /api/locals)",
                        "GET /api/locals/<id>": "Get full detail and price observations for one local/restaurant",
                        "GET /api/restaurants/<id>": "Alias of /api/locals/<id>",
                        "GET /api/locals/live": "Fetch live upstream locals/restaurants from Barcelona Open Data or Overpass (params: provider=bcn_all|bcn_restaurants|bcn_locals|overpass, district, include_bakeries, type, neighborhood, q, limit, save=1|0)",
                        "POST /api/locals/fetch": "Obtain & upsert all locals and restaurants data into SQLite (body: {provider, district, include_bakeries, include_hotels, dry_run})",
                        "GET /api/stats": "Aggregated counts by neighborhood, venue_type, category, source, and sync history",
                        "GET /api/observations": "List & filter price observations (params: establishment_id, category, product, verified, min_price, max_price, q, format=json|csv)",
                        "GET /api/data": "Dashboard bootstrap payload (establishments, products, stats)",
                        "POST /api/establishments": "Create a local/restaurant",
                        "PUT /api/establishments/<id>": "Update a local/restaurant",
                        "DELETE /api/establishments/<id>": "Delete a local/restaurant",
                        "POST /api/observations": "Create a price observation",
                        "DELETE /api/observations/<id>": "Delete a price observation",
                        "POST /api/import": "Bulk import locals/restaurants JSON array",
                        "POST /api/sync": "Extract JSON-LD MenuItem/Product prices from restaurant websites",
                    },
                }
            )

        if path == "/api/stats":
            with connect() as d:
                return self.send_json(compute_stats(d))

        if path == "/api/data":
            with connect() as d:
                es = [
                    serialize_establishment(x)
                    for x in d.execute("SELECT * FROM establishments ORDER BY name ASC, id ASC")
                ]
                ps = [
                    dict(x)
                    for x in d.execute(
                        "SELECT o.id, o.product, o.establishment_id, o.category, o.price, "
                        "o.source, o.source_url, o.verified, o.observed_on AS date, "
                        "e.name AS establishment, e.neighborhood, e.venue_type "
                        "FROM observations o JOIN establishments e ON e.id = o.establishment_id "
                        "ORDER BY o.verified DESC, o.observed_on DESC, o.id DESC"
                    )
                ]
                stats = compute_stats(d)
            return self.send_json(
                {"establishments": es, "products": ps, "stats": stats, "sample": False}
            )

        if path == "/api/locals/live":
            try:
                provider = params.get("provider", ["bcn_all"])[0]
                district = params.get("district", ["Sarrià-Sant Gervasi"])[0]
                include_bakeries = parse_bool(params.get("include_bakeries", ["1"])[0], True)
                include_hotels = parse_bool(params.get("include_hotels", ["0"])[0], False)
                save = parse_bool(params.get("save", ["0"])[0], False)

                items = run_provider_fetch(
                    provider=provider,
                    district=district,
                    include_bakeries=include_bakeries,
                    include_hotels=include_hotels,
                )
                sync_summary = None
                if save:
                    with connect() as d:
                        sync_summary = upsert_establishments(
                            d, items, provider=provider, scope=district
                        )

                # Optional in-memory filtering for live endpoint
                ftype = (params.get("type", [""])[0] or "").strip().lower()
                fneigh = (params.get("neighborhood", [""])[0] or "").strip().lower()
                fq = (params.get("q", [""])[0] or "").strip().lower()
                filtered = [
                    x
                    for x in items
                    if (not ftype or x.get("venue_type", "").lower() == ftype)
                    and (not fneigh or x.get("neighborhood", "").lower() == fneigh)
                    and (
                        not fq
                        or fq in x.get("name", "").lower()
                        or fq in x.get("address", "").lower()
                        or fq in x.get("category", "").lower()
                    )
                ]
                limit = int(params.get("limit", ["500"])[0] or "500")
                sliced = filtered[: max(1, min(5000, limit))]
                if fmt == "csv":
                    return self.send_csv(rows_to_csv(sliced, CSV_LOCAL_FIELDS), "locals-live.csv")
                return self.send_json(
                    {
                        "provider": provider,
                        "district": district,
                        "total": len(filtered),
                        "count": len(sliced),
                        "saved": sync_summary,
                        "items": sliced,
                    }
                )
            except Exception as err:
                return self.send_json({"error": str(err)}, 502)

        if path in ("/api/locals", "/api/establishments", "/api/restaurants"):
            default_type = "restaurant" if path == "/api/restaurants" else None
            with connect() as d:
                result = query_establishments(d, params, default_type=default_type)
            if fmt == "csv":
                fname = "restaurants.csv" if path == "/api/restaurants" else "locals.csv"
                return self.send_csv(rows_to_csv(result["items"], CSV_LOCAL_FIELDS), fname)
            return self.send_json(result)

        item_id = self._parse_id_route(path)
        if item_id is not None:
            with connect() as d:
                row = d.execute("SELECT * FROM establishments WHERE id=?", (item_id,)).fetchone()
                if not row:
                    return self.send_json({"error": "Establecimiento no encontrado"}, 404)
                item = serialize_establishment(row)
                item["observations"] = fetch_observations_map(d, [item_id]).get(item_id, [])
            return self.send_json(item)

        if path == "/api/observations":
            with connect() as d:
                clauses: list[str] = []
                args: list[Any] = []
                if params.get("establishment_id"):
                    clauses.append("o.establishment_id = ?")
                    args.append(int(params["establishment_id"][0]))
                if params.get("category"):
                    clauses.append("LOWER(o.category) LIKE LOWER(?)")
                    args.append(f"%{params['category'][0]}%")
                if params.get("product"):
                    clauses.append("LOWER(o.product) LIKE LOWER(?)")
                    args.append(f"%{params['product'][0]}%")
                if params.get("verified") and params["verified"][0] in ("0", "1"):
                    clauses.append("o.verified = ?")
                    args.append(int(params["verified"][0]))
                if params.get("min_price"):
                    clauses.append("o.price >= ?")
                    args.append(float(params["min_price"][0]))
                if params.get("max_price"):
                    clauses.append("o.price <= ?")
                    args.append(float(params["max_price"][0]))
                if params.get("q"):
                    like = f"%{params['q'][0]}%"
                    clauses.append(
                        "(LOWER(o.product) LIKE LOWER(?) OR LOWER(e.name) LIKE LOWER(?))"
                    )
                    args.extend([like, like])
                where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
                rows = [
                    dict(r)
                    for r in d.execute(
                        "SELECT o.id, o.product, o.establishment_id, o.category, o.price, "
                        "o.source, o.source_url, o.verified, o.observed_on AS date, "
                        "e.name AS establishment, e.neighborhood, e.venue_type "
                        f"FROM observations o JOIN establishments e ON e.id = o.establishment_id {where_sql} "
                        "ORDER BY o.verified DESC, o.observed_on DESC, o.id DESC",
                        args,
                    )
                ]
            if fmt == "csv":
                fields = [
                    "id",
                    "product",
                    "establishment_id",
                    "establishment",
                    "neighborhood",
                    "category",
                    "price",
                    "source",
                    "source_url",
                    "verified",
                    "date",
                ]
                return self.send_csv(rows_to_csv(rows, fields), "observations.csv")
            return self.send_json({"total": len(rows), "items": rows})

        if path.startswith("/api/"):
            return self.send_json({"error": "Ruta no encontrada"}, 404)

        return super().do_GET()

    def do_POST(self) -> None:
        path, _ = self._split_url()
        try:
            x = self.body()

            if path in ("/api/locals/fetch", "/api/discover"):
                provider = str(x.get("provider", "bcn_all"))
                district = str(x.get("district", "Sarrià-Sant Gervasi"))
                include_bakeries = parse_bool(x.get("include_bakeries", True), True)
                include_hotels = parse_bool(x.get("include_hotels", False), False)
                dry_run = parse_bool(x.get("dry_run", False), False)

                items = run_provider_fetch(
                    provider=provider,
                    district=district,
                    include_bakeries=include_bakeries,
                    include_hotels=include_hotels,
                )
                if dry_run:
                    return self.send_json(
                        {
                            "ok": True,
                            "dry_run": True,
                            "provider": provider,
                            "district": district,
                            "fetched": len(items),
                            "preview": items[:25],
                        }
                    )
                with connect() as d:
                    summary = upsert_establishments(d, items, provider=provider, scope=district)
                    stats = compute_stats(d)
                return self.send_json({"ok": True, **summary, "stats": stats})

            if path == "/api/import":
                records = x.get("items") or x.get("establishments") or []
                if not isinstance(records, list):
                    return self.send_json({"error": "Se esperaba una lista en 'items'"}, 400)
                normalized = []
                for rec in records:
                    if not isinstance(rec, dict) or not str(rec.get("name", "")).strip():
                        continue
                    normalized.append(
                        {
                            "name": str(rec["name"]).strip(),
                            "neighborhood": str(rec.get("neighborhood", "Sant Gervasi")),
                            "official_neighborhood": str(rec.get("official_neighborhood", "")),
                            "category": str(rec.get("category", "Restauración")),
                            "price": str(rec.get("price", "€€")),
                            "venue_type": str(rec.get("venue_type", "restaurant")),
                            "address": str(rec.get("address", "")),
                            "postal_code": str(rec.get("postal_code", "")),
                            "lat": rec.get("lat"),
                            "lon": rec.get("lon"),
                            "phone": str(rec.get("phone", "")),
                            "website": str(rec.get("website", "")),
                            "opening_hours": str(rec.get("opening_hours", "")),
                            "external_id": str(rec.get("external_id", "")),
                            "source": str(rec.get("source", "Importación JSON")),
                            "source_url": str(rec.get("source_url", "")),
                            "verified": int(parse_bool(rec.get("verified", False), False)),
                        }
                    )
                with connect() as d:
                    summary = upsert_establishments(
                        d, normalized, provider="manual_import", scope="custom"
                    )
                return self.send_json({"ok": True, **summary}, 201)

            if path == "/api/observations/import":
                records = x.get("items") or x.get("observations") or []
                if not isinstance(records, list):
                    return self.send_json({"error": "Se esperaba una lista en 'items'"}, 400)
                saved = 0
                today = datetime.date.today().isoformat()
                with connect() as d:
                    by_name = {
                        normalize_key(r["name"]): r["id"]
                        for r in d.execute("SELECT id, name FROM establishments")
                    }
                    for rec in records:
                        if not isinstance(rec, dict):
                            continue
                        est_id = rec.get("establishment_id")
                        if not est_id and rec.get("establishment"):
                            est_id = by_name.get(normalize_key(str(rec["establishment"])))
                        if not est_id or not rec.get("product") or rec.get("price") is None:
                            continue
                        src_url = str(rec.get("source_url", "")).strip()
                        d.execute(
                            "INSERT INTO observations(product,establishment_id,category,price,source,observed_on,source_url,verified) "
                            "VALUES(?,?,?,?,?,?,?,?)",
                            (
                                str(rec["product"]).strip(),
                                int(est_id),
                                str(rec.get("category", "Carta")).strip(),
                                float(rec["price"]),
                                str(rec.get("source", "Importación JSON")).strip(),
                                str(rec.get("date", today)),
                                src_url,
                                1 if src_url.startswith("http") else 0,
                            ),
                        )
                        saved += 1
                return self.send_json({"ok": True, "saved": saved}, 201)

            if path == "/api/sync":
                results = []
                target_id = x.get("establishment_id")
                max_sites = int(x.get("limit", 25))
                max_per_venue = max(1, min(60, int(x.get("max_per_venue", 30))))
                only_missing = parse_bool(x.get("only_missing", True), True)
                total_saved = 0
                total_updated = 0
                total_skipped = 0
                today = datetime.date.today().isoformat()
                with connect() as d:
                    sql = (
                        "SELECT id, name, website, source_url FROM establishments "
                        "WHERE (website != '' OR (source_url != '' "
                        "AND source_url NOT LIKE '%opendata-ajuntament.barcelona.cat%' "
                        "AND source_url NOT LIKE '%openstreetmap.org%')) "
                    )
                    args: list[Any] = []
                    if target_id:
                        sql += "AND id = ? "
                        args.append(int(target_id))
                    elif only_missing:
                        sql += "AND id NOT IN (SELECT DISTINCT establishment_id FROM observations) "
                    sql += "ORDER BY id ASC LIMIT ?"
                    args.append(max(1, min(150, max_sites)))
                    venues = [dict(r) for r in d.execute(sql, args)]

                    for v in venues:
                        target_url = v["website"] or v["source_url"]
                        try:
                            items = collect_menu_prices(target_url, max_items=max_per_venue)
                            existing = {
                                normalize_key(r["product"]): dict(r)
                                for r in d.execute(
                                    "SELECT id, product, price FROM observations WHERE establishment_id=?",
                                    (v["id"],),
                                )
                            }
                            saved = 0
                            updated = 0
                            skipped = 0
                            for name, price, category, exact_url in items:
                                k = normalize_key(name)
                                prev = existing.get(k)
                                if prev is not None:
                                    if abs(float(prev["price"]) - float(price)) > 0.01:
                                        d.execute(
                                            "UPDATE observations SET price=?, category=?, source=?, observed_on=?, source_url=?, verified=1 WHERE id=?",
                                            (
                                                price,
                                                str(category),
                                                "Carta pública (Web/PDF)",
                                                today,
                                                exact_url,
                                                prev["id"],
                                            ),
                                        )
                                        updated += 1
                                    else:
                                        skipped += 1
                                    continue
                                d.execute(
                                    "INSERT INTO observations(product,establishment_id,category,price,source,observed_on,source_url,verified) "
                                    "VALUES(?,?,?,?,?,?,?,1)",
                                    (
                                        name,
                                        v["id"],
                                        str(category),
                                        price,
                                        "Carta pública (Web/PDF)",
                                        today,
                                        exact_url,
                                    ),
                                )
                                existing[k] = {"id": -1, "product": name, "price": price}
                                saved += 1
                            total_saved += saved
                            total_updated += updated
                            total_skipped += skipped
                            results.append(
                                {
                                    "id": v["id"],
                                    "establishment": v["name"],
                                    "url": target_url,
                                    "saved": saved,
                                    "updated": updated,
                                    "skipped": skipped,
                                    "status": "ok" if (saved or updated or skipped) else "no_prices_found",
                                }
                            )
                        except Exception as err:
                            results.append(
                                {
                                    "id": v["id"],
                                    "establishment": v["name"],
                                    "url": target_url,
                                    "saved": 0,
                                    "status": "error",
                                    "message": str(err),
                                }
                            )
                with_prices = sum(1 for r in results if r.get("saved") or r.get("updated") or r.get("skipped"))
                return self.send_json(
                    {
                        "ok": True,
                        "checked": len(venues),
                        "with_prices": with_prices,
                        "saved": total_saved,
                        "updated": total_updated,
                        "skipped": total_skipped,
                        "results": results,
                        "note": "Extrae precios de JSON-LD, cartas HTML y cartas PDF públicas con enlace exacto a la fuente.",
                    }
                )

            with connect() as d:
                if path in ("/api/establishments", "/api/locals", "/api/restaurants"):
                    default_vtype = "restaurant" if path == "/api/restaurants" else "restaurant"
                    website = str(x.get("website", "")).strip()
                    source_url = str(x.get("source_url", "")).strip() or website
                    cur = d.execute(
                        """
                        INSERT INTO establishments(
                            name, neighborhood, category, price, source, source_url,
                            venue_type, official_neighborhood, address, postal_code,
                            lat, lon, phone, website, opening_hours, updated_at
                        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            x["name"].strip(),
                            x["neighborhood"],
                            x["category"].strip(),
                            x.get("price", "€€"),
                            x.get("source", "Usuario"),
                            source_url,
                            x.get("venue_type", default_vtype),
                            x.get("official_neighborhood", ""),
                            x.get("address", "").strip(),
                            x.get("postal_code", "").strip(),
                            float(x["lat"]) if x.get("lat") not in (None, "") else None,
                            float(x["lon"]) if x.get("lon") not in (None, "") else None,
                            x.get("phone", "").strip(),
                            website,
                            x.get("opening_hours", "").strip(),
                            datetime.date.today().isoformat(),
                        ),
                    )
                    return self.send_json({"id": cur.lastrowid}, 201)

                if path == "/api/observations":
                    cur = d.execute(
                        "INSERT INTO observations(product,establishment_id,category,price,source,observed_on,source_url,verified) "
                        "VALUES(?,?,?,?,?,?,?,?)",
                        (
                            x["product"].strip(),
                            int(x["establishment_id"]),
                            x["category"].strip(),
                            float(x["price"]),
                            x["source"].strip(),
                            x["date"],
                            x.get("source_url", "").strip(),
                            1 if x.get("source_url", "").strip().startswith("http") else 0,
                        ),
                    )
                    return self.send_json({"id": cur.lastrowid}, 201)

            return self.send_json({"error": "Ruta no encontrada"}, 404)
        except (ValueError, KeyError, TypeError, sqlite3.Error, json.JSONDecodeError) as e:
            return self.send_json({"error": str(e)}, 400)
        except Exception as e:
            return self.send_json({"error": str(e)}, 502)

    def do_PUT(self) -> None:
        path, _ = self._split_url()
        ident = self._parse_id_route(path)
        if ident is None:
            return self.send_json({"error": "ID inválido"}, 400)
        try:
            x = self.body()
            with connect() as d:
                existing = d.execute("SELECT * FROM establishments WHERE id=?", (ident,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Establecimiento no encontrado"}, 404)
                cur_row = dict(existing)
                website = x.get("website", cur_row.get("website", "")).strip()
                source_url = x.get("source_url", cur_row.get("source_url", "")).strip() or website
                d.execute(
                    """
                    UPDATE establishments SET
                        name=?, neighborhood=?, category=?, price=?, source_url=?,
                        venue_type=?, address=?, phone=?, website=?, opening_hours=?,
                        updated_at=?
                    WHERE id=?
                    """,
                    (
                        x.get("name", cur_row["name"]).strip(),
                        x.get("neighborhood", cur_row["neighborhood"]),
                        x.get("category", cur_row["category"]).strip(),
                        x.get("price", cur_row["price"]),
                        source_url,
                        x.get("venue_type", cur_row.get("venue_type", "restaurant")),
                        x.get("address", cur_row.get("address", "")).strip(),
                        x.get("phone", cur_row.get("phone", "")).strip(),
                        website,
                        x.get("opening_hours", cur_row.get("opening_hours", "")).strip(),
                        datetime.date.today().isoformat(),
                        ident,
                    ),
                )
            return self.send_json({"ok": True})
        except Exception as e:
            return self.send_json({"error": str(e)}, 400)

    def do_DELETE(self) -> None:
        path, _ = self._split_url()
        ident = self._parse_id_route(path)
        if ident is not None:
            with connect() as d:
                cur = d.execute("DELETE FROM establishments WHERE id=?", (ident,))
                if cur.rowcount == 0:
                    return self.send_json({"error": "Establecimiento no encontrado"}, 404)
            return self.send_json({"ok": True})

        if path.startswith("/api/observations/"):
            tail = path[len("/api/observations/") :]
            if tail.isdigit():
                with connect() as d:
                    cur = d.execute("DELETE FROM observations WHERE id=?", (int(tail),))
                    if cur.rowcount == 0:
                        return self.send_json({"error": "Observación no encontrada"}, 404)
                return self.send_json({"ok": True})

        return self.send_json({"error": "Ruta no encontrada"}, 404)


if __name__ == "__main__":
    init()
    port = int(os.environ.get("PORT", "4173"))
    print(f"Gastro Intelligence en http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
