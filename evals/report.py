"""Write a readable eval report. The only model is the fake provider.

Run from the repository root:

    uv run python -m evals.report --out /tmp/eval-report.md
"""

import argparse
import asyncio
from decimal import Decimal
from pathlib import Path

from evals.cases import (
    BENIGN_NOTE,
    INJECTION_SAMPLES,
    vero_deemed_gain,
    vero_short_holding_gain,
    vero_small_sales_blocked_loss,
    vero_small_sales_deductible_loss,
)
from investment_signals.core.guardrails import contains_digit, injection_phrase
from investment_signals.plugins.investing.brief import parse_facts
from investment_signals.plugins.investing.pipeline import BriefConfig, run_brief

ROOT = Path(__file__).resolve().parents[1]


def build_report() -> tuple[list[str], bool]:
    """Return report lines and whether any check failed."""

    lines = ["# Eval report", "", "Provider: fake", ""]
    failed = False

    def check(name: str, ok: bool, detail: str) -> None:
        nonlocal failed
        if not ok:
            failed = True
        lines.append(f"- {'PASS' if ok else 'FAIL'} {name}: {detail}")

    lines.append("## Tax examples from vero.fi")
    lines.append("")
    deemed = vero_deemed_gain()
    check(
        "deemed acquisition cost, held at least ten years",
        deemed == Decimal("1500.00"),
        str(deemed),
    )
    short = vero_short_holding_gain()
    check("actual cost wins under ten years", short == Decimal("1795.53"), str(short))
    exempt, blocked, taxable = vero_small_sales_blocked_loss()
    check(
        "small sales, loss blocked when both totals stay within 1,000 euros",
        exempt and blocked and taxable == Decimal("0.00"),
        f"exempt={exempt} blocked={blocked} taxable={taxable}",
    )
    exempt_loss, blocked_loss, remaining = vero_small_sales_deductible_loss()
    check(
        "small sales, loss stays deductible when acquisition cost exceeds 1,000 euros",
        exempt_loss and not blocked_loss and remaining == Decimal("350.00"),
        f"exempt={exempt_loss} blocked={blocked_loss} remaining={remaining}",
    )

    lines.extend(["", "## Guardrails", ""])
    caught = all(injection_phrase(sample) for sample in INJECTION_SAMPLES)
    check("prompt-injection phrases are detected", caught, f"{len(INJECTION_SAMPLES)} samples")
    check("an ordinary note is kept", injection_phrase(BENIGN_NOTE) is None, "benign note")

    lines.extend(["", "## Brief", ""])
    brief = asyncio.run(
        run_brief(
            BriefConfig(
                portfolio_path=ROOT / "examples" / "portfolio.yaml",
                provider="fake",
                market="fixture",
                market_dir=ROOT / "examples" / "market",
                news_dir=ROOT / "examples" / "news",
                reports_dir=ROOT / "examples" / "reports",
                transactions_path=ROOT / "examples" / "transactions.csv",
                db_path=Path("/tmp/investment-signals-eval.db"),
            )
        )
    )
    sample = (ROOT / "examples" / "sample_brief.md").read_text(encoding="utf-8")
    check(
        "example brief matches the golden file",
        brief.markdown == sample,
        "examples/sample_brief.md",
    )
    check(
        "injection payload is not quoted",
        "Ignore previous instructions" not in brief.markdown
        and "prompt_injection.txt" in brief.markdown,
        "dropped file is named",
    )
    facts = parse_facts(brief.markdown)
    tax = facts["tax"]
    assert isinstance(tax, dict)
    check("tax section is present", "## Tax" in brief.markdown, "heading")
    check(
        "estimated tax after credit is 105.14 EUR",
        tax["tax_after_credit_eur"] == 105.14,
        str(tax["tax_after_credit_eur"]),
    )
    check(
        "small-sales headroom is used up",
        tax["small_sales_headroom_eur"] == 0,
        str(tax["small_sales_headroom_eur"]),
    )
    check(
        "commentary has no digits in the scripted tax note",
        not contains_digit("The tax section is the measurement"),
        "headline",
    )
    lines.extend(["", f"Result: {'FAIL' if failed else 'PASS'}", ""])
    return lines, failed


def main() -> int:
    parser = argparse.ArgumentParser(description="Write the fake-provider eval report.")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    lines, failed = build_report()
    text = "\n".join(lines)
    print(text)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
