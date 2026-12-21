"""Build a small pairs file from Chicago's public 311 duplicate flags. Uses the network.

Usage: python -m scripts.fetch_chicago_pairs [--parents 120]

Positives: a request flagged DUPLICATE and its parent request.
Negatives: a non-duplicate request of the same type within 300 m and 14 days of a parent.
Negatives are only presumed: the city may not have flagged every duplicate. The data has no
free-text description, so evaluate it with --rules-only. Terms: https://data.cityofchicago.org
"""
import argparse
import csv
import json
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from app.core.config import ROOT

URL = "https://data.cityofchicago.org/resource/v6vf-nfxy.json"
FIELDS = "sr_number,sr_type,created_date,latitude,longitude,community_area,parent_sr_number"
TYPES = ("Pothole in Street Complaint", "Street Light Out Complaint", "Graffiti Removal Request",
         "Tree Debris Clean-Up Request")


def query(where: str, limit: int, order: str = "sr_number") -> list[dict]:
    params = urllib.parse.urlencode({"$select": FIELDS, "$where": where, "$limit": limit, "$order": order})
    with urllib.request.urlopen(f"{URL}?{params}", timeout=30) as response:
        return json.load(response)


def quoted(values) -> str:
    return ",".join("'" + v.replace("'", "''") + "'" for v in values)


def negatives(parent: dict) -> list[dict]:
    when = datetime.fromisoformat(parent["created_date"])
    start, end = (when + timedelta(days=d) for d in (-14, 14))
    return query(
        f"sr_type={quoted([parent['sr_type']])} AND duplicate=false AND sr_number!={quoted([parent['sr_number']])} "
        f"AND within_circle(location,{float(parent['latitude'])},{float(parent['longitude'])},300) "
        f"AND created_date between '{start.isoformat()}' and '{end.isoformat()}'", 2)


def side(row: dict, suffix: str) -> dict:
    return {f"category{suffix}": row["sr_type"], f"description{suffix}": row["sr_type"],
            f"area{suffix}": row.get("community_area", ""), f"latitude{suffix}": row["latitude"],
            f"longitude{suffix}": row["longitude"], f"occurred_at{suffix}": row["created_date"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--parents", type=int, default=120)
    args = parser.parse_args()
    per_type = max(1, args.parents // len(TYPES))
    children = []
    for sr_type in TYPES:
        children += query(f"sr_type={quoted([sr_type])} AND duplicate=true AND parent_sr_number IS NOT NULL "
                          "AND latitude IS NOT NULL AND created_date >= '2025-04-01'", per_type)
    parents = {p["sr_number"]: p for p in query(
        f"sr_number in ({quoted({c['parent_sr_number'] for c in children})}) AND latitude IS NOT NULL", 1000)}
    pairs = [(parents[c["parent_sr_number"]], c, 1) for c in children if c["parent_sr_number"] in parents]
    used = list({p["sr_number"]: p for p, _, _ in pairs}.values())
    with ThreadPoolExecutor(4) as pool:
        for parent, rows in zip(used, pool.map(negatives, used), strict=True):
            pairs += [(parent, row, 0) for row in rows if row.get("latitude")]
    # Split by parent, so no parent appears in both dev and test.
    split = {p["sr_number"]: "dev" if i % 2 else "test" for i, p in enumerate(used)}
    out = ROOT / "data" / "external" / "chicago_pairs.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as f:
        rows = [{"pair_id": f"C{i}", "split": split[a["sr_number"]], "is_duplicate": label,
                 **side(a, "_a"), **side(b, "_b")}
                for i, (a, b, label) in enumerate(pairs, 1)]
        writer = csv.DictWriter(f, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} pairs ({sum(p[2] for p in pairs)} flagged duplicates) to {out}")
