# Dashboard design

The local dashboard and the static demo share one look. These are the rules for that look. They come from the parts of Linear, Stripe, Koyfin, and TradingView that stay readable when the page is full of numbers.

## Hierarchy

The first screen answers four questions, in this order: what the portfolio is worth, how it moved, what is still unrealised, and what the tax estimate is. Under those cards, an AI summary shows the model's headline and two or three sentences, marked "figures from code", with a count of agents, blocked injections, and figures that remained in the model's prose. Charts and the holdings come next. The run timeline is a bar chart: stages are bars, commentary agents share one clock, tool calls collapse into one row, and a rejected document is a marker.

## Colour

Green means a gain. Red means a loss. Those two colours are not used for buttons, links, or decoration. A loss-harvest note uses a neutral surface. Weight and sector bars use one accent colour. Cash is drawn apart from the holdings. Everything else is a neutral surface, a muted label, or one blue accent for actions. The header follows the system light or dark theme. The sun or moon control stores a choice in `localStorage` under `investment-signals-theme` and that choice overrides the system.

## Type and numbers

The UI uses a system sans-serif stack. There is no webfont and no request to a CDN. Amounts and percentages use tabular numerals and sit on the right in tables. A gain is prefixed with `+`. A loss uses a minus sign.

## Space and chrome

Spacing follows an 8 pixel step. Cards have room around the number, not a heavy border. The primary navigation sticks to the top and stays on one line at 390 pixels wide. On that width, holdings and other wide tables become stacked cards, and the page does not scroll sideways.

## Charts

Charts are drawn by the app, so the page does not load a chart library. The value chart uses straight segments on an axis fitted to the values. Axis ticks are round amounts in euros, such as 20,000, 23,000, and 26,000. The drawing fills its box at every width, so the line meets the amounts and the dates beside it, and the stroke stays at 2 px. Hover shows the day and the value. Weight and sector labels are at least 12 pixels. Strokes and fills use the same CSS variables as the rest of the theme, so a theme change recolours them. A missing price series is an empty state, not a broken image.

## States and contrast

An empty list says what is missing and what to do next. A running brief shows its stage. Body text and muted labels are chosen for contrast against both surfaces. The theme control is a button with an accessible name. Motion on the running indicator is dropped when the browser asks for reduced motion.

## Language

Every label in the dashboard, the demo, and the brief page is English. Tax rules stay the Finnish rules in `fi_tax`. The account values stored in the files (`arvo-osuustili`, `osakesaastotili`) are unchanged. The screen shows "Book-entry account" and "Equity savings account".

## Per-stock indicators

A holding or a watchlist name has its own page. Financial ratios (P/E, EV/EBITDA, profit margin, revenue growth, debt to equity) are copied from the market source. Risk figures (volatility, max drawdown, 1-day 95% VaR, beta) are calculated from daily closes. Volatility uses the same 252-day sample standard deviation as the portfolio. VaR is the nearest-rank historical loss and stays blank below 20 returns. Beta is the sample OLS slope against the other holdings' euro value, or against the whole book for a name that is only on the watchlist. A missing input is a blank. The source column is a short label, such as "Demo data (fictional)" or "Price history", and the date stays on one line. The method for each risk figure sits in the card note and in a tooltip. The page does not estimate a figure the source did not provide, and it does not include a market gauge.

The price trend compares the last close with its 50-day and 200-day averages, with the close three months earlier, and with the highest and lowest close of the last 52 weeks. It is rising when the price is above the 50-day average and that is above the 200-day average, falling when both are the other way round, and mixed otherwise. The figures are blank when the history is too short: the 200-day average needs 200 closes, and the high and the low need 52 weeks. The portfolio page has the trends of every holding and tells what is new in the last five sessions: a price that crossed its 200-day average, a 50-day average that crossed the 200-day average, and a new 52-week high or low. The chosen period does not change them. The closes are the saved ones, which the source adjusts for dividends and splits, so a high can differ from the one an exchange shows. A brief does not have the trends, because it fetches a shorter price window. The code computes everything, and a trend is not a forecast or a recommendation.

## Look-through

A fund or ETF is split by country and by sector when an allocation is known. The price source is used when it has a split. A split entered on the holding is used only for a dimension the source does not provide. The sector chart, the country chart, and the sector alert use that opened exposure. A fund with no sector split stays in the ETF or Fund group. A missing country is Unknown. Nothing is filled in by guessing.

## Currency risk

The portfolio page groups the holdings by the currency they are priced in. The shares are of the whole portfolio, cash included, and cash is in euros. The effect of a 10% fall is the value in that currency times 10%, with share prices unchanged. The change of a rate in twelve months comes from the saved rates and is blank when they are shorter. The chosen period does not change these figures. A fund priced in euros can own companies in other currencies, or be hedged. Neither is known from its countries, so the page tells the share of such funds and does not estimate their currencies.

## Page order

A page starts with what is looked at most often. The portfolio page goes from the key figures and the summary to performance, holdings, price trends, and allocation, then to tax, dividends, and costs. Market sentiment is last, because it is not about the portfolio. Forms and long explanations come after the figures, and what is seldom needed is folded. A brief has its alerts right after the summary. A brief saved by an older version keeps the order it was written in.

A table with four or more columns becomes cards on a phone. A shorter one stays a table. `tests/test_page_layout.py` checks the order.

## Dividend forecast

The portfolio page estimates dividends for the next 12 months, holding by holding. The annual amount per share comes from the price source when that source has one. An amount entered on the holding is used only when the source has none. The euro figure is the share count times that amount, converted at the latest euro rate. A listed share is 85 percent taxable. An ETF distribution and a fund profit share are 100 percent taxable. After tax subtracts the 30 percent basic rate from that taxable share. Each row shows the source and the date. The total is marked as an estimate. A missing amount is an empty cell, and that holding is left out of the total. The forecast does not invent payment days. The ones the source knows are on the Calendar page.

## Fund costs

Each fund and ETF on the portfolio page shows its ongoing charge as a percent, the source, and the date. The price source is used when it has a charge. A percent entered on the holding is used only when the source has none. The yearly euro amount is that charge times the current euro value, calculated in code. A missing charge is an empty cell, and that holding is left out of the total. The total says the costs are about that many euros a year. It is not a bill.

## Nordnet import

The Transactions page accepts Nordnet's own export. The preview lists each parsed row as new, changed, removed, or unchanged against the transactions file. The file is written only after confirmation, with the same parser the command line uses. A monthly reminder is optional. When it is on, the portfolio page asks for this month's export until an import is saved. The reminder is not sent to a phone.

## Prices and ISINs

The Prices page sorts every holding by its price: needs one, manual, or exchange. A holding needs attention when nothing prices it, or when its manual price is more than 31 days old. An ISIN that is only in the trades is listed too. Linking to a ticker changes the holding and its rows in the transactions file in one step, because a holding under a ticker with trades under an ISIN would lose its cost and tax lots. Only the ticker cells of the transactions change. Both files are written beside the originals and checked with the tax library before they replace them. Two positions are combined only when the owner confirms it, unless the holding already names that ISIN. The page does not check the ticker with Yahoo, because a page request makes no network call. The background refresh fetches the price, and a ticker without one stays on the list. Manual prices are saved all together or not at all. The public demo has no Prices page.

## Analysis

The Analysis page answers three questions in this order: where the return came from, who brings the risk, and what would happen if. The periods change only the first part, so they stand next to its title. A table that splits a whole ends with the whole. Only a holding with clearly more risk than weight gets a mark. A scenario has its assumption under its name, so the sum is never read alone. The formulas are in [portfolio-analytics.md](portfolio-analytics.md). The public demo has no Analysis page.

Blue is a gain and red is a loss in the heat tables, because red and green look the same to many people. Every coloured cell has its figure. A gauge needs an end for its scale, so only a figure with a limit has one, and the limit is at the same place on each gauge. Shapes that need width, such as the map, give way to a list on a phone.

## Security register

The Securities page starts with what needs a decision, because nothing else on it needs action. A question shows the two records side by side with every code and name, and says why it is asked. The answers have the same size, and either can be undone from the same page. A security has its own page: the chosen values first, then what each source says, and the history last. Sources that disagree are named, not hidden. The rules are in [securities.md](securities.md). The public demo has no Securities page.

## Data checks and the figure pages

The Data page starts with what needs a look: errors first, because they can make a figure wrong, then warnings, which can be right. Only a warning has a button to mark it as correct. The sources come next, and the list of all rules is folded, because it matters only when someone asks what was checked. A key figure on the Portfolio page is a link with a dotted line under its label. Its page has the rule in one sentence, the inputs in a table whose last row is the figure, and the sources. The rules are in [data-quality.md](data-quality.md). The public demo has neither page.

## Target weights

Targets are percents of the holdings without cash. Company targets and sector targets are two separate sets in `targets.yaml`. For a new sum, the total is the priced holdings plus the sum, and each target is worth its percent of that total. A name's gap is what it is short of that value. The sum is divided in proportion to the gaps, no name gets more than its gap, and the cents add up. A name at or above its target gets nothing, and nothing is sold. When every gap is filled, the rest is shown as left over.

A name without a price is left out with a warning, and the other targets then share the whole in their own proportions. A holding without a target counts in the total and gets no money. The sectors follow the same rule as the exposure on the dashboard: a fund is split when its split is known, and otherwise stays in the ETF or Fund group. Units are left blank when the currency of a watchlist price is unknown, has no saved euro rate, or may be in pence or cents. A company target follows the holding when it is linked to a ticker on the Prices page. A `targets.yaml` that cannot be read is reported and never overwritten. The calculation is in code and no model is called. The public demo has no Targets page.

## Calendar and releases

Dates and releases have different sources. The earnings date, the ex-dividend date, and the payment day come with the ratios from the market source, so they need no request of their own. A date is copied as it is. The source's estimate says so, a span of days stays a span, a past date is dropped, and a missing one is a gap. A name without any coming date is listed under the table, but a fund is not, because it has no earnings report.

Releases come only from feeds whose address the user has saved. The app does not search for a feed and does not read news pages. A feed is read in the background at most every three hours, and an hour after a failure. A page never waits for one. When a feed fails, the page and the brief say why, and the releases read earlier stay. With the example market nothing is fetched, the releases are fictional, and the day is the last day of the example prices.

A feed is text from outside. The address must be `https` on a public web site. The host is looked up once, every address of it must be public, and the connection goes to the address that was checked. A redirect goes through the same checks. Titles and summaries are cut to plain text. A release that tries to instruct a model is dropped, counted, and named by company. In a brief the text is escaped, so it cannot make a link, a table cell, or a facts block.

A brief shows the dates of the next 90 days and the releases of the last 14 days. Code writes the table. The model gets the titles and summaries without their figures, and its text goes through the same figure guardrail as the rest. The user's own `news/` and `reports/` files are read as before. With the setting off, the section and the fetching are both gone.

## The weekly message

`web/weekly.py` writes the brief and the text of the message, and `investment-signals weekly` prints it. Scheduling and sending are left to a tool that already does both, so there is no scheduler, bot token, or chat client here. The output stream has only the message. Everything else goes to the error stream.

The message is read from the saved brief. The headline and the sentences are the model's. The alert counts and the dates come from the parts code wrote. Amounts, weights, and returns are left out, because a chat service can read the message. The model's text loses its markup, and a sentence with a link, a host name, a `MEDIA:` reference, or an instruction is left out. A failed run is a message too, so a quiet week and a broken job do not look the same. It gives the reason only when this app wrote it. Another error can quote the model or the portfolio, so it stays in the log.

## Price and risk alerts

`plugins/investing/alerts.py` has the rules, and `web/alerts.py` has the page and the message. A target price is reached when the last close is at or below it. A weight or a fall is crossed when it is at or above its limit. The weight is the one on the portfolio page, a share of the whole with cash. The fall is counted from the highest close of the last twelve months.

A crossed limit is told once and remembered in `alerts-told.json`. It is told again only after the figure has moved back by 3 percent of the limit, or when the limit is changed. Otherwise a price that swings around its limit would send a message every day. The memory is saved after the message is printed, so a crash repeats an alert and does not lose it.

A missing price is never estimated. A price more than seven days old crosses nothing. When any holding has no price at all, no weight is checked, because the others would look too large. Such a gap is told once as well, so silence does not hide it.

The message follows the rule of the weekly one: public market figures only. The weight, the limits, and the target prices are on the page. The sentence of the model is optional. It gets the names, what happened in words, and the titles of recent releases as untrusted text. It is dropped if it has a figure, a link, or an instruction, and the alert is sent without it.

## Company facts on the page of a name

The page of a holding or a watchlist name starts with the same facts and description as the card of a watchlist suggestion. With live prices they are saved in `prices.sqlite` by the background refresh, and an answer with only a part of the facts keeps the saved ones. A gap can be filled from a saved suggestion of the same source. The description is the price source's own text, shown as text, and is not given to a model.

## The review file

`web/review_file.py` writes one Markdown file from the same functions the pages use, so a figure in the file is the figure on the page. It is made on request, sent only as the answer to that request, and not saved or cached by the app. The owner chooses where it goes, so the default has no euro amounts and no unit counts. An ISIN used as a key is replaced with the name of the holding, and a last pass over the text removes anything else that looks like an ISIN. The names and descriptions from the price source go through the same check as a news document: text that tries to instruct a model is dropped and counted in the file.

## Links to a company

`web/links.py` decides whether a name is a link. It asks `known_tickers`, which lists the names `load_stock` has a page for: holdings, the watchlist, and securities in the trades. A name without a page, such as a bare ISIN, stays plain text, so no link leads to a missing page. In a brief only the "Ticker" column becomes links. A link written in the text of a brief is still dropped.

## Market sentiment

The portfolio page ends with a gauge from 0 to 100. The components behind it are folded under it. The score is the average of the components the price source can supply. Volatility uses VIX: 12 or lower scores 100, 32 or higher scores 0. Momentum is the index close against its 125-session average. Breadth is a proxy, equal-weight versus cap-weight, not an advance/decline count. A missing component is left blank and left out of the average. The page says the gauge is our own calculation, not CNN's Fear & Greed Index, and that it describes recent conditions and does not predict. Put/call and the high-yield bond spread are left out. The demo series are made up.

## Mention trends

Mention trends are off until Settings chooses GDELT. The latest day's mention count is compared with the median of the earlier days. The marker appears only when the latest count is at least twice that median and at least three mentions above it. The stock page lists the daily counts and the source titles. A title that matches the injection check is dropped. The summary is written in code and contains no figures. The page says the trend is not a buy or sell signal. A failed GDELT call is a notice. The demo counts are made up.

## Watchlist suggestions

The first visit of a day builds that day's list of at most four names. A name qualifies when its last close is above its 50-session average, that average is above the 200-session average, and the return over 63 sessions is positive. Names are ranked by that return divided by their annualized volatility over the same sessions. A sector that the holdings are not known to cover adds a small preference. At most two names share a sector, and a name shown in the last 14 days comes back only when there are too few others. The model is not asked.

With live prices the candidates come from Yahoo's screener, one request per region (Finland, Sweden, United States). Twelve names are then read in full and checked against the rules from their own price history. The screener request holds a region, a market value, and a trading volume, and nothing about the portfolio. This runs in a background thread. The page does not wait, and a failure is a notice that is retried after ten minutes. Suggestions use at most half of the monthly GDELT limit.

The name of a suggestion opens a card with facts about the company. They come from the same answer that gave the ratios, so the picked names need no further request, and they are saved with the day. The first sentence of the description is also in the list itself, under the industry, because a sector alone does not say what a company does. The source sometimes answers with only a part of the facts. A name saved without a description is therefore read again in the background, a moment later and then at most once an hour, and only the gaps are filled. The description is the source's own text: it is shortened to whole sentences, escaped, and not given to the model. Only an `http` or `https` address becomes a link.

A day is saved once, with its date and price source, and its names, prices, and reasons are never replaced. Days older than a year are dropped. Valuation against a name's own history is not a rule, because the price source has no history of the ratios.

## Login

The login page has one field in one narrow card, and no navigation, because the links would only lead back to it. The field has the focus. An error is above the field and says what to do when there is something to do. Logging out is at the end of Settings.

## Watchlist and settings

The watchlist is a separate list from owned holdings. Its prices, changes, and fundamentals are computed in code. Settings that are not secrets live in `data/private/settings.yaml`. An environment variable wins over that file, and the file wins over the code default. The one exception is `POE_REASONING_EFFORT`: when the variable is set, even to an empty string, the file is not consulted. The Poe API key is never written to the file or shown in the page.

The default provider is `auto`: Poe when the key is set, and the fake provider otherwise. `serve_local` starts one Poe brief after the port is open and before the server runs. It is skipped when no point cap is set, when the setting is off, or when a Poe brief of the same portfolio already exists for the local date. Creating the app does not start one, so tests and the static demo never do.
