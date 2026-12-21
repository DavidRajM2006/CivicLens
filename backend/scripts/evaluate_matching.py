"""Score duplicate suggestions against labelled data. Needs no database.

Usage: python -m scripts.evaluate_matching [--pairs FILE] [--clusters FILE] [--provider tfidf --provider fastembed]

Thresholds are chosen on rows marked split=dev and reported on split=test only.
The baseline, "rules", uses category, time and distance and ignores the text.
"""
import argparse
import csv
from collections import defaultdict
from datetime import datetime
from itertools import combinations
from pathlib import Path

from sklearn.metrics import adjusted_rand_score

from app.core.config import ROOT
from app.matching.embeddings import get_provider, similarities
from app.matching.scoring import Item, MatchingConfig, score_pair

# Mirrors the default categories migration.
GROUPS = {"pothole": "road-surface", "road-damage": "road-surface", "blocked-drain": "water-drainage",
          "waterlogging": "water-drainage", "water-leak": "water-drainage"}
CONFIG = MatchingConfig()
RULES = CONFIG.model_copy(update={"weight_text": 0.0})


def read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def item(row: dict, suffix: str = "") -> Item:
    slug, lat, lon = row["category" + suffix], row["latitude" + suffix], row["longitude" + suffix]
    return Item(slug, slug, GROUPS.get(slug), datetime.fromisoformat(row["occurred_at" + suffix]),
                float(lat) if lat else None, float(lon) if lon else None, row["area" + suffix] or None)


def pair_score(a: Item, b: Item, text_a: str, text_b: str, method: str, corpus: list[str]) -> float:
    """Score one pair the way the app does; pairs the rules exclude score 0."""
    if method == "rules":
        result = score_pair(a, b, 0.0, RULES)
    else:
        text = similarities(get_provider(method), text_a, [text_b], corpus)[0]
        result = score_pair(a, b, text, CONFIG)
    return result.score if result else 0.0


def prf(truth: list[bool], predicted: list[bool]) -> dict:
    tp = sum(t and p for t, p in zip(truth, predicted, strict=True))
    fp = sum(p and not t for t, p in zip(truth, predicted, strict=True))
    fn = sum(t and not p for t, p in zip(truth, predicted, strict=True))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "tp": tp, "fp": fp, "fn": fn}


def best_threshold(truth: list[bool], scores: list[float]) -> float:
    """Highest F1 on the given pairs; ties go to the stricter threshold."""
    candidates = [i / 100 for i in range(5, 100)]
    return max(candidates, key=lambda t: (prf(truth, [s >= t for s in scores])["f1"], t))


def connected(keys: list[str], edges: list[tuple[str, str]]) -> dict[str, str]:
    """Group items joined by predicted edges, as if every suggestion were accepted."""
    parent = {k: k for k in keys}

    def find(k):
        while parent[k] != k:
            k = parent[k]
        return k

    for a, b in edges:
        parent[find(a)] = find(b)
    return {k: find(k) for k in keys}


def cluster_scores(rows: list[dict], method: str, threshold: float) -> dict:
    items = {r["report_key"]: item(r) for r in rows}
    text = {r["report_key"]: r["description"] for r in rows}
    corpus = list(text.values())
    edges = [(a, b) for a, b in combinations(items, 2)
             if pair_score(items[a], items[b], text[a], text[b], method, corpus) >= threshold]
    predicted = connected(list(items), edges)
    truth = {r["report_key"]: r["incident_id"] for r in rows}
    pairs = list(combinations(items, 2))
    result = prf([truth[a] == truth[b] for a, b in pairs], [predicted[a] == predicted[b] for a, b in pairs])
    result["ari"] = adjusted_rand_score(list(truth.values()), list(predicted.values()))
    return result


def evaluate(pairs: list[dict], clusters: list[dict], methods: list[str]) -> list[dict]:
    if unlabelled := sum(r["is_duplicate"] not in ("0", "1") for r in pairs):
        raise SystemExit(f"{unlabelled} pairs have no label; is_duplicate must be 1 or 0")
    by_split: dict[str, list[dict]] = defaultdict(list)
    for row in pairs:
        by_split[row["split"]].append(row)
    if not by_split["dev"] or not by_split["test"]:
        raise SystemExit("The pairs file needs rows with split=dev and split=test")
    truth, scores = {}, {}
    for split in ("dev", "test"):
        rows = by_split[split]
        truth[split] = [r["is_duplicate"] == "1" for r in rows]
        corpus = sorted({r["description" + s] for r in rows for s in ("_a", "_b")})
        for method in methods:
            scores[method, split] = [
                pair_score(item(r, "_a"), item(r, "_b"), r["description_a"], r["description_b"], method, corpus)
                for r in rows]
    test_clusters = [r for r in clusters if r["split"] == "test"]
    results = []
    for method in methods:
        tuned = best_threshold(truth["dev"], scores[method, "dev"])
        settings = [("tuned on dev", tuned)]
        if method != "rules":
            settings += [("app: likely same", CONFIG.same_incident_threshold),
                         ("app: suggested", CONFIG.suggest_threshold)]
        for label, threshold in settings:
            results.append({
                "method": method, "setting": label, "threshold": threshold,
                **prf(truth["test"], [s >= threshold for s in scores[method, "test"]]),
                "cluster": cluster_scores(test_clusters, method, threshold) if test_clusters else None})
    return results


if __name__ == "__main__":
    data = ROOT / "data"
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pairs", type=Path, default=data / "labelled_pairs.csv")
    parser.add_argument("--clusters", type=Path, help="default: data/labelled_clusters.csv with the default pairs")
    parser.add_argument("--provider", action="append", choices=["tfidf", "fastembed"], help="repeatable")
    parser.add_argument("--rules-only", action="store_true", help="skip text methods, for data without descriptions")
    args = parser.parse_args()
    default_pairs = args.pairs == data / "labelled_pairs.csv"
    cluster_file = args.clusters or (data / "labelled_clusters.csv" if default_pairs else None)
    pair_rows = read(args.pairs)
    methods = ["rules"] if args.rules_only else ["rules", *(args.provider or ["tfidf"])]
    results = evaluate(pair_rows, read(cluster_file) if cluster_file else [], methods)

    test = [r for r in pair_rows if r["split"] == "test"]
    print(f"Test pairs: {len(test)}, of which duplicates: {sum(r['is_duplicate'] == '1' for r in test)}\n")
    header = f"{'method':<10}{'setting':<18}{'thresh':>7}{'prec':>7}{'recall':>8}{'F1':>7}{'FP':>5}{'FN':>5}"
    print(header + (f"{'clust F1':>10}{'ARI':>7}" if results[0]["cluster"] else ""))
    for r in results:
        line = (f"{r['method']:<10}{r['setting']:<18}{r['threshold']:>7.2f}{r['precision']:>7.2f}"
                f"{r['recall']:>8.2f}{r['f1']:>7.2f}{r['fp']:>5}{r['fn']:>5}")
        if r["cluster"]:
            line += f"{r['cluster']['f1']:>10.2f}{r['cluster']['ari']:>7.2f}"
        print(line)
    print("\nLimits: this is a small sample, and pairs that share a report are not independent.")
    if default_pairs:
        print("The shipped pairs are synthetic, written for this project, and chosen to include hard negatives.\n"
              "These figures do not predict accuracy on real complaints.")
    if cluster_file:
        print("Cluster scores assume every match at the threshold is accepted; in the app a person decides each one.")
