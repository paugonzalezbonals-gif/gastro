#!/usr/bin/env python3
"""Data acquisition providers for Gastro Intelligence (Barcelona Open Data, OSM Overpass, HTML/PDF/JSON-LD menus)."""

from __future__ import annotations

import datetime
import html
import json
import math
import os
import re
import subprocess
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from typing import Any

from bs4 import BeautifulSoup

BCN_CKAN_DATASTORE = "https://opendata-ajuntament.barcelona.cat/data/api/3/action/datastore_search"
BCN_RESTAURANTS_RESOURCE = "bce0486e-370e-4a72-903f-024ba8902ae1"
BCN_RESTAURANTS_JSON_URL = (
    "https://opendata-ajuntament.barcelona.cat/data/dataset/"
    "b4d2cc2f-67dc-481a-a7cb-1999fd0d5740/resource/2530721a-ae2f-4349-abc5-9b3f11534c5c/download"
)
BCN_LOCALS_2024_RESOURCE = "38babeec-5c47-43d3-84e7-b13a4b89004f"
BCN_RESTAURANTS_DATASET_URL = (
    "https://opendata-ajuntament.barcelona.cat/data/en/dataset/equipament-restaurants"
)
BCN_LOCALS_DATASET_URL = (
    "https://opendata-ajuntament.barcelona.cat/data/en/dataset/cens-locals-planta-baixa-act-economica"
)

OVERPASS_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html, application/pdf, */*",
}

# Sarrià-Sant Gervasi bounding box (SW lat, SW lon, NE lat, NE lon)
DEFAULT_BBOX = (41.3880, 2.1100, 41.4150, 2.1560)

SANTALO_STREETS = (
    "santalo",
    "santaló",
    "rector ubach",
    "maria cubi",
    "marià cubí",
    "mariano cubi",
    "amigo",
    "amigó",
    "calvet",
    "laforja",
    "madrazo",
    "plaça adria",
    "pl adria",
    "plaza adria",
)

CUISINE_KEYWORDS = [
    (("sushi", "japones", "japonès", "japanese", "ramen", "izakaya", "nomo", "koy", "robata"), "Japonesa"),
    (("peru", "ceviche", "tigre", "nikkei", "chifa"), "Peruana"),
    (("italian", "italia", "pizz", "trattoria", "osteria", "pasta", "focaccia"), "Italiana"),
    (("tapas", "tapes", "bodega", "vermut", "taberna", "pincho", "pintxo"), "Tapas"),
    (("catalan", "catalana", "braseria", "brasa", "fonda", "masia", "calçot", "arros", "paella"), "Catalana"),
    (("mexic", "taco", "taqueria", "burrito", "cantina"), "Mexicana"),
    (("asiat", "thai", "tailand", "vietnam", "wok", "xin", "chino", "chinese", "korean", "corea", "poke", "hindu", "indi"), "Asiática"),
    (("burger", "hamburg", "smash", "grill"), "Hamburguesas"),
    (("mediterr", "marisc", "peix", "pescado"), "Mediterránea"),
    (("vega", "veget", "plant", "salad", "healthy", "honest greens", "bowl"), "Saludable / Vegetariana"),
    (("franc", "bistro", "creper"), "Francesa"),
    (("liban", "turc", "kebab", "arab", "falafel", "orient"), "Oriente Medio"),
]

VENUE_TYPE_LABELS = {
    "restaurant": "Restaurante",
    "bar_cafe": "Bar / Cafetería",
    "takeaway": "Take away / Rápida",
    "nightlife_bar": "Bar musical / Pub",
    "cocktail_bar": "Coctelería / Xampanyeria",
    "bakery_gelateria": "Panadería / Pastelería / Heladería",
    "food_tasting": "Alimentación con degustación",
    "hotel": "Alojamiento",
}

MENU_LINK_KEYWORDS = (
    "carta",
    "menu",
    "menú",
    "plats",
    "platos",
    "migdia",
    "mediodia",
    "mediodía",
    "desayun",
    "brunch",
    "precios",
    "preus",
    "food",
    "tapas",
    "tapes",
    "delivery",
    "take-away",
    "takeaway",
)

BAD_LINK_KEYWORDS = (
    "instagram",
    "facebook",
    "twitter",
    "tiktok",
    "youtube",
    "whatsapp",
    "wa.me",
    "tel:",
    "mailto:",
    "privacidad",
    "privacy",
    "cookies",
    "aviso-legal",
    "legal",
    "alergenos",
    "alérgenos",
    "allergen",
    "vino",
    "vinos",
    "bodega",
    "wine",
    "cocktail",
    "coctel",
    "grupo",
    "eventos",
    "navidad",
    "nadal",
    "fin-de-ano",
    "sant-esteve",
)

NOISE_TEXT_RE = re.compile(
    r"(tel[eé]fon|fax|iva\b|incluido|inclòs|calle\b|carrer\b|\bc/\s|"
    r"080\d{2}|http|www\.|@|©|lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|"
    r"dilluns|dimarts|dimecres|dijous|divendres|dissabte|diumenge|"
    r"horario|horari|abierto|obert|reserva|al[eé]rgeno|gluten|suplemento|"
    r"m[ií]nimo|personas|comensales|precio\b|pvp\b|\d{2,3}\s*%|\bkg\b|\bml\b|\bcl\b)",
    re.I,
)

SECTION_KEYWORDS = (
    "para picar",
    "picoteo",
    "entrantes",
    "primers",
    "primeros",
    "segons",
    "segundos",
    "principales",
    "ensaladas",
    "amanides",
    "sopas",
    "sopes",
    "arroces",
    "arrossos",
    "pastas",
    "carnes",
    "carns",
    "pescados",
    "peix",
    "mariscos",
    "tapas",
    "tapes",
    "tortillas",
    "postres",
    "postre",
    "menú",
    "menu",
    "desayunos",
    "esmorzars",
    "brunch",
    "sushi",
    "nigiri",
    "maki",
    "rolls",
    "dim sum",
    "pizzas",
    "hamburguesas",
    "bocadillos",
    "entrepan",
    "bebidas",
    "begudes",
    "cafés",
    "vinos",
    "bodega",
)

SINGLE_LINE_PRICE_RE = re.compile(
    r"^(?P<name>.+?)\s*(?:[.\-·•]{2,}|\s)\s*(?:€\s*)?"
    r"(?P<price>\d{1,3}[.,]\d{2}|\d{1,3}\s*€)(?:\s*€)?\s*$"
)
STANDALONE_PRICE_RE = re.compile(
    r"^(?:€\s*)?(?P<price>\d{1,3}[.,]\d{2}|\d{1,3}\s*€)(?:\s*€)?\s*$"
)


def strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)
    )


def normalize_key(text: str) -> str:
    cleaned = strip_accents((text or "").lower())
    cleaned = re.sub(r"\b(restaurant|restaurante|bar|cafeteria|cafe|bodega|taberna|sl|sa)\b", " ", cleaned)
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def smart_title(name: str) -> str:
    raw = re.sub(r"\s+", " ", (name or "").strip())
    if not raw:
        return ""
    if raw.isupper() or raw.islower():
        small_words = {"de", "del", "la", "las", "el", "els", "les", "i", "y", "en", "a", "amb"}
        parts = raw.lower().split(" ")
        out = []
        for idx, word in enumerate(parts):
            if idx > 0 and word in small_words:
                out.append(word)
            elif len(word) <= 3 and word.isalpha() and word not in {"bar", "los", "las", "del", "san", "via", "can", "cal"}:
                out.append(word.title())
            else:
                out.append(word.capitalize())
        return " ".join(out)
    return raw


def safe_float(val: Any) -> float | None:
    if val in (None, "", "null"):
        return None
    try:
        num = float(str(val).replace(",", "."))
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def classify_neighborhood(
    official_neighborhood: str,
    address: str = "",
    lat: float | None = None,
    lon: float | None = None,
) -> str:
    """Map official Barcelona neighborhood and coordinates into the 4 target zones."""
    norm_addr = strip_accents((address or "").lower())
    norm_barri = strip_accents((official_neighborhood or "").lower())

    if any(street in norm_addr for street in SANTALO_STREETS):
        return "Santaló"
    if (
        lat is not None
        and lon is not None
        and 41.3944 <= lat <= 41.3992
        and 2.1404 <= lon <= 2.1474
        and ("galvany" in norm_barri or not norm_barri)
    ):
        return "Santaló"
    if "sarria" in norm_barri:
        return "Sarrià"
    if "galvany" in norm_barri:
        return "Galvany"
    if any(k in norm_barri for k in ("bonanova", "tres torres", "putxet", "farro", "sant gervasi", "vallvidrera")):
        return "Sant Gervasi"

    if lat is not None and lon is not None:
        if lon < 2.1285:
            return "Sarrià"
        if lat < 41.3995 and lon >= 2.1380:
            return "Galvany"
        return "Sant Gervasi"
    return "Sant Gervasi"


def infer_category(name: str, raw_category: str = "", venue_type: str = "restaurant") -> str:
    haystack = strip_accents(f"{name} {raw_category}".lower())
    for keywords, label in CUISINE_KEYWORDS:
        if any(k in haystack for k in keywords):
            return label

    if venue_type == "bar_cafe":
        if any(k in haystack for k in ("cafe", "coffee", "espresso", "tea", "granja", "esmorzar", "brunch")):
            return "Cafetería"
        return "Bar / Cafetería"
    if venue_type == "bakery_gelateria":
        if any(k in haystack for k in ("gelat", "helad", "ice")):
            return "Heladería / Chocolatería"
        return "Panadería / Pastelería"
    if venue_type == "takeaway":
        return "Comida preparada / Take away"
    if venue_type == "cocktail_bar":
        return "Coctelería"
    if venue_type == "nightlife_bar":
        return "Bar musical / Copas"
    if venue_type == "food_tasting":
        return "Degustación"
    if venue_type == "hotel":
        return "Alojamiento"
    return "Restauración"


def infer_price_tier(name: str, venue_type: str) -> str:
    if venue_type in ("bakery_gelateria", "takeaway", "bar_cafe", "food_tasting"):
        return "€"
    norm = strip_accents((name or "").lower())
    if any(k in norm for k in ("omakase", "michelin", "gourmet", "koy", "via veneto", "abac")):
        return "€€€€"
    return "€€"


def parse_timetable_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    text = re.sub(r"</tr\s*>", " | ", raw_html, flags=re.I)
    text = re.sub(r"</t[hd]\s*>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip(" |")
    return text[:220]


def _http_get_json(url: str, params: dict[str, str] | None = None, timeout: int = 25) -> Any:
    full_url = url
    if params:
        full_url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(full_url, headers=DEFAULT_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read().decode("utf-8", "replace"))


def _ckan_fetch_all(resource_id: str, filters: dict[str, Any], max_records: int = 2500) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    offset = 0
    page_size = 500
    filters_json = json.dumps(filters, ensure_ascii=False)
    while offset < max_records:
        payload = _http_get_json(
            BCN_CKAN_DATASTORE,
            {
                "resource_id": resource_id,
                "filters": filters_json,
                "limit": str(page_size),
                "offset": str(offset),
            },
        )
        result = payload.get("result", {})
        batch = result.get("records", [])
        if not batch:
            break
        records.extend(batch)
        total = int(result.get("total", len(records)))
        offset += len(batch)
        if offset >= total:
            break
    return records


def _fetch_bcn_restaurant_websites(district: str = "Sarrià-Sant Gervasi") -> dict[str, str]:
    """Fetch official website URLs keyed by register_id from equipament-restaurants JSON."""
    websites: dict[str, str] = {}
    try:
        data = _http_get_json(BCN_RESTAURANTS_JSON_URL, timeout=25)
        if not isinstance(data, list):
            return websites
        for rec in data:
            addrs = rec.get("addresses") or []
            if district and not any((a.get("district_name") or "").lower() == district.lower() for a in addrs):
                continue
            reg_id = str(rec.get("register_id") or "").strip()
            if not reg_id:
                continue
            for v in rec.get("values") or []:
                attr = (v.get("attribute_name") or "").strip().lower()
                val = str(v.get("value") or "").strip()
                if attr == "web" and val:
                    if not val.startswith(("http://", "https://")):
                        val = "https://" + val
                    websites[reg_id] = val
                    break
    except Exception:
        pass
    return websites


def fetch_bcn_restaurants(district: str = "Sarrià-Sant Gervasi") -> list[dict[str, Any]]:
    """Fetch official restaurant directory records from Barcelona Open Data (with websites)."""
    rows = _ckan_fetch_all(BCN_RESTAURANTS_RESOURCE, {"addresses_district_name": district})
    websites_by_id = _fetch_bcn_restaurant_websites(district=district)
    grouped: dict[str, dict[str, Any]] = {}

    for row in rows:
        reg_id = str(row.get("register_id") or row.get("_id") or "").lstrip("\ufeff").strip()
        if not reg_id:
            continue
        name = smart_title(row.get("name", ""))
        if not name:
            continue

        item = grouped.get(reg_id)
        if item is None:
            road = (row.get("addresses_road_name") or "").strip()
            num = str(row.get("addresses_start_street_number") or "").strip()
            address = f"{road}, {num}".strip(", ") if road else ""
            zip_code = str(row.get("addresses_zip_code") or "").strip()
            if zip_code and len(zip_code) == 4:
                zip_code = "0" + zip_code
            official_barri = (row.get("addresses_neighborhood_name") or "").strip()
            lat = safe_float(row.get("geo_epgs_4326_lat"))
            lon = safe_float(row.get("geo_epgs_4326_lon"))
            sec_filter = (row.get("secondary_filters_name") or "").strip()
            venue_type = (
                "cocktail_bar"
                if any(k in sec_filter.lower() for k in ("coctel", "xampany"))
                else "restaurant"
            )
            website = websites_by_id.get(reg_id, "")
            item = {
                "external_id": f"bcn_rest:{reg_id}",
                "name": name,
                "venue_type": venue_type,
                "neighborhood": classify_neighborhood(official_barri, address, lat, lon),
                "official_neighborhood": official_barri,
                "category": infer_category(name, sec_filter, venue_type),
                "price": infer_price_tier(name, venue_type),
                "address": address,
                "postal_code": zip_code,
                "lat": lat,
                "lon": lon,
                "phone": "",
                "website": website,
                "opening_hours": parse_timetable_html(row.get("timetable") or ""),
                "commercial_axis": "",
                "has_tasting": 1,
                "is_nightlife": 1 if venue_type == "cocktail_bar" else 0,
                "source": "Ajuntament de Barcelona · Equipaments Restaurants",
                "source_url": website or BCN_RESTAURANTS_DATASET_URL,
                "verified": 1,
                "updated_at": str(row.get("modified") or "")[:10],
            }
            grouped[reg_id] = item

        attr = (row.get("values_attribute_name") or "").strip().lower()
        val = str(row.get("values_value") or "").strip()
        if val:
            if any(k in attr for k in ("tel", "reserv", "inform", "centraleta")) and not item["phone"]:
                item["phone"] = val
            elif "web" in attr and not item["website"]:
                item["website"] = val if val.startswith("http") else f"https://{val}"
                item["source_url"] = item["website"]

    return list(grouped.values())


def _map_census_venue_type(activity: str) -> str:
    act = strip_accents((activity or "").lower())
    if "restaurants" in act:
        return "restaurant"
    if "take away" in act or "menjar rapid" in act:
        return "takeaway"
    if "bars especials" in act or "musicals" in act or "discoteques" in act or "pub" in act:
        return "nightlife_bar"
    if "xocolateries" in act or "geladeries" in act:
        return "bakery_gelateria"
    if "bars" in act or "cibercafe" in act:
        return "bar_cafe"
    if "pa, pastisseria" in act:
        return "bakery_gelateria"
    if "allotjament" in act:
        return "hotel"
    return "food_tasting"


def fetch_bcn_locals(
    district: str = "Sarrià-Sant Gervasi",
    include_bakeries: bool = True,
    include_hotels: bool = False,
) -> list[dict[str, Any]]:
    """Fetch commercial hospitality & food locals from Barcelona 2024 Commercial Census."""
    raw_rows = _ckan_fetch_all(
        BCN_LOCALS_2024_RESOURCE,
        {
            "Nom_Districte": district,
            "Nom_Grup_Activitat": "Restaurants, bars i hotels (Inclòs hostals, pensions i fondes)",
        },
    )
    if include_bakeries:
        food_rows = _ckan_fetch_all(
            BCN_LOCALS_2024_RESOURCE,
            {
                "Nom_Districte": district,
                "Nom_Grup_Activitat": "Quotidià alimentari",
            },
        )
        for r in food_rows:
            act = strip_accents((r.get("Nom_Activitat") or "").lower())
            if (
                "pastisseria" in act
                or "plats preparats" in act
                or (r.get("SN_Servei_Degustacio") or "").lower() == "si"
            ):
                raw_rows.append(r)

    results: list[dict[str, Any]] = []
    for row in raw_rows:
        activity = (row.get("Nom_Activitat") or "").strip()
        venue_type = _map_census_venue_type(activity)
        if venue_type == "hotel" and not include_hotels:
            continue

        raw_name = (row.get("Nom_Local") or "").strip()
        if not raw_name or raw_name.upper() in ("SN", "S/N", "SENSE NOM", "LOCAL BUIT"):
            continue
        name = smart_title(raw_name)

        road = smart_title(row.get("Nom_Via") or "")
        num = str(row.get("Num_Policia_Inicial") or "").strip()
        address = f"{road}, {num}".strip(", ") if road else ""
        official_barri = (row.get("Nom_Barri") or "").strip()
        lat = safe_float(row.get("Latitud"))
        lon = safe_float(row.get("Longitud"))
        ext_id = str(row.get("ID_Global") or row.get("_id") or "").lstrip("\ufeff").strip()

        results.append(
            {
                "external_id": f"bcn_local:{ext_id}",
                "name": name,
                "venue_type": venue_type,
                "neighborhood": classify_neighborhood(official_barri, address, lat, lon),
                "official_neighborhood": official_barri,
                "category": infer_category(name, activity, venue_type),
                "price": infer_price_tier(name, venue_type),
                "address": address,
                "postal_code": "",
                "lat": lat,
                "lon": lon,
                "phone": "",
                "website": "",
                "opening_hours": "",
                "commercial_axis": (row.get("Nom_Eix") or "").strip(),
                "has_tasting": 1 if (row.get("SN_Servei_Degustacio") or "").lower() == "si" else 0,
                "is_nightlife": 1 if (row.get("SN_Oci_Nocturn") or "").lower() == "si" else 0,
                "source": "Ajuntament de Barcelona · Cens Comercial 2024",
                "source_url": BCN_LOCALS_DATASET_URL,
                "verified": 1,
                "updated_at": str(row.get("Data_Revisio") or "")[:10],
            }
        )
    return results


def _approx_distance_m(lat1: float | None, lon1: float | None, lat2: float | None, lon2: float | None) -> float:
    if None in (lat1, lon1, lat2, lon2):
        return 99999.0
    dlat = (lat1 - lat2) * 111320.0
    dlon = (lon1 - lon2) * 111320.0 * math.cos(math.radians((lat1 + lat2) / 2.0))
    return math.hypot(dlat, dlon)


def fetch_bcn_all(
    district: str = "Sarrià-Sant Gervasi",
    include_bakeries: bool = True,
    include_hotels: bool = False,
) -> list[dict[str, Any]]:
    """Fetch and deduplicate both official Barcelona Open Data restaurant and local datasets."""
    restaurants = fetch_bcn_restaurants(district=district)
    locals_list = fetch_bcn_locals(
        district=district,
        include_bakeries=include_bakeries,
        include_hotels=include_hotels,
    )

    merged: list[dict[str, Any]] = list(restaurants)
    by_name: dict[str, list[dict[str, Any]]] = {}
    for item in merged:
        by_name.setdefault(normalize_key(item["name"]), []).append(item)

    for local in locals_list:
        key = normalize_key(local["name"])
        matched = None
        for cand in by_name.get(key, []):
            if _approx_distance_m(cand.get("lat"), cand.get("lon"), local.get("lat"), local.get("lon")) < 95.0:
                matched = cand
                break
        if matched is not None:
            if not matched.get("commercial_axis") and local.get("commercial_axis"):
                matched["commercial_axis"] = local["commercial_axis"]
            if local.get("has_tasting"):
                matched["has_tasting"] = 1
            if local.get("is_nightlife"):
                matched["is_nightlife"] = 1
            if not matched.get("address") and local.get("address"):
                matched["address"] = local["address"]
            if local.get("updated_at") and local["updated_at"] > (matched.get("updated_at") or ""):
                matched["updated_at"] = local["updated_at"]
            matched["source"] = "Ajuntament de Barcelona · Equipaments + Cens 2024"
        else:
            merged.append(local)
            by_name.setdefault(key, []).append(local)

    return merged


def fetch_overpass_locals(
    bbox: tuple[float, float, float, float] = DEFAULT_BBOX,
) -> list[dict[str, Any]]:
    """Fetch restaurants, cafes, bars, and bakeries from OpenStreetMap Overpass mirrors."""
    s, w, n, e = bbox
    query = (
        f"[out:json][timeout:25];("
        f'node["amenity"~"restaurant|cafe|bar|pub|fast_food|ice_cream"]({s},{w},{n},{e});'
        f'way["amenity"~"restaurant|cafe|bar|pub|fast_food|ice_cream"]({s},{w},{n},{e});'
        f'node["shop"~"bakery|pastry|coffee"]({s},{w},{n},{e});'
        f");out center;"
    )
    data = None
    last_err: Exception | None = None
    body = ("data=" + urllib.parse.quote(query)).encode("utf-8")
    for mirror in OVERPASS_MIRRORS:
        try:
            req = urllib.request.Request(mirror, data=body, headers=DEFAULT_HEADERS)
            with urllib.request.urlopen(req, timeout=22) as res:
                raw = res.read().decode("utf-8", "replace")
                if raw.lstrip().startswith("{"):
                    data = json.loads(raw)
                    break
        except Exception as exc:
            last_err = exc
    if data is None:
        raise RuntimeError(f"Overpass API unavailable: {last_err}")

    out: list[dict[str, Any]] = []
    for el in data.get("elements", []):
        tags = el.get("tags") or {}
        name = (tags.get("name") or "").strip()
        if not name:
            continue
        lat = safe_float(el.get("lat") or (el.get("center") or {}).get("lat"))
        lon = safe_float(el.get("lon") or (el.get("center") or {}).get("lon"))
        amenity = tags.get("amenity", "")
        shop = tags.get("shop", "")
        if amenity == "restaurant":
            vtype = "restaurant"
        elif amenity in ("cafe", "bar"):
            vtype = "bar_cafe"
        elif amenity == "pub":
            vtype = "nightlife_bar"
        elif amenity == "fast_food":
            vtype = "takeaway"
        elif amenity == "ice_cream" or shop in ("bakery", "pastry"):
            vtype = "bakery_gelateria"
        else:
            vtype = "bar_cafe"

        street = tags.get("addr:street", "")
        housenumber = tags.get("addr:housenumber", "")
        address = f"{street}, {housenumber}".strip(", ") if street else ""
        official_barri = tags.get("addr:suburb") or tags.get("addr:neighbourhood") or ""
        website = tags.get("website") or tags.get("contact:website") or ""
        if website and not website.startswith("http"):
            website = "https://" + website
        phone = tags.get("phone") or tags.get("contact:phone") or ""
        cuisine = tags.get("cuisine", "")

        out.append(
            {
                "external_id": f"osm:{el.get('type', 'node')}/{el.get('id')}",
                "name": name,
                "venue_type": vtype,
                "neighborhood": classify_neighborhood(official_barri, address, lat, lon),
                "official_neighborhood": official_barri,
                "category": infer_category(name, cuisine, vtype),
                "price": infer_price_tier(name, vtype),
                "address": address,
                "postal_code": tags.get("addr:postcode", ""),
                "lat": lat,
                "lon": lon,
                "phone": phone,
                "website": website,
                "opening_hours": tags.get("opening_hours", ""),
                "commercial_axis": "",
                "has_tasting": 1,
                "is_nightlife": 1 if vtype == "nightlife_bar" else 0,
                "source": "OpenStreetMap (Overpass API)",
                "source_url": website or f"https://www.openstreetmap.org/{el.get('type', 'node')}/{el.get('id')}",
                "verified": 1,
                "updated_at": datetime.date.today().isoformat(),
            }
        )
    return out


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    """Extract text from a PDF using macOS PDFKit via JXA (fast, zero Python deps)."""
    if not pdf_bytes or not pdf_bytes.lstrip().startswith(b"%PDF"):
        return ""
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(pdf_bytes)
            tmp_path = tmp.name
        js = (
            'ObjC.import("PDFKit");'
            "function run(argv){"
            "var d=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));"
            'if(!d)return "";'
            "var o=[];"
            "for(var i=0;i<d.pageCount;i++){"
            "var g=d.pageAtIndex(i);"
            "if(g&&g.string)o.push(ObjC.unwrap(g.string));"
            "}"
            "return o.join(String.fromCharCode(10));"
            "}"
        )
        out = subprocess.check_output(
            ["osascript", "-l", "JavaScript", "-e", js, tmp_path],
            timeout=12,
            stderr=subprocess.DEVNULL,
        )
        return out.decode("utf-8", "replace")
    except Exception:
        return ""
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _clean_dish_name(raw: str) -> str:
    cleaned = re.sub(r"[.\-·•_]{2,}$", "", raw or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -–—:•·*")
    return cleaned[:120]


def _parse_price_num(raw_price: str) -> float | None:
    cleaned = re.sub(r"[€\s]", "", raw_price or "").replace(",", ".")
    val = safe_float(cleaned)
    if val is None or val < 1.5 or val > 180.0:
        return None
    return round(val, 2)


def _detect_section(line: str, current: str) -> str:
    low = strip_accents(line.lower()).strip(" :•-*")
    if not (3 <= len(low) <= 42) or re.search(r"\d", low):
        return current
    for kw in SECTION_KEYWORDS:
        if strip_accents(kw) in low:
            return smart_title(line.strip(" :•-*"))[:50]
    return current


def _is_valid_dish(name: str) -> bool:
    if not (4 <= len(name) <= 110):
        return False
    if NOISE_TEXT_RE.search(name):
        return False
    if not re.search(r"[a-zA-ZÀ-ÿ]{3,}", name):
        return False
    return True


def _extract_prices_from_text(
    text: str,
    source_url: str,
    default_category: str = "Carta",
    max_items: int = 35,
) -> list[tuple[str, float, str, str]]:
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in (text or "").splitlines() if ln.strip()]
    found: list[tuple[str, float, str, str]] = []
    seen_names: set[str] = set()
    section = default_category
    skip_wine = False

    for idx, line in enumerate(lines):
        if len(found) >= max_items:
            break

        # Detect menu section headers
        new_section = _detect_section(line, section)
        if new_section != section:
            section = new_section
            skip_wine = any(w in strip_accents(section.lower()) for w in ("vino", "bodega", "cava", "champagne"))
            continue

        if skip_wine:
            continue

        # 1) Single-line "Dish Name   14,50 €"
        m1 = SINGLE_LINE_PRICE_RE.match(line)
        if m1:
            dish = _clean_dish_name(m1.group("name"))
            price = _parse_price_num(m1.group("price"))
            if price is not None and _is_valid_dish(dish):
                key = normalize_key(dish)
                if key and key not in seen_names:
                    seen_names.add(key)
                    found.append((dish, price, section, source_url))
            continue

        # 2) Two-line DOM pattern: line[i-1] = "Dish Name", line[i] = "14,50€"
        m2 = STANDALONE_PRICE_RE.match(line)
        if m2 and idx > 0:
            price = _parse_price_num(m2.group("price"))
            prev = _clean_dish_name(lines[idx - 1])
            if re.match(r"^(precio|preu|pvp)\s*:?$", prev, re.I) and idx > 1:
                prev = _clean_dish_name(lines[idx - 2])
            if price is not None and _is_valid_dish(prev):
                key = normalize_key(prev)
                if key and key not in seen_names:
                    seen_names.add(key)
                    found.append((prev, price, section, source_url))

    return found


def _extract_json_ld_prices(raw_html: str, source_url: str) -> list[tuple[str, float, str, str]]:
    found: list[tuple[str, float, str, str]] = []
    for block in re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        raw_html,
        re.I | re.S,
    ):
        try:
            nodes = json.loads(html.unescape(block))
            nodes = nodes if isinstance(nodes, list) else [nodes]
        except Exception:
            continue
        stack = list(nodes)
        while stack:
            n = stack.pop()
            if isinstance(n, dict):
                node_type = n.get("@type")
                types = node_type if isinstance(node_type, list) else [node_type]
                if any(t in ("MenuItem", "Product") for t in types):
                    offer = n.get("offers", {})
                    if isinstance(offer, list) and offer:
                        offer = offer[0]
                    raw_p = None
                    if isinstance(offer, dict):
                        raw_p = offer.get("price") or offer.get("lowPrice")
                    price = _parse_price_num(str(raw_p)) if raw_p is not None else None
                    dish = _clean_dish_name(str(n.get("name") or ""))
                    if price is not None and _is_valid_dish(dish):
                        found.append((dish, price, str(n.get("menuSection") or "Carta"), source_url))
                for v in n.values():
                    if isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(n, list):
                stack.extend(n)
    return found


def _score_menu_link(href: str, text: str) -> int:
    low_href = href.lower()
    low_txt = strip_accents((text or "").lower())
    if any(b in low_href or b in low_txt for b in BAD_LINK_KEYWORDS):
        return -1
    score = 0
    if low_href.endswith(".pdf"):
        score += 6
    if any(k in low_href or k in low_txt for k in MENU_LINK_KEYWORDS):
        score += 5
    if any(k in low_href or k in low_txt for k in ("carta", "menu-dia", "menú", "cast", "esp", "cat")):
        score += 3
    if any(k in low_href for k in ("/en/", "_eng", "-eng", "english", "/fr/")):
        score -= 2
    return score


def _discover_menu_links(soup: BeautifulSoup, base_url: str) -> list[str]:
    candidates: list[tuple[int, str]] = []
    seen: set[str] = set()
    base_clean = base_url.split("#")[0].rstrip("/")
    for a in soup.find_all("a", href=True):
        raw_href = (a.get("href") or "").strip()
        if not raw_href or raw_href.startswith(("#", "javascript:", "tel:", "mailto:")):
            continue
        full = urllib.parse.urljoin(base_url, raw_href).split("#")[0]
        if full.rstrip("/") == base_clean or full in seen:
            continue
        score = _score_menu_link(full, a.get_text(" ", strip=True))
        if score > 0:
            seen.add(full)
            candidates.append((score, full))
    candidates.sort(key=lambda x: -x[0])
    return [u for _, u in candidates]


def _fetch_url_bytes(url: str, timeout: int = 9, max_bytes: int = 3_000_000) -> tuple[str, str, bytes]:
    req = urllib.request.Request(url, headers=DEFAULT_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as res:
        final_url = res.geturl()
        ctype = (res.headers.get("Content-Type") or "").lower()
        return final_url, ctype, res.read(max_bytes)


def collect_menu_prices(url: str, max_items: int = 30) -> list[tuple[str, float, str, str]]:
    """Extract menu & dish prices from JSON-LD, HTML menu pages, and PDF menus."""
    if not url or not url.startswith(("http://", "https://")):
        return []
    parts = urllib.parse.urlsplit(url)
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(f"{parts.scheme}://{parts.netloc}/robots.txt")
    try:
        with urllib.request.urlopen(
            urllib.request.Request(rp.url, headers=DEFAULT_HEADERS), timeout=4
        ) as r:
            rp.parse(r.read(64_000).decode("utf-8", "replace").splitlines())
    except Exception:
        pass
    if rp.default_entry and not rp.can_fetch("GastroIntelligenceBot", url):
        return []

    final_url, ctype, raw_bytes = _fetch_url_bytes(url, timeout=9)
    if "pdf" in ctype or final_url.lower().endswith(".pdf"):
        txt = _extract_pdf_text(raw_bytes)
        return _extract_prices_from_text(txt, final_url, "Carta PDF", max_items=max_items)
    if "html" not in ctype:
        return []

    raw_html = raw_bytes.decode("utf-8", "replace")
    results: list[tuple[str, float, str, str]] = []
    seen_names: set[str] = set()

    def add_items(items: list[tuple[str, float, str, str]]) -> None:
        for dish, price, cat, src in items:
            if len(results) >= max_items:
                break
            k = normalize_key(dish)
            if k and k not in seen_names:
                seen_names.add(k)
                results.append((dish, price, cat, src))

    add_items(_extract_json_ld_prices(raw_html, final_url))

    soup = BeautifulSoup(raw_html, "html.parser")
    menu_links = _discover_menu_links(soup, final_url)

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    add_items(_extract_prices_from_text(soup.get_text("\n"), final_url, "Carta", max_items=max_items))

    # Follow up to 4 candidate menu links (HTML subpages or PDFs)
    followed_pdfs = 0
    for link in menu_links[:4]:
        if len(results) >= max_items:
            break
        try:
            sub_url, sub_ctype, sub_bytes = _fetch_url_bytes(link, timeout=9)
            if "pdf" in sub_ctype or sub_url.lower().endswith(".pdf"):
                txt = _extract_pdf_text(sub_bytes)
                add_items(_extract_prices_from_text(txt, sub_url, "Carta PDF", max_items=max_items))
                followed_pdfs += 1
            elif "html" in sub_ctype:
                sub_html = sub_bytes.decode("utf-8", "replace")
                add_items(_extract_json_ld_prices(sub_html, sub_url))
                sub_soup = BeautifulSoup(sub_html, "html.parser")
                if followed_pdfs < 2:
                    for sub_link in _discover_menu_links(sub_soup, sub_url):
                        if sub_link.lower().endswith(".pdf") and followed_pdfs < 2:
                            try:
                                p_url, p_ct, p_bytes = _fetch_url_bytes(sub_link, timeout=9)
                                if "pdf" in p_ct or p_url.lower().endswith(".pdf"):
                                    add_items(
                                        _extract_prices_from_text(
                                            _extract_pdf_text(p_bytes),
                                            p_url,
                                            "Carta PDF",
                                            max_items=max_items,
                                        )
                                    )
                                    followed_pdfs += 1
                            except Exception:
                                pass
                for tag in sub_soup(["script", "style", "noscript", "nav", "footer"]):
                    tag.decompose()
                cat_hint = "Menú del día" if any(k in sub_url.lower() for k in ("menu-dia", "menudia", "migdia", "mediodia")) else "Carta"
                add_items(
                    _extract_prices_from_text(
                        sub_soup.get_text("\n"), sub_url, cat_hint, max_items=max_items
                    )
                )
        except Exception:
            continue

    return results[:max_items]
