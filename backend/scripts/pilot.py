"""Prepare real report pairs for people to label. See docs/pilot.md.

Usage: python -m scripts.pilot export OUT.csv [--max 300] [--demo]
       python -m scripts.pilot combine LABELLER_A.csv LABELLER_B.csv OUT.csv
"""
import argparse
import csv
import random
from itertools import combinations
from pathlib import Path

from sklearn.metrics import cohen_kappa_score
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import session_factory
from app.matching.scoring import is_candidate
from app.models import Report
from app.services.matching import to_item
from app.services.settings import load
from scripts.evaluate_matching import connected

LABEL = "is_duplicate"


def _side(r: Report, suffix: str) -> dict:
    # A leading quote stops a spreadsheet from running a description as a formula.
    text = "'" + r.description if r.description[:1] in tuple("=+-@\t\r") else r.description
    return {f"category{suffix}": r.category.slug, f"description{suffix}": text, f"area{suffix}": r.area or "",
            f"latitude{suffix}": "" if r.latitude is None else r.latitude,
            f"longitude{suffix}": "" if r.longitude is None else r.longitude,
            f"occurred_at{suffix}": r.occurred_at.isoformat()}


def export_pairs(db: Session, demo: bool = False, maximum: int = 300) -> list[dict]:
    """Pairs within twice the app's limits, so labels can also reveal matches the app misses.

    Scores are left out so that they cannot influence the people labelling.
    """
    cfg = load(db, "matching")
    wide = cfg.model_copy(update={"max_distance_m": cfg.max_distance_m * 2, "max_time_days": cfg.max_time_days * 2})
    reports = list(db.scalars(select(Report).where(Report.is_demo == demo).order_by(Report.id)))
    items = {r.id: to_item(r) for r in reports}
    pairs = [(a, b) for a, b in combinations(reports, 2) if is_candidate(items[a.id], items[b.id], wide)]
    if len(pairs) > maximum:
        pairs = random.Random(0).sample(pairs, maximum)
    # Pairs that share reports stay in one split, or the test result would be too optimistic.
    keys = sorted({str(r.id) for pair in pairs for r in pair}, key=int)
    group = connected(keys, [(str(a.id), str(b.id)) for a, b in pairs])
    sizes = {"dev": 0, "test": 0}
    split: dict[str, str] = {}
    members: dict[str, list] = {}
    for pair in pairs:
        members.setdefault(group[str(pair[0].id)], []).append(pair)
    for root, found in sorted(members.items(), key=lambda kv: (-len(kv[1]), int(kv[0]))):
        split[root] = min(sizes, key=lambda s: sizes[s])
        sizes[split[root]] += len(found)
    return [{"pair_id": f"{a.id}-{b.id}", "split": split[group[str(a.id)]], LABEL: "",
             **_side(a, "_a"), **_side(b, "_b")} for a, b in pairs]


def combine(first: list[dict], second: list[dict]) -> tuple[list[dict], dict]:
    """Keep agreed labels and blank the rest, so disagreements must be settled by discussion."""
    a, b = ({r["pair_id"]: r for r in rows} for rows in (first, second))
    if a.keys() != b.keys():
        raise SystemExit("The two files must contain the same pairs")
    bad = [k for k in a if a[k][LABEL] not in ("0", "1") or b[k][LABEL] not in ("0", "1")]
    if bad:
        raise SystemExit(f"{len(bad)} pairs need a label of 1 or 0 in both files, starting with {bad[0]}")
    x, y = [a[k][LABEL] for k in a], [b[k][LABEL] for k in a]
    agreed = sum(p == q for p, q in zip(x, y, strict=True))
    # Kappa is undefined when everyone gave every pair the same single label.
    kappa = float(cohen_kappa_score(x, y)) if len({*x, *y}) == 2 else None
    rows = [{**row, LABEL: row[LABEL] if b[k][LABEL] == row[LABEL] else ""} for k, row in a.items()]
    return rows, {"pairs": len(a), "agreed": agreed, "kappa": kappa}


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    except FileExistsError:
        raise SystemExit(f"{path} already exists; choose another name so no labels are lost") from None


def _read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("out", type=Path)
    export.add_argument("--max", type=int, default=300)
    export.add_argument("--demo", action="store_true", help="rehearse with DEMO reports instead of real ones")
    merge = commands.add_parser("combine")
    for name in ("first", "second", "out"):
        merge.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.command == "export":
        with session_factory()() as session:
            found = export_pairs(session, args.demo, args.max)
        if not found:
            raise SystemExit("No comparable pairs yet. More reports are needed; use --demo to rehearse")
        _write(args.out, found)
        print(f"Wrote {len(found)} pairs to {args.out}. Fill in {LABEL} with 1 or 0.")
    else:
        combined, summary = combine(_read(args.first), _read(args.second))
        _write(args.out, combined)
        kappa = "not defined (only one label was used)" if summary["kappa"] is None else f"{summary['kappa']:.2f}"
        print(f"Agreed on {summary['agreed']} of {summary['pairs']} pairs. Cohen's kappa: {kappa}")
        blank = summary["pairs"] - summary["agreed"]
        print(f"Discuss and fill in the {blank} blank labels in {args.out}, then evaluate.")
