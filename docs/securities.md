# The security register

One security can have many names. Your holdings file may use a ticker, a broker uses an ISIN and a name of its own, and the price source uses a third name. The register joins these into one record. It is in `data/private/securities.sqlite`, and it never changes a holding or a trade.

## Sources

| Source | What it gives | When it is read |
| --- | --- | --- |
| Holdings file | Name, ISIN, ticker, currency, type | When the page opens |
| Transactions | Ticker or ISIN, type | When the page opens |
| Watchlist | Ticker | When the page opens |
| Price source | Name and currency of a ticker, from the saved prices | When the page opens |
| Nordnet or OP export | The broker's name for an ISIN or a ticker | When you import a file |
| GLEIF | LEI of the issuer | When you run `securities lei` |
| OpenFIGI | FIGI of the share class | When you run `securities figi` |

## How records are joined

1. The same ISIN is the same security.
2. Your own decisions come next.
3. A ticker without an ISIN joins the one ISIN that uses that ticker. If two ISINs use it, nothing is joined and the page asks you.
4. A similar name never joins anything. The page asks you when the names score at least 80 of 100. Company forms such as Oyj and Inc are left out of the comparison. Another share class, another year in the name, or accumulating against distributing scores 0.
5. Two ISINs with the same name are also a question, because a split or a merger can change an ISIN.

An LEI joins nothing. It names the company, and one company can have many securities.

Every join by ticker and every decision can be undone. The groups are calculated again from the source records each time, so nothing of an undone decision stays in the values. If an answer would go against an earlier one, the page refuses it and says so.

## How a value is chosen

The first source on the list that has the value wins. Within one source, the newest record wins.

| Field | Order |
| --- | --- |
| Name, ISIN, ticker | Holdings file, Nordnet, OP, transactions, watchlist, price source, OpenFIGI |
| Currency | Price source, holdings file |
| Type | Holdings file, transactions |
| FIGI | OpenFIGI |
| LEI | GLEIF |

The page of a security shows the other values too. The day is the one when the register first saw the value in that source.

## Codes from outside

LEI codes come from [GLEIF's ISIN-to-LEI file](https://www.gleif.org/en/lei-data/lei-mapping/download-isin-to-lei-relationship-files) (CC0). Download it and give it to the command. It is read on your machine, so nobody learns what you own. The file does not have every ISIN.

```bash
uv run investment-signals securities lei ~/Downloads/isin-lei.zip
```

FIGI codes come from [OpenFIGI](https://www.openfigi.com/), which gives them to the public domain. This command sends your ISINs to the service, but no amounts or names. It asks first, and nothing runs it by itself.

```bash
uv run investment-signals securities figi
```

## How well it works

`evals/test_security_matching.py` runs the rules on 35 fictional records whose right answer is known. They have the usual traps: two share classes, two fund classes, funds that differ by a year, a ticker used by two companies, and an ISIN that changed.

| Measure | Result |
| --- | --- |
| Automatic joins that are right | 100% |
| Pairs of the same security joined automatically | 40% |
| Pairs of the same security joined or asked about | 96% |
| Questions where the answer is "same" | 75% |

The rules are strict on purpose, because a wrong join is harder to notice than a question. The missing 4% is a pair whose names have nothing in common. The limit of 80 was chosen with these same records, and the set is small, so the figures are not a promise for other data.
