"""How well the security register joins fictional records with a known answer.

A wrong automatic join is worse than a question, so the target is that no join
is wrong. The questions are measured too: how many of the missed pairs are
asked, and how many of the questions were worth asking.
"""

from datetime import date
from itertools import combinations
from pathlib import Path

import yaml

from investment_signals.plugins.investing.security_match import Matching, Record, match

LABELLED = Path(__file__).with_name("securities.yaml")


def _load() -> tuple[list[Record], dict[int, str]]:
    rows = yaml.safe_load(LABELLED.read_text(encoding="utf-8"))["records"]
    records, truth = [], {}
    for number, row in enumerate(rows, start=1):
        truth[number] = row.pop("is")
        records.append(Record(id=number, key=str(number), seen_on=date(2026, 12, 1), **row))
    return records, truth


def measure(found: Matching, truth: dict[int, str]) -> dict[str, float]:
    """Pairs of records for the joins, and pairs of securities for the questions."""

    ids = sorted(truth)
    same = {pair for pair in combinations(ids, 2) if truth[pair[0]] == truth[pair[1]]}
    joined = {
        pair
        for cluster in found.clusters
        for pair in combinations(sorted(item.id for item in cluster.records), 2)
    }
    of_node = {node: cluster for cluster in found.clusters for node in cluster.nodes}
    asked, useful = set(), 0
    for item in found.reviews:
        pairs = {
            (min(a.id, b.id), max(a.id, b.id))
            for a in of_node[item.left].records
            for b in of_node[item.right].records
        }
        useful += bool(pairs & same)
        asked |= pairs
    return {
        "join precision": len(joined & same) / len(joined),
        "join recall": len(joined & same) / len(same),
        "recall with questions": len((joined | asked) & same) / len(same),
        "useful questions": useful / len(found.reviews),
    }


def test_no_join_is_wrong_and_most_of_the_rest_is_asked() -> None:
    records, truth = _load()
    figures = measure(match(records), truth)
    print({name: round(value, 3) for name, value in figures.items()})
    assert figures["join precision"] == 1.0
    assert figures["join recall"] >= 0.4
    assert figures["recall with questions"] >= 0.9
    assert figures["useful questions"] >= 0.7


def test_the_result_does_not_depend_on_the_order_of_the_records() -> None:
    records, _truth = _load()
    groups = {cluster.nodes for cluster in match(records).clusters}
    assert {cluster.nodes for cluster in match(records[::-1]).clusters} == groups
