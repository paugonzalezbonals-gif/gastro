#!/usr/bin/env python3
"""Export the current SQLite snapshot for the read-only GitHub Pages build."""
import json
from pathlib import Path
from server import connect, compute_stats, serialize_establishment

out = Path(__file__).parent / "data.json"
with connect() as db:
    establishments = [
        serialize_establishment(row)
        for row in db.execute("SELECT * FROM establishments ORDER BY name, id")
    ]
    products = [
        dict(row)
        for row in db.execute(
            "SELECT o.id,o.product,o.establishment_id,o.category,o.price,o.source,"
            "o.source_url,o.verified,o.observed_on AS date,e.name AS establishment,"
            "e.neighborhood,e.venue_type FROM observations o JOIN establishments e "
            "ON e.id=o.establishment_id ORDER BY o.verified DESC,o.observed_on DESC,o.id DESC"
        )
    ]
    payload = {
        "establishments": establishments,
        "products": products,
        "stats": compute_stats(db),
        "sample": False,
        "static": True,
    }
out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(f"Exported {len(establishments)} venues and {len(products)} price observations to {out.name}")
