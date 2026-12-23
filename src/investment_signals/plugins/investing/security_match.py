"""Decide which source records describe the same security. No file and no network.

Every record belongs to a node: its ISIN when it has one, otherwise its ticker.
Nodes are then joined in this order:

1. The owner's own decisions.
2. A ticker without an ISIN joins the one ISIN that uses that ticker. When two
   ISINs use it, nothing is joined and the owner is asked.

A similar name never joins anything. It only suggests a pair to look at. An LEI
is not used either: it names the issuer, and one issuer has many securities.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import combinations

from rapidfuzz import fuzz

SAME = "same"
DIFFERENT = "different"

# Chosen with the labelled examples in evals/securities.yaml.
NAME_SCORE = 80.0

_LEGAL = frozenset(
    [
        "ab",
        "abp",
        "ag",
        "as",
        "asa",
        "co",
        "company",
        "corp",
        "corporation",
        "inc",
        "incorporated",
        "limited",
        "ltd",
        "nv",
        "oy",
        "oyj",
        "plc",
        "publ",
        "sa",
        "se",
        "ser",
        "spa",
        "class",
        "series",
        "share",
        "shares",
    ]
)
_PAYOUT = {
    "acc": "acc",
    "accumulating": "acc",
    "dis": "dist",
    "dist": "dist",
    "distributing": "dist",
}


@dataclass(frozen=True)
class Record:
    """What one source says about one security. An empty text means it does not say."""

    id: int
    source: str
    key: str
    seen_on: date
    isin: str = ""
    ticker: str = ""
    name: str = ""
    currency: str = ""
    instrument: str = ""
    figi: str = ""
    lei: str = ""

    @property
    def node(self) -> str:
        return f"isin:{self.isin}" if self.isin else f"ticker:{self.ticker}"


@dataclass(frozen=True)
class Decision:
    """The owner's answer about two nodes. It outlives the records it was made from."""

    id: int
    verdict: str
    left: str
    right: str
    day: str = ""


@dataclass(frozen=True)
class Join:
    """Why two nodes are one security."""

    rule: str  # "ticker" or "owner"
    left: str
    right: str
    decision: int | None = None


@dataclass(frozen=True)
class Cluster:
    """The records of one security, and the joins that brought them together."""

    records: tuple[Record, ...]
    joins: tuple[Join, ...]

    @property
    def nodes(self) -> frozenset[str]:
        return frozenset(record.node for record in self.records)


@dataclass(frozen=True)
class Review:
    """Two securities that may be one. The owner decides."""

    left: str
    right: str
    reason: str  # "ticker", "name", or "other-isin"
    score: float


@dataclass(frozen=True)
class Matching:
    clusters: tuple[Cluster, ...]
    reviews: tuple[Review, ...]


@dataclass
class _Groups:
    """Nodes in groups, with the pairs the owner has kept apart."""

    group: dict[str, int]
    apart: list[tuple[str, str]]
    joins: list[Join] = field(default_factory=list)

    def members(self, node: str) -> list[str]:
        mine = self.group[node]
        return sorted(name for name, number in self.group.items() if number == mine)

    def together(self, left: str, right: str) -> bool:
        return self.group[left] == self.group[right]

    def blocked(self, left: str, right: str) -> bool:
        """True when the owner said that something in one group is not in the other."""

        one, two = self.group[left], self.group[right]
        return any(
            {self.group.get(a), self.group.get(b)} == {one, two} and one != two
            for a, b in self.apart
        )

    def join(self, link: Join) -> None:
        old, new = self.group[link.right], self.group[link.left]
        for name, number in self.group.items():
            if number == old:
                self.group[name] = new
        self.joins.append(link)


def match(records: Sequence[Record], decisions: Iterable[Decision] = ()) -> Matching:
    """Group the records. The same input always gives the same result."""

    ordered = sorted(records, key=lambda item: item.id)
    nodes = sorted({record.node for record in ordered})
    tickers: dict[str, set[str]] = {node: set() for node in nodes}
    for record in ordered:
        if record.ticker:
            tickers[record.node].add(record.ticker)
    made = sorted(decisions, key=lambda item: item.id)
    groups = _Groups(
        group={node: number for number, node in enumerate(nodes)},
        apart=[(item.left, item.right) for item in made if item.verdict == DIFFERENT],
    )
    _join_decided(groups, made)
    reviews = _join_tickers(groups, nodes, tickers)
    reviews += _similar_names(groups, nodes, ordered, reviews)

    clusters = []
    for number in sorted(set(groups.group.values())):
        clusters.append(
            Cluster(
                records=tuple(item for item in ordered if groups.group[item.node] == number),
                joins=tuple(link for link in groups.joins if groups.group[link.left] == number),
            )
        )
    clusters.sort(key=lambda item: item.records[0].id)
    return Matching(tuple(clusters), tuple(reviews))


def contradicts(records: Sequence[Record], decisions: Iterable[Decision], pair: Decision) -> bool:
    """True when joining ``pair`` would also join two nodes the owner has kept apart."""

    made = list(decisions)
    nodes = {record.node for record in records} | {pair.left, pair.right}
    groups = _Groups(
        group={node: number for number, node in enumerate(sorted(nodes))},
        apart=[(item.left, item.right) for item in made if item.verdict == DIFFERENT],
    )
    _join_decided(groups, made)
    return groups.blocked(pair.left, pair.right)


def _join_decided(groups: _Groups, decisions: Iterable[Decision]) -> None:
    for item in decisions:
        if item.verdict != SAME or not {item.left, item.right} <= groups.group.keys():
            continue
        if not groups.together(item.left, item.right) and not groups.blocked(item.left, item.right):
            groups.join(Join("owner", item.left, item.right, item.id))


def _join_tickers(
    groups: _Groups, nodes: Sequence[str], tickers: dict[str, set[str]]
) -> list[Review]:
    """Join a bare ticker to its only ISIN. Every other shared ticker is a question."""

    reviews: list[Review] = []
    for node in (item for item in nodes if not _has_isin(item)):
        mine = groups.members(node)
        if any(_has_isin(item) for item in mine):
            continue
        used = set().union(*(tickers[item] for item in mine))
        holders: dict[int, str] = {}
        for other in nodes:
            if _has_isin(other) and tickers[other] & used:
                holders.setdefault(groups.group[other], other)
        if len(holders) == 1:
            (holder,) = holders.values()
            if not groups.blocked(holder, node):
                groups.join(Join("ticker", holder, node))
            continue
        reviews += [
            Review(holder, node, "ticker", 100.0)
            for holder in holders.values()
            if not groups.blocked(holder, node)
        ]
    for left, right in combinations([item for item in nodes if _has_isin(item)], 2):
        if (
            tickers[left] & tickers[right]
            and not groups.together(left, right)
            and not groups.blocked(left, right)
        ):
            reviews.append(Review(left, right, "ticker", 100.0))
    return reviews


def _similar_names(
    groups: _Groups, nodes: Sequence[str], records: Sequence[Record], asked: Sequence[Review]
) -> list[Review]:
    names: dict[int, set[str]] = {}
    first: dict[int, str] = {}
    coded: set[int] = set()
    for node in nodes:
        number = groups.group[node]
        # The question is about the ISIN when the group has one.
        if number not in first or (_has_isin(node) and number not in coded):
            first[number] = node
        if _has_isin(node):
            coded.add(number)
    for record in records:
        if text := plain_name(record.name):
            names.setdefault(groups.group[record.node], set()).add(text)
    done = {frozenset((groups.group[item.left], groups.group[item.right])) for item in asked}
    found: list[Review] = []
    for one, two in combinations(sorted(names), 2):
        if frozenset((one, two)) in done or groups.blocked(first[one], first[two]):
            continue
        score = max(name_score(a, b) for a in names[one] for b in names[two])
        if one in coded and two in coded:
            # Two ISINs are two securities, unless a split or a merger changed the ISIN.
            if names[one] & names[two]:
                found.append(Review(first[one], first[two], "other-isin", 100.0))
        elif score >= NAME_SCORE:
            found.append(Review(first[one], first[two], "name", round(score, 1)))
    return sorted(found, key=lambda item: (-item.score, item.left, item.right))


def _has_isin(node: str) -> bool:
    return node.startswith("isin:")


def plain_name(name: str) -> str:
    """The name without case, accents, punctuation, and company forms such as Oyj."""

    text = unicodedata.normalize("NFKD", name)
    text = "".join(sign for sign in text if not unicodedata.combining(sign)).casefold()
    text = re.sub(r"\b(\w)&(\w)\b", r"\1\2", text).replace("&", " and ")
    text = re.sub(r"[./']", "", text)
    words = re.sub(r"[^\w]+", " ", text).split()
    words = [_PAYOUT.get(word, word) for word in words]
    return " ".join([word for word in words if word not in _LEGAL] or words)


def name_score(left: str, right: str) -> float:
    """How alike two plain names are, 0 to 100. Another share class or year scores 0."""

    one, two = left.split(), right.split()
    for kind in (_letters, _numbers, _payouts):
        mine, other = kind(one), kind(two)
        if mine and other and mine != other:
            return 0.0
    return float(fuzz.token_sort_ratio(left, right))


def _letters(words: Iterable[str]) -> set[str]:
    return {word for word in words if len(word) == 1 and word.isalpha()}


def _numbers(words: Iterable[str]) -> set[str]:
    return {word for word in words if any(sign.isdigit() for sign in word)}


def _payouts(words: Iterable[str]) -> set[str]:
    return set(words) & set(_PAYOUT.values())
