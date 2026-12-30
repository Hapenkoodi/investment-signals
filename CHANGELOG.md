# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
There is no 0.5.0 release. The owner renamed the sequence, so 0.5 is never used as a release number. Scheduled weekly use, which had been sketched as 0.5, is 0.7.

From 1.1.0 on, GitHub Actions makes the tag and the release of each version from this file after a merge. The commit named under an older version is the commit that version includes through.

## [1.10.0] - 2026-12-29

### Added

- A dashboard that runs but no longer answers is restarted, when it is a systemd service with a watchdog ([docs/running.md](docs/running.md)). The dashboard makes a request to itself, and tells systemd only when it gets an answer.
- `investment-signals health` prints a message when the dashboard does not answer, a scheduled job has failed, or systemd had to restart something. Each trouble is told once, and once more when it is over. A scheduler sends it, as with the weekly message.
- A release on GitHub for each version, made by GitHub Actions from this file after a merge.

### Fixed

- The version badge in the README showed 0.6.12. It now follows the newest release.

## [1.9.0] - 2026-12-29

### Added

- An import API, so another system can send trades, dividends, and euro prices without a file ([docs/api.md](docs/api.md)). It is off until you make a key with `investment-signals api add`. Each system has a key of its own, which can be limited to trades or prices and removed.
- A trade is saved only once for each id of the sender, and the Transactions page shows which system sent it. If one row is wrong, nothing is saved, and the answer lists every wrong row. `dry_run=true` only checks.
- A page about the API, linked from Settings, with its fields, your keys, and what has arrived. The fields come from the code, and the same description is in OpenAPI format.
- An example program that sends a CSV file, in `examples/api/`.

## [1.8.1] - 2026-12-25

### Security

- Only the owner can open `data/private/` and the files in it. Before, the holdings, the transactions, the briefs, and the saved prices got the usual rights of new files, so another user of the same machine could read them when the folders above were open. Each command and the dashboard now correct the rights, also of old files, and tell when that does not work.

### Fixed

- The dashboard no longer stops answering with "Internal Server Error" after heavy use. Each read of the saved prices left a file open, and the price downloads left more, until the system allowed no new ones. The files are now closed at once, and those of a download when it ends.

## [1.8.0] - 2026-12-25

### Added

- A forest listing at Metsätilat.fi can be added from its link, on the Forest page or with `investment-signals forest link`. Code fills in the name, municipality, area, price, timber, and description. The seller's contact details are not saved.
- "Read the page again" brings a listing up to date and keeps the old price in the history.

### Changed

- One listing page is read when you ask for it. Before, nothing was fetched from a listing site ([ADR 0013](docs/adr/0013-one-listing-page-on-request.md)).

## [1.7.0] - 2026-12-24

### Added

- A Forest page for forest properties for sale ([docs/forest.md](docs/forest.md)). Code calculates the price per hectare and per cubic metre of timber, and compares it with past sales in the same area and size class.
- The prices of past sales come from the open statistics service of the National Land Survey of Finland. Nothing is fetched from a listing site.
- Numbers are read from a pasted listing. When the text has more than one candidate, the page asks.
- A note in which the model reads the texts and brochures and says what to ask from the seller. It sees no figures and gives none.
- Notices for a price at or below your limit, far below past sales, or lower than before. `investment-signals alerts` tells each one once, without figures.
- `investment-signals forest` with `list`, `add`, `statistics`, and `note`.

### Changed

- The forest plugin is ready. The core did not change for it.

## [1.6.1] - 2026-12-24

### Fixed

- The model is now told why small share sales have no deductible losses: the selling prices and the acquisition costs of the year are both small. Before, it was given only the name of the rule, and in the first live evaluation one model made up a wrong reason. The tax figures were not affected, because code computes them.
- The model is no longer told about blocked losses when the transaction file has no losses.

### Changed

- The evaluation marks a made-up reason for this rule as wrong. The task changed, so a new report is not comparable with the first one.

## [1.6.0] - 2026-12-24

### Added

- Each paragraph that the model writes in a brief has links to its sources: a section of the brief, a document, or a company release. Code gives the model a list of sources and checks the answer. A paragraph without a source from the list is asked again once and then removed.
- `investment-signals evaluate` gives 12 made-up tasks to several models, saves the answers, and writes a report with the quality, time, and price of each model and every failed task ([docs/evaluation.md](docs/evaluation.md)). A live run needs `--max-points` and stops there.
- The results of the first live run with three models, with every answer and the mistakes that the automatic marks missed ([report](docs/metrics/model-eval-2026-12-24.md)).

### Changed

- The Method section of a brief tells about every draft that was corrected, shortened, or replaced, and not only about the summary.

## [1.5.0] - 2026-12-24

### Added

- Gauges on the Portfolio page for the largest holding, country, and sector, beside limits that you set on the Alerts page. A gauge says when it is not certain, because a price or a country is missing. The phone message does not tell about these limits.
- On the Analysis page, the return of each month as a heat table, a world map of the country weights, and a heat table of how the 15 largest holdings move together. On a phone, lists replace the map and the second table.
- The map is drawn from outlines in the package (Natural Earth, public domain), so no map service sees your countries.

## [1.4.0] - 2026-12-24

### Added

- An Analysis page under Portfolio ([docs/portfolio-analytics.md](docs/portfolio-analytics.md)). It splits the total return into holdings, prices, currencies, and dividends, and the parts add up to the whole.
- The money-weighted return and the gain in euros next to the time-weighted return.
- Each holding's share of the risk next to its weight, and the pairs of holdings that move most and least alike, over 52 weeks.
- Six what-if scenarios for today's holdings, each with its assumption.

### Fixed

- **When Yahoo answered without a currency, the app saved US dollars.** The Data and Prices pages then said that a holding in euros or kronor had the wrong currency, although it was right. A missing currency is now left empty. The values of the portfolio were not affected, because they use the currency of the holding. If you changed the currency of a holding because of that message, change it back.

## [1.3.0] - 2026-12-23

### Added

- An analytics layer: dbt models that turn the holdings, transactions, dividends, and prices into a star schema in DuckDB. `investment-signals analytics --example` builds and tests it from the fictional data, and without `--example` from your own ([docs/analytics.md](docs/analytics.md)).
- A test that calculates the values and returns again in SQL and compares them with the app's figures. CI runs it.
- The documentation of the models, with a lineage graph, is published [next to the demo](https://hapenkoodi.github.io/investment-signals/data-model/).

dbt (Apache-2.0) and DuckDB (MIT) are in an environment of their own in `analytics/`. The packages of the app do not change.

## [1.2.0] - 2026-12-23

### Added

- A Data page under Portfolio. It checks the saved prices, euro rates, dividends, holdings, and trades with 22 rules, such as a missing day, an old price, an unusual change, a repeated row, and a wrong currency. It also shows where each set of data comes from and its newest day. The Portfolio page says when there is something to look at.
- A warning that is right can be marked as correct, and the mark can be undone. If the value changes, the warning comes back. An error cannot be marked.
- Total value, Change, Unrealised gain, and Tax estimate on the Portfolio page link to a page with their rule, their inputs, and the source and day of each input. The inputs are added up again there and compared with the figure.
- `investment-signals check-data` runs the same checks. Its exit code is 1 when there is an error ([docs/data-quality.md](docs/data-quality.md)).

### Changed

- Pandera (MIT) is a new dependency, with pandas (BSD). It runs the rules.

## [1.1.0] - 2026-12-23

### Added

- A Securities page under Portfolio. It keeps one record for each security, put together from the holdings file, the transactions, the watchlist, broker exports, and the price source. Each value shows its source, the day it was first seen, and why it was chosen.
- Records join by ISIN, and by ticker when only one ISIN uses that ticker. A similar name never joins anything: the page asks, and the answer can be undone. The history of each security is kept.
- `investment-signals securities lei FILE` adds the LEI of each issuer from GLEIF's file, which you download yourself. `investment-signals securities figi` adds FIGI codes from OpenFIGI. It asks before it sends your ISINs, and neither runs by itself.
- An evaluation with fictional, labelled records measures how often a join is right ([docs/securities.md](docs/securities.md)).

### Changed

- An import from Nordnet or OP also saves the names the broker uses, in `data/private/securities.sqlite`. Holdings and trades are written as before.
- RapidFuzz (MIT) is a new dependency. It compares the names.

## [1.0.0] - 2026-12-23

The first complete version. The dashboard can be used from other devices in a home network, behind a password.

### Added

- A login. `investment-signals password` sets the password, changes it, and removes it with `--remove`. When a password is set, every page asks for it, on this machine too. Settings shows whether it is on and has a button to log out.
- README sections on using the dashboard from another device, and on backing up and restoring your own files.

### Changed

- **`--host` with any address other than this machine's own needs a password.** Without one the dashboard does not start, and it says which command to run. Before this version it printed a warning and started.

### Fixed

- On Settings, the field for the address of the dashboard was stretched as tall as the text next to it.

### Security

- Only a salted scrypt hash of the password is saved. Sessions end after 12 hours without use, after 7 days at most, on logging out, and on a restart. Five wrong passwords from one address stop the tries from there for up to 15 minutes.
- Without a password the dashboard answers only to `127.0.0.1`, `localhost`, and `::1`, so a web site cannot reach it under a name of its own.
- The list of the dashboard's addresses at `/openapi.json` is off.

## [0.7.14] - 2026-12-23

### Added

- Currency risk. Under Allocation, the portfolio page shows the share of the portfolio in each currency other than the euro, how its rate has moved in twelve months, and what a fall of 10% against the euro would do to the value. The review file has the same table, without amounts unless they are asked for.
- The page tells how much of the portfolio is in funds priced in euros, because they can own companies in other currencies. Those currencies are not estimated.

## [0.7.13] - 2026-12-23

### Added

- Price trends. The portfolio page tells which holdings are rising, falling, or mixed against their 50-day and 200-day averages, and what is new in the last five sessions: a crossed average, or a new 52-week high or low. The table of every holding is folded.
- The page of a security has the same figures, the watchlist has the trend under the period change, and the review file has a table of them.

A figure stays blank when the price history is too short. A trend describes the past. It is not a forecast or investment advice. The figures are not given to the model that writes the brief.

## [0.7.12] - 2026-12-23

### Added

- Price and risk alerts. The new Alerts page under Portfolio has a limit for the weight of a holding, a limit for its fall from the highest close of the last twelve months, and the target prices of the watchlist. It shows what is crossed now and what cannot be checked.
- `investment-signals alerts` fetches the prices, checks the limits, and prints a short message only when something is new. A scheduler you already have sends it. [docs/alerts.md](docs/alerts.md) shows how to get it to Telegram with OpenClaw.
- A line on the portfolio page when a limit is crossed.
- The target price of a watchlist name can be changed without removing the name.

### Security

- The message has the name of the security and the market price or fall. It has no limit, target price, weight, or amount. The limits are saved in `data/private/alerts.yaml` and are not given to the model.

## [0.7.11] - 2026-12-23

### Changed

- The portfolio page has a new order: the key figures, the AI summary, performance, holdings, allocation, then tax, dividends, and costs together, and market sentiment last. The components of the sentiment score are folded.
- The Nordnet import is on the Transactions page, next to the form for one transaction. The newest transactions come first, and only the latest 25 are open.
- In a new brief the alerts come right after the summary. The page of a brief starts with links to its sections.
- The menu under Portfolio is Overview, Holdings, Transactions, Prices, Targets, Calendar, and Tax.
- On a phone, buttons and checkboxes are easier to hit, short tables stay tables, and empty cells of a brief are hidden. On a tablet the watchlist fits the screen.

### Fixed

- A mistake in one field of the holding or transaction form no longer empties the other fields.
- An address that does not exist shows a page with a way back.
- The watchlist no longer widens the page on a tablet, and the calendar no longer scrolls sideways on a phone.

## [0.7.10] - 2026-12-23

### Added

- A weekly message for a phone. `investment-signals weekly` writes a brief with your saved settings and prints a short message: the summary, the number of alerts, the company dates of the next seven days, and a link to the brief. A scheduler you already have sends it. [docs/weekly.md](docs/weekly.md) shows how to get it to Telegram with OpenClaw.
- A setting, and `INVESTMENT_DASHBOARD_URL`, for the address the link in the message starts with. Without it the message has no link.

### Security

- The message has no amounts, weights, or returns. A sentence with a link, a file reference, or an instruction to an AI model is left out of it. The app sends nothing itself and does not handle a bot token.

## [0.7.9] - 2026-12-22

### Added

- The Calendar page under Portfolio. It lists the coming earnings reports, ex-dividend dates, and dividend payments of your companies and watchlist names, with the source and its date. An estimate of the source is marked, and a missing date is left out and not guessed.
- Company releases. Save the address of a company's RSS or Atom feed on the Calendar page, and its latest releases are read in the background. The addresses are saved in `data/private/feeds.yaml`.
- A brief has a section for the dates of the next 90 days and the releases of the last 14 days. Code writes the dates, titles, and sources. Your own news and report files are used as before.
- The Indicators page and the review file for another AI have the same dates and releases.
- A setting, and `INVESTMENT_COMPANY_FEED`, to turn the section and the reading of feeds off.

### Changed

- The public demo shows a new recorded brief of the fictional portfolio, written by Claude-Haiku-5.5, with the calendar and the releases.
- In the tables of a brief, text columns are aligned left and only the figures right.

### Security

- A feed address must lead to a public web site over `https`. The host and every redirect are checked before connecting, so a feed cannot reach this machine or the home network. A release that tries to instruct an AI model is dropped and named.

## [0.7.8] - 2026-12-22

### Added

- A review file for another AI. The Targets page has a button that downloads one Markdown file with the weights and targets, the division of a new sum, sectors and countries, the financial and risk figures and descriptions of the companies, the watchlist, the latest suggestions, the gaps in the data, and a ready task for the AI. Euro amounts and unit counts are left out unless you tick a box. ISINs, accounts, trades, taxes, and your own notes are never in it. The app does not send the file anywhere.
- The ticker and the name of a security are links to its Indicators page wherever they appear: on the portfolio pages, on the watchlist, in the weights chart, and in the tables of a brief.
- A security that is only in your trades, such as one you have sold, has an Indicators page too.

### Changed

- On the page of sale suggestions the name opens the Indicators page, and a separate link opens the simulator.

### Fixed

- The Transactions page opens also when there is no portfolio file yet.

## [0.7.7] - 2026-12-22

### Added

- The Targets page under Portfolio. Save a target weight for each company or sector, and enter a new sum to see how it would be divided between the ones below target, in euros and approximate units. It never suggests a sale. The page shows the price source and date, how far the targets are from 100 percent, and which names were left out because they have no price. Watchlist names can have a target too. The targets are saved in `data/private/targets.yaml`. The calculation is not investment advice.
- The page behind the Indicators button also tells about the company: the description, industry, country, employees, market value, and links to its website and Yahoo Finance. They are the same facts as on the card of a watchlist suggestion. With live prices they appear after the next background refresh.

### Changed

- Linking a holding to a ticker on the Prices page also moves its target weight.
- The background refresh also fetches the euro rates for the currencies of watchlist names.

## [0.7.6] - 2026-12-22

### Added

- Each watchlist suggestion says in the list what the company does: its industry and the first sentence of the description. Before, the list showed only a sector such as "Technology".

### Changed

- The company card starts with the description, which can now be about twice as long. When the price source has no description, the card says so.

### Fixed

- When Yahoo Finance answered with only a part of the company facts, the card stayed nearly empty for good. Such a name is now read again in the background, a moment later and then at most once an hour, and the facts already saved are kept. Lists saved by 0.7.5 get the longer description the same way.

## [0.7.5] - 2026-12-22

### Added

- The dashboard writes a brief with Poe when it starts, at most once a day. It needs `POE_API_KEY` and a monthly point cap. The portfolio page shows that the brief is being written, or why it failed. "Write a brief when the dashboard starts" in Settings (`INVESTMENT_BRIEF_ON_START`) turns it off.
- The name of a watchlist suggestion opens a card with the sector, industry, country, employees, market value, dividend yield, and a short description, and links to the company's website and Yahoo Finance. It opens by pointing, by a tap, and from the keyboard. Earlier lists get the facts in the background.

### Changed

- The default provider is now "Automatic": Poe when its key is set, and Fake otherwise. Earlier versions wrote `provider: fake` to `settings.yaml` at every save, so a saved Fake is read as Automatic. Choose Fake again in Settings to keep it.

### Fixed

- A dividend yield of one percent or less from Yahoo Finance was shown a hundred times too large, for example 40% instead of 0.4%. Saved values are corrected at the next price refresh.

## [0.7.4] - 2026-12-22

### Fixed

- With `--host` and a home network address, the dashboard answered only at that address, and `http://127.0.0.1:8000` did not open on the machine that runs it. It now listens on `127.0.0.1` as well.
- The architecture diagram in the README did not render on GitHub.

## [0.7.3] - 2026-12-22

### Added

- A Prices page under Portfolio shows where the price of each holding comes from. It lists first what still needs one: a holding known only by ISIN, an ISIN that is only in the trades, a ticker with no saved price, and a manual price more than 31 days old.
- A security can be linked to its Yahoo Finance ticker on that page. The holding and its trades move to the ticker in the same step, and the ISIN is kept, so the next Nordnet import finds it. An ISIN that is only in the trades becomes a holding with the units and cost of its open lots. Combining two positions is asked first.
- Manual euro prices of several funds can be updated and saved together. If one row has a mistake, nothing is saved.
- The page points out a holding whose currency is not the one the price source quotes.

### Changed

- The missing-price note on the portfolio page and the Nordnet import preview link to the Prices page.
- The roadmap in the README: 1.0 is the version with a login, and the forest plugin comes after it.

## [0.7.2] - 2026-12-22

### Added

- "Total return" on the portfolio page shows the time-weighted return of the holdings with dividends, next to an index over the same period and from the same start. It also shows how much came from dividends and the difference to the index. Money added or taken out does not count as a return. Trading fees, taxes, and cash are not included, and the formula and the dates are on the page.
- "Comparison index" in Settings (`INVESTMENT_BENCHMARK`): MSCI World, S&P 500, OMX Helsinki, OMX Helsinki 25, or none. MSCI World is the default. OMX Helsinki 25 is available only without dividends, and the page says so.
- The panel is marked Incomplete and names the holding when prices or a received dividend are missing. Nothing is filled in by guessing.

### Changed

- The background price refresh also saves the closing price without dividend adjustment, the dividends, and the splits. It fetches the chosen index and the names sold lately too. An existing `prices.sqlite` is extended in place, and the panel fills in after the first refresh. The other figures are calculated as before.

### Fixed

- Pointing at the value chart showed the value of the wrong day.
- The line of the value chart did not reach the edges of its box on wide and narrow screens, so it did not line up with the amounts and the dates beside it.

## [0.7.1] - 2026-12-22

### Added

- "Sale suggestions" on the Tax page looks for sales that would lower the tax. It covers this year, or the first weekday after New Year with a fresh 1,000 euro limit, and takes the fee of a trade into account.
  - Tax-free sale: the best one or two sales that fit under the 1,000 euro limit, and what they save after the fees of selling and buying back.
  - Use a loss: for each holding with a loss, how many units would lower this year's tax and by how much. The page warns that a loss is not deductible when the same shares are bought back at once without another real reason.
  - Worth waiting for: lots that reach ten years within a year, and what the 40 percent deemed cost would save.
- Each suggestion opens in the sale simulator. The figures are calculated in code, no model is called, and nothing is saved. Only tax is considered, so a suggestion is not investment advice.

## [0.7.0] - 2026-12-22

The first release of the planned version 0.7. Its other features follow as 0.7.1, 0.7.2, and so on.

### Added

- "Simulate a sale" on the Tax page shows what a sale would do to the year's tax before it is made. Pick a holding and a quantity, and optionally a date, a price, and a fee. Each lot is shown oldest first with the actual cost, the deemed cost (20 percent, or 40 percent after ten years), and the one that gives the smaller gain. The year is shown with and without the sale: the 1,000 euro limit, losses used against capital gains and then against other capital income, losses left for later years, and the tax at 30 and 34 percent. When a sale crosses the 1,000 euro limit, the tax on the year's earlier gains is included. The figures are calculated in code, nothing is saved, and it is not a tax return.

### Changed

- The MCP tool `sale_preview` uses the same calculation as the page. It also returns the actual and deemed cost of each lot, the gain, and how losses are used, and it accepts a fee and an account.

### Fixed

- The Tax page dropped the last zeros of a whole quantity, so 100 units was shown as 1 and 50 as 5. The amounts in euros were right.
- `sale_preview` gave no tax change when the year had no earlier sales or dividends, and it looked for the purchases only in the account named in the portfolio file.

## [0.6.19] - 2026-12-22

### Added

- The watchlist page suggests up to four new names a day. Rules in code pick them: the price is above its 50-day average, that is above the 200-day average, and the three-month return is positive. Each suggestion shows why it is there, its financial ratios, and its risk figures. Tick several and add them with one button, or add one at a time. Names you hold or watch are not offered as new, and adding never makes a duplicate. Each day's list is saved in `data/private/suggestions.json` and does not change during the day. Earlier days can be opened on the same page. A suggestion is not investment advice.
- With live prices the candidates come from Yahoo's stock screener for Finland, Sweden, and the United States, in the background on the first visit of the day. If it does not answer, the page says so and tries again later. With mention trends turned on, a suggested name whose news mentions are up is listed first. The demo uses made-up companies.

### Fixed

- The line under the button column in the holdings and watchlist tables sits at the bottom of the row again, and the Remove button on the holdings page is no longer cut off on a wide screen.

## [0.6.18] - 2026-12-21

### Added

- `investment-signals --host` and `investment-signals web --host` choose the address the dashboard listens on, so it can be tried from another computer on a home network. The default stays `127.0.0.1`. Any other address prints a warning that the dashboard has no login, and that only your own machines should be allowed in the firewall.

## [0.6.17] - 2026-12-20

### Added

- Settings can turn on mention trends from GDELT. The default is off. Each name is compared with its own usual daily mention count. A marker appears when the latest day is clearly higher. The stock page shows the daily counts, the sources, and a short summary. A title that tries to override instructions is dropped. The trend is not a buy or sell signal. If GDELT does not answer, the page shows a notice. The demo uses made-up mention counts. GDELT asks for no key and asks callers to leave five seconds between requests.

## [0.6.16] - 2026-12-20

### Added

- The portfolio page shows a market-sentiment gauge from 0 to 100, with the components that went into it: volatility, momentum against the 125-session average, and a breadth proxy. The score is our own calculation, not CNN's Fear & Greed Index. It describes recent conditions and does not predict. Put/call and the high-yield bond spread are left out, because the price source does not publish a reliable series for them. The demo uses made-up series.

## [0.6.15] - 2026-12-20

### Changed

- The example portfolio, watchlist, news, and imports use fictional companies with `.EX` tickers (Pohjola Telecom, Aurora Energia, Kvarken Bank, Fjord Trucks, Atlas Devices, Northwind Bio, Saga Retail, Lumi Energy) instead of real listings with made-up prices. Shares, costs, and last closes are unchanged, so the tax and weight examples are the same.
- Example prices cover two years from a seeded random walk with a shared market factor, a sell-off in March and April 2026, and each name's own story: a winner, a loser, and a biotech that swings. The example brief now raises drawdown, position, sector, loss, and volatility alerts.
- The static demo has a page per period, so the period chips work without a server.
- New `scripts/capture_screenshots.py` retakes the README screenshots and `demo.gif` from the example. Screenshots that the README no longer used were removed.

## [0.6.14] - 2026-12-20

### Changed

- Examples in code comments, tests, the changelog, and the MCP notes no longer use values, fund codes, or ISINs from the owner's own portfolio, or name the owner's chat app. They use made-up values such as `IE0000000001` and `0P0000ABCD.F`.
- `AGENTS.md`: nothing from the owner's own setup goes into the public repository, including commit messages and pull request text.

## [0.6.13] - 2026-12-20

### Added

- A Nordnet export can be dropped on the portfolio page. The next page lists new, changed, and removed rows. Nothing is written until the import is confirmed. The parser is the same one the command line uses. An optional monthly reminder on Settings is shown on the portfolio page until an import is saved that month. A phone message is not sent.

## [0.6.12] - 2026-12-19

### Added

- The portfolio page estimates dividends for the next 12 months, holding by holding, before and after tax. A listed share is 85 percent taxable. An ETF distribution and a fund profit share are 100 percent taxable. The annual amount comes from the price source when that source has one, and otherwise from an amount entered on the holding. Each row shows the source and the date. The total is marked as an estimate. A missing amount is left blank and is left out of the total.

## [0.6.11] - 2026-12-19

### Changed

- Public documentation no longer names a personal OpenClaw assistant. The MCP notes describe an OpenClaw assistant or another MCP client. When that client uses Poe or another external model, the tool figures are in the prompt that model sees.

## [0.6.10] - 2026-12-19

### Added

- A local read-only MCP server, `investment-signals mcp`, returns portfolio figures, a holding's return, the tax year, a sale preview that is not recorded, and a search of the local documents. There is no trading tool. An OpenClaw assistant can call it. The tool figures are in the prompt that assistant's model sees.

## [0.6.9] - 2026-12-19

### Added

- Each fund and ETF can carry a country split and a sector split, from the price source or entered on the holding. The dashboard shows portfolio exposure by country and by sector with those funds opened up. The sector alert uses that opened split when it is known, and does not treat every ETF as one sector.

## [0.6.8] - 2026-12-19

### Added

- Each fund and ETF shows its ongoing charge, the source, and the date. The charge comes from the price source when that source has one, and otherwise from a percent entered on the holding. The dashboard adds those charges into a yearly euro cost at the current value. A missing charge is left blank and is left out of the total.

## [0.6.7] - 2026-12-18

### Added

- A year-end tax page lists the year's disposals lot by lot, the 1,000 euro rule, and losses still available to carry forward. A CSV download uses the field names from the Tax Administration's 2026 form 9A record description. It is a comparison sheet, not a file for MyTax. The same year-end figures are what a later sale simulator would reuse.

## [0.6.6] - 2026-12-18

### Added

- A period picker on the dashboard: 1M, 3M, 6M, YTD, 1Y, and 2Y, with 6M by default. The return card and the value chart cover the chosen period. The card says "Change, 6 months" and, below, the start date, or that the saved history begins later than the period.
- Saved dashboard prices go back about two years instead of 200 days, so every period has data after the next background refresh. Briefs keep their own window.

## [0.6.5] - 2026-12-18

### Fixed

- News excerpts in a brief rendered as page-size headings, because an excerpt kept the source's `# Title` inside a blockquote. Excerpts drop Markdown heading and emphasis marks, and headings inside a blockquote use the body size.
- The portfolio value chart started its axis at zero, so a 25 percent fall looked like a level line. The axis now spans a rounded range around the values and its labels say where it starts.
- The dashboard's AI summary showed the latest brief even when it was about another portfolio, such as the fictional example. It shows only a brief about the current portfolio.
- Weight labels stay on one line, shortened with an ellipsis, instead of wrapping to two or three lines.
- At 390 px with a wider font, the dashboard's Holdings and Tax panels and the Settings form were 3 to 9 px wider than the screen. Grid panels and form fields may now shrink, and wide tables scroll inside their own box. CI reports failing tests as annotations on the checks page.
- The note for holdings without a price no longer speaks of "the example series" when prices come from Yahoo.
- A brief's header repeated the provider when the model had the same name ("fake · fake").
- Briefs of a private portfolio used the fictional example notes about Apple, Fortum, Nokia, and Volvo. Briefs started from the dashboard now read `data/private/news/` and `data/private/reports/` when they exist, use the example notes only for the example portfolio, and otherwise run without documents.
- Loss-harvest hints repeated the same two sentences for every holding. They are a table of ticker, amount versus cost, and whether a sale would be deductible, with one shared note.

## [0.6.4] - 2026-12-18

### Added

- Live closes and fundamentals are saved in `data/private/prices.sqlite`. The dashboard opens from that file, shows the date of the prices, and refreshes them in parallel in the background. The saved prices are used when the network is down. An ISIN is still not sent to the price source.

## [0.6.3] - 2026-12-17

### Fixed

- The dashboard's return card said "Period change" without the period. It now names the start of the price window, for example "Change since 1 Jun 2026".
- The weights chart labelled bars by ticker, which says nothing for a fund such as `0P0000ABCD.F`. Bars now show the holding's name, shortened when long, and the full name with the ticker on hover.
- After a fund conversion, the Nordnet import named the holding after the old fund. It now uses the new fund's name.

## [0.6.2] - 2026-12-17

### Added

- Holdings from transactions. With the setting on (Settings, or `INVESTMENT_HOLDINGS_FROM_TRANSACTIONS`), the dashboard, the charts, the stock page, and briefs take units and euro cost from the open FIFO lots in the transactions file. The portfolio file still names each holding and how to price it. A holding with no trades keeps its own numbers. Off by default.
- The Holdings page lists where the trades and the portfolio file disagree, and `investment-signals reconcile` prints the same list (exit code 2 when there is a difference). Costs within one euro count as equal.
- `fi_tax` reports the lots still open after the last row (`TaxReport.open_lots`).

### Fixed

- The Nordnet import closes a reinvestment rounding remainder with the sale that brings Nordnet's balance to zero, so no fraction of a unit outlives the position.

## [0.6.1] - 2026-12-17

### Fixed

- An ISIN is never sent to yfinance as a ticker. yfinance treats it as a search, which priced one fund as another security and failed the brief, and printed `Empty ticker name` for another. Such a holding is left out with a `missing_data` warning.
- The dashboard shares one yfinance adapter for 15 minutes instead of building one per panel per request, and a ticker Yahoo cannot price is asked once. On a real portfolio of a few dozen holdings the first page load went from 101 s to 60 s and the next from 91 s to under a second, and Yahoo stopped answering `401 Invalid Crumb`.
- yfinance's own error lines are no longer printed. A missing price still shows as a `missing_data` warning.

### Changed

- Every pull request that changes behavior raises the version and adds a changelog entry, and a test checks that `pyproject.toml`, `investment_signals.__version__`, `uv.lock`, and this file agree. See `AGENTS.md`.

## [0.6.0] - 2026-12-16

Through [4632542](https://github.com/Hapenkoodi/investment-signals/commit/46325427dffe49d354e1d99730e9ab3c44d2fa40).

### Added

- Dashboard redesign: dark theme by default, a light toggle, KPI cards, and the design notes in `docs/design.md`. The dashboard, the brief, and the public demo are in English ([#10](https://github.com/Hapenkoodi/investment-signals/pull/10)).
- A watchlist separate from holdings (`data/private/watchlist.yaml`), with CLI commands and an optional brief section. A settings page for non-secret choices (`data/private/settings.yaml`). An environment variable wins over the file, and the file wins over the default, except `POE_REASONING_EFFORT`: when that variable is set, even to empty, it wins. `POE_API_KEY` is never typed or shown ([#11](https://github.com/Hapenkoodi/investment-signals/pull/11)).
- A recorded Claude-Haiku-5.5 brief in the public demo, and live measurements in `docs/metrics/live-2026-12-15.md` ([#13](https://github.com/Hapenkoodi/investment-signals/pull/13)).
- Layout polish for phones and charts: no sideways scroll at 390 px, the value line kept as a thin accent stroke, an "AI summary" with a "figures from code" badge, and the run timeline as a bar chart ([#14](https://github.com/Hapenkoodi/investment-signals/pull/14)).
- Per-stock financial and risk indicators, computed in code. Financials are P/E, EV/EBITDA, profit margin, revenue growth, and debt to equity. Risk figures are annualized volatility, max drawdown, a 95% one-day historical VaR, and beta. A missing input stays blank. Each row shows its source and date ([#17](https://github.com/Hapenkoodi/investment-signals/pull/17)).
- A reader for Nordnet Finland's own transaction export (UTF-16, tab-separated, Finnish headers). Trades are matched to holdings by ISIN ([#18](https://github.com/Hapenkoodi/investment-signals/pull/18)).
- `SECURITY.md`, `pip-audit` in CI, a SHA256 check on the gitleaks download, and Dependabot ([#15](https://github.com/Hapenkoodi/investment-signals/pull/15)).

### Fixed

- Portfolio volatility uses only days when every price and FX series traded. Holdings with no price are named in a warning. The digit guardrail still rejects figures in model prose and allows a number inside a name, such as Q3, 5G, or S&P 500 ([#12](https://github.com/Hapenkoodi/investment-signals/pull/12)).
- A transaction file that has a header and no rows is an empty book, not an error ([#18](https://github.com/Hapenkoodi/investment-signals/pull/18)).

### Changed

- GitHub Actions dependencies bumped by Dependabot ([#16](https://github.com/Hapenkoodi/investment-signals/pull/16)).

## [0.4.0] - 2026-12-14

Through [80bdc0b](https://github.com/Hapenkoodi/investment-signals/commit/80bdc0b713059db0e7b6b34c65fdd7b3406f05a2), which also includes [#5](https://github.com/Hapenkoodi/investment-signals/pull/5) through [#8](https://github.com/Hapenkoodi/investment-signals/pull/8).

### Added

- A "What this project demonstrates" section in the README and architecture decision records 0001–0006 ([#5](https://github.com/Hapenkoodi/investment-signals/pull/5)).
- Nordnet and OP CSV import, a monthly Poe point cap, and `investment-signals` with no arguments to open the dashboard ([#6](https://github.com/Hapenkoodi/investment-signals/pull/6)).
- An agent timeline and portfolio charts on the dashboard ([#7](https://github.com/Hapenkoodi/investment-signals/pull/7)).
- A static public demo of the fictional portfolio, plus `live-eval` and `compare-models` ([#8](https://github.com/Hapenkoodi/investment-signals/pull/8)).
- ETF and fund holdings. Fund profit distributions and listed ETF distributions are fully taxable capital income. Listed-company dividends stay at the 85% taxable fraction. A fund can carry a manual euro price. An ISIN is stored and is not used for pricing. An ETF or fund on an equity savings account is a warning. The dashboard can pick a Poe model. The default model is Claude-Haiku-5.5. Requests send web search off and reasoning effort `low` unless configured otherwise. Decision record 0007 ([#9](https://github.com/Hapenkoodi/investment-signals/pull/9)).

## [0.3.0] - 2026-12-14

Through [56531ab](https://github.com/Hapenkoodi/investment-signals/commit/56531abce1e2310480b78e81fee39c23154417d2).

### Added

- A dashboard that binds to `127.0.0.1`: view the portfolio, edit holdings and transactions, and start a brief. API tests and a Playwright walk-through. Start with `uv run investment-signals web` ([#3](https://github.com/Hapenkoodi/investment-signals/pull/3)).

## [0.2.0] - 2026-12-14

Through [2ad5858](https://github.com/Hapenkoodi/investment-signals/commit/2ad5858fd4df77c5242088cbaffc5aa2ddfaba93).

### Added

- A tax section in the brief, LanceDB retrieval, expanded evals, and an eval report uploaded from CI ([#2](https://github.com/Hapenkoodi/investment-signals/pull/2)).

## [0.1.0] - 2026-12-14

Through [c3fed06](https://github.com/Hapenkoodi/investment-signals/commit/c3fed0663727ab42675a031152e864860b8589f6).

### Added

- The domain-agnostic core and the investing plugin. PydanticAI agents write prose only. A guardrail rejects figures in that prose and drops a document that tries to override the instructions. SQLite stores traces and a cost log. CI uses a fake provider. `fi_tax` computes selected Finnish tax rules without calling a model ([#1](https://github.com/Hapenkoodi/investment-signals/pull/1)).
