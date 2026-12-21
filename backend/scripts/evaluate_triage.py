"""Compare the triage order with a simple baseline, and measure agreement between human raters.

Usage: python -m scripts.evaluate_triage [--ratings FILE.csv] [--export-template FILE.csv]

The baseline orders open incidents by severity, then age. A difference shows only that the two
orders differ; without human ratings neither can be called better. Ratings files need the columns
item, rater and band (low, medium, high or urgent). See data/triage_ratings_template.csv.
"""
import argparse
import csv
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from scipy.stats import kendalltau
from sklearn.metrics import cohen_kappa_score

from app.core.db import session_factory
from app.services.incidents import triage_queue

BANDS = ["low", "medium", "high", "urgent"]


def key(row: dict) -> str:
    return f"{row['kind']}-{row['id']}"


def compare_with_baseline(rows: list[dict], top: int = 10) -> dict:
    # The analyst override is a human decision, so the score alone is compared.
    scored = [key(r) for r in sorted(rows, key=lambda r: (-r["priority"]["score"], key(r)))]
    baseline = [key(r) for r in sorted(rows, key=lambda r: (-r["severity"], r["first_occurred_at"], key(r)))]
    position = {k: i for i, k in enumerate(baseline)}
    top = min(top, len(rows))
    return {"items": len(rows), "top": top, "top_overlap": len(set(scored[:top]) & set(baseline[:top])),
            "kendall_tau": float(kendalltau(range(len(rows)), [position[k] for k in scored]).statistic)}


def agreement(ratings: list[dict]) -> list[dict]:
    """Weighted Cohen's kappa for each pair of raters over the items both rated."""
    by_rater: dict[str, dict[str, str]] = defaultdict(dict)
    for r in ratings:
        if r["band"] not in BANDS:
            raise SystemExit(f"Unknown band {r['band']!r}; use {', '.join(BANDS)}")
        by_rater[r["rater"]][r["item"]] = r["band"]
    out = []
    for a, b in combinations(sorted(by_rater), 2):
        shared = sorted(by_rater[a].keys() & by_rater[b].keys())
        if len(shared) < 2:
            continue
        x, y = ([by_rater[r][i] for i in shared] for r in (a, b))
        out.append({"raters": (a, b), "items": len(shared),
                    "exact": sum(p == q for p, q in zip(x, y, strict=True)) / len(shared),
                    "kappa": float(cohen_kappa_score(x, y, labels=BANDS, weights="linear"))})
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ratings", type=Path)
    parser.add_argument("--export-template", type=Path,
                        help="write open incidents, without scores, for raters to fill in")
    args = parser.parse_args()
    with session_factory()() as db:
        queue = triage_queue(db, include_demo=True)
    if args.export_template:
        with args.export_template.open("x", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["item", "rater", "band", "title", "severity", "reports"])
            # Listed by id so raters are not anchored by the app's order.
            for r in sorted(queue, key=lambda r: (r["kind"], r["id"])):
                title = r["title"] if r["title"][:1] not in "=+-@" else "'" + r["title"]
                writer.writerow([key(r), "", "", title, r["severity"], r["report_count"]])
        print(f"Wrote {len(queue)} items to {args.export_template}")
    if len(queue) >= 2:
        result = compare_with_baseline(queue)
        print(f"Open incidents: {result['items']} ({sum(r['is_demo'] for r in queue)} DEMO)")
        print(f"Top {result['top']} shared with severity-then-age baseline: {result['top_overlap']}")
        print(f"Kendall tau with baseline (1 = same order): {result['kendall_tau']:.2f}")
    else:
        print("At least two open incidents are needed to compare orders.")
    if args.ratings:
        with args.ratings.open(encoding="utf-8-sig", newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["band"]]
        app = [{"item": key(r), "rater": "CivicLens", "band": r["priority"]["band"]} for r in queue]
        for r in agreement(rows + app):
            print(f"{' / '.join(r['raters'])}: {r['items']} items, {r['exact']:.0%} exact, "
                  f"weighted kappa {r['kappa']:.2f}")
    else:
        print("Operator agreement: not measured. It needs ratings from real people (--ratings).")
