# Dashboard design

The local dashboard and the static demo share one look. These are the rules for that look. They come from the parts of Linear, Stripe, Koyfin, and TradingView that stay readable when the page is full of numbers.

## Hierarchy

The first screen answers four questions, in this order: what the portfolio is worth, how it moved, what is still unrealised, and what the tax estimate is. Charts and the holdings table come next. A brief, a run log, and an agent timeline are their own pages. One page does not repeat all of them.

## Colour

Green means a gain. Red means a loss. Those two colours are not used for buttons, links, or decoration. Everything else is a neutral surface, a muted label, or one blue accent for actions. The default theme is dark. A light theme is available from the header and is stored in `localStorage` under `investment-signals-theme`.

## Type and numbers

The UI uses a system sans-serif stack. There is no webfont and no request to a CDN. Amounts and percentages use tabular numerals and sit on the right in tables. A gain is prefixed with `+`. A loss uses a minus sign.

## Space and chrome

Spacing follows an 8 pixel step. Cards have room around the number, not a heavy border. The primary navigation sticks to the top. On a narrow window the KPI row wraps and tables scroll sideways instead of squeezing the figures.

## Charts

Charts are inline SVG drawn by the app, so the page does not load a chart library. Strokes and fills use the same CSS variables as the rest of the theme, so a theme change recolours them. A missing price series is an empty state, not a broken image.

## States and contrast

An empty list says what is missing and what to do next. A running brief shows its stage. Body text and muted labels are chosen for contrast against both surfaces. The theme control is a button with an accessible name. Motion on the running indicator is dropped when the browser asks for reduced motion.

## Language

Every label in the dashboard, the demo, and the brief page is English. Tax rules stay the Finnish rules in `fi_tax`. The account values stored in the files (`arvo-osuustili`, `osakesaastotili`) are unchanged. The screen shows "Book-entry account" and "Equity savings account".

## Watchlist and settings

The watchlist is a separate list from owned holdings. Its prices, changes, and fundamentals are computed in code. Settings that are not secrets live in `data/private/settings.yaml`. An environment variable wins over that file, and the file wins over the code default. The one exception is `POE_REASONING_EFFORT`: when the variable is set, even to an empty string, the file is not consulted. The Poe API key is never written to the file or shown in the page.
