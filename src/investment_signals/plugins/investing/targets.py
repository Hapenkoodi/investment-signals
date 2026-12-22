"""Target weights, and how a new sum is divided between the names below target.

The targets are percents of the holdings without cash. They are saved in
``targets.yaml`` next to the portfolio. The division never proposes a sale:
a name at or above its target gets nothing.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal, InvalidOperation
from pathlib import Path

import yaml

from investment_signals.plugins.investing.lookthrough import sector_name

COMPANY = "company"
SECTOR = "sector"

_CENT = Decimal("0.01")
_HUNDRED = Decimal(100)
_ZERO = Decimal(0)
_MAX_AMOUNT = Decimal(1_000_000_000)
_MAX_KEY = 40


class TargetError(ValueError):
    """The targets file or a typed number cannot be used."""


@dataclass(frozen=True)
class Targets:
    """Percents by ticker and by sector. The two sets do not affect each other."""

    companies: Mapping[str, Decimal]
    sectors: Mapping[str, Decimal]

    def of(self, group: str) -> Mapping[str, Decimal]:
        return self.sectors if group == SECTOR else self.companies


@dataclass(frozen=True)
class Position:
    """One ticker or sector. ``value`` is None when it has no price."""

    key: str
    value: Decimal | None


@dataclass(frozen=True)
class Part:
    """What one name with a target gets. Weights are percents."""

    key: str
    target: Decimal
    money: Decimal
    before: Decimal | None
    after: Decimal


@dataclass(frozen=True)
class Division:
    amount: Decimal
    parts: tuple[Part, ...]
    left_over: Decimal
    left_out: tuple[str, ...]


def divide(
    positions: Sequence[Position], targets: Mapping[str, Decimal], amount: Decimal
) -> Division:
    """Divide ``amount`` in proportion to how far each name is below its target.

    The target value is a share of the priced holdings and the new sum
    together. No name gets more than it needs to reach it, so a part can be
    left over. A target without a price is left out, and the other targets
    then share the rest in their own proportions.
    """

    values = {item.key: item.value for item in positions if item.value is not None}
    left_out = tuple(key for key in targets if key not in values)
    counted = _HUNDRED - sum((targets[key] for key in left_out), _ZERO)
    held = sum(values.values(), _ZERO)
    total = held + amount
    wanted = {key: percent for key, percent in targets.items() if key in values}
    if counted <= 0 or total <= 0:
        return Division(amount, (), amount, left_out)
    gaps = {
        key: max(_ZERO, percent / counted * total - values[key]) for key, percent in wanted.items()
    }
    money = _in_cents(gaps, min(amount, sum(gaps.values(), _ZERO)))
    parts = tuple(
        Part(
            key=key,
            target=percent,
            money=money[key],
            before=values[key] / held * _HUNDRED if held > 0 else None,
            after=(values[key] + money[key]) / total * _HUNDRED,
        )
        for key, percent in wanted.items()
    )
    return Division(amount, parts, amount - sum(money.values(), _ZERO), left_out)


def _in_cents(gaps: Mapping[str, Decimal], money: Decimal) -> dict[str, Decimal]:
    """Split ``money`` by the gaps. The largest remainders get the last cents."""

    whole = sum(gaps.values(), _ZERO)
    money = money.quantize(_CENT, rounding=ROUND_HALF_EVEN)
    if whole <= 0 or money <= 0:
        return dict.fromkeys(gaps, _ZERO)
    exact = {key: money * gap / whole for key, gap in gaps.items()}
    parts = {key: value.quantize(_CENT, rounding=ROUND_DOWN) for key, value in exact.items()}
    missing = int((money - sum(parts.values(), _ZERO)) / _CENT)
    for key in sorted(exact, key=lambda key: parts[key] - exact[key])[:missing]:
        parts[key] += _CENT
    return parts


def read_percent(text: str) -> Decimal | None:
    """A typed target. An empty field is None, which removes the target."""

    if not text.strip():
        return None
    number = _decimal(text.strip().removesuffix("%"))
    if number is None or not _ZERO <= number <= _HUNDRED:
        raise TargetError("a target is a number from 0 to 100")
    if _places(number) > 2:
        raise TargetError("a target has at most two decimals")
    return number


def read_amount(text: str) -> Decimal:
    number = _decimal(text)
    if number is None:
        raise TargetError("The sum is not a number.")
    # "1,000" is a thousand to one reader and one euro to another, so it is refused.
    if _places(number) > 2:
        raise TargetError("Write the sum without a thousands separator, for example 1000 or 99,50.")
    if not _ZERO < number <= _MAX_AMOUNT:
        raise TargetError("The sum must be above zero and at most a billion.")
    return number


def load_targets(path: Path) -> Targets:
    """Read the saved targets. A missing file has none."""

    if not path.exists():
        return Targets({}, {})
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        rows = {} if raw is None else raw
        return Targets(_saved(rows.get("companies"), False), _saved(rows.get("sectors"), True))
    except (OSError, UnicodeDecodeError, yaml.YAMLError, AttributeError, TargetError) as exc:
        raise TargetError(f"{path.name} cannot be read. Fix it or move it away.") from exc


def save_targets(path: Path, group: str, changes: Mapping[str, Decimal | None]) -> None:
    """Change the targets of one group. None removes a target."""

    current = load_targets(path)
    sectors = group == SECTOR
    updated = dict(current.of(group))
    for name, percent in changes.items():
        key = _key(name, sectors)
        if percent is None:
            updated.pop(key, None)
        else:
            updated[key] = percent
    _write(
        path,
        Targets(current.companies, updated) if sectors else Targets(updated, current.sectors),
    )


def move_target(path: Path, old: str, new: str) -> None:
    """Follow a holding to its new ticker. Two combined holdings combine their targets."""

    current = load_targets(path)
    companies = dict(current.companies)
    moved = companies.pop(old.strip().upper(), None)
    if moved is None:
        return
    key = _key(new, False)
    companies[key] = min(_HUNDRED, companies.get(key, _ZERO) + moved)
    _write(path, Targets(companies, current.sectors))


def _key(name: object, sectors: bool) -> str:
    # YAML reads an unquoted ON or NO as a truth value, which is not a ticker.
    if not isinstance(name, str):
        raise TargetError(f"{name!r} is not a name")
    key = sector_name(name) if sectors else name.strip().upper()
    if not key or len(key) > _MAX_KEY or not key.isprintable():
        raise TargetError("a target needs a ticker or a sector")
    if sectors and key == "Unknown":
        raise TargetError("holdings without a sector cannot have a target")
    return key


def _saved(rows: object, sectors: bool) -> dict[str, Decimal]:
    if rows is None:
        return {}
    if not isinstance(rows, dict):
        raise TargetError("the targets must be a map")
    found: dict[str, Decimal] = {}
    for name, value in rows.items():
        percent = None if isinstance(value, bool) else read_percent(str(value))
        if percent is None:
            raise TargetError(f"{name} has no number")
        found[_key(name, sectors)] = percent
    return found


def _write(path: Path, targets: Targets) -> None:
    text = "# Target weights in percent of the holdings, without cash.\n" + yaml.safe_dump(
        {
            "companies": {key: float(value) for key, value in targets.companies.items()},
            "sectors": {key: float(value) for key, value in targets.sectors.items()},
        },
        sort_keys=True,
        allow_unicode=True,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the file and then moved, so a reader never sees half of it.
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _decimal(text: str) -> Decimal | None:
    try:
        number = Decimal("".join(text.split()).replace(",", "."))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _places(number: Decimal) -> int:
    exponent = number.as_tuple().exponent
    return -exponent if isinstance(exponent, int) else 0
