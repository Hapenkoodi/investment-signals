# Forest listings

The Forest page follows forest properties for sale in Finland and compares the asking prices with past sales. It is not a valuation by an expert and not advice to buy.

## Start

1. Open **Forest** and press **Update the prices** under Past sales. Do this again when you want newer statistics.
2. Add a listing. For one at Metsätilat.fi, paste its link under **From a link** and press **Read the listing**. For others, paste the text, and code reads the area, price, and volume of timber from it. If the text has two areas or prices, type the right one.
3. Open the listing to change its price or to add a brochure (PDF, `.md`, or `.txt`). A new price on a later day goes to the price history.

The same from a terminal:

```bash
investment-signals forest statistics
investment-signals forest add "Honkakorpi" "Kuhmo" --area 24,5 --price 88000 --timber 2700 --limit 3600
investment-signals forest list
investment-signals forest note
```

## From a link

`investment-signals forest link https://www.metsatilat.fi/osta/123456789` does the same as the button. It reads that one page and fills in the name, municipality, area, price, timber, and description. The last day for offers is in the text. The seller's contact details are not saved, and the brochures are not downloaded.

**Read the page again** on the listing brings it up to date. A new price goes to the price history, and your own name, municipality, and limit stay. Nothing is read by itself, so press it when you want to know. Only Metsätilat.fi is supported ([ADR 0013](adr/0013-one-listing-page-on-request.md)).

## The figures

| Figure | How it is calculated |
| --- | --- |
| Per hectare | Asking price / area |
| Per m³ of timber | Asking price / volume of timber |
| From the median | Price per hectare compared with the median of past sales |

Past sales are from the [statistics service](https://www.maanmittauslaitos.fi/kiinteistotietojen-rajapintapalvelut/kiinteistokauppojen-tilastopalvelu-rest) of the National Land Survey of Finland (CC BY 4.0), for the last full year. They have only properties with forest land and no buildings, and only representative sales. The size classes are 2–5 ha, 5–10 ha, and over 10 ha.

The nearest area with at least 30 sales in the size class is used: the municipality, the sub-region, the region, or the whole country. The page names the area.

The median does not know the trees. Old trees cost more per hectare than young ones, so look at the price per m³ too. That price counts the land as free, so use it only to compare listings.

## Notices

A listing gets a notice when the price per hectare is at or below your limit, when it is at least 20% below the median, or when the price has come down. `investment-signals alerts` tells each notice once. The message has the name you gave to the listing and no figures.

## The note

The model reads up to three excerpts of each of the first eight listings and writes what to ask from the seller. Code puts the figures below the text. A paragraph without a source is removed, and so is a text with figures.

With Poe, the names and the excerpts of the listings are sent to it. Figures, phone numbers, and mail addresses are removed first, but the name of a person in the text is not. Your limits and the links you typed are not sent. A text that is seen to give the model orders is left out, and the note says so. The point limit of the Settings page applies.

## Files

Everything is in `data/private/forest/`: `listings.yaml`, `statistics.json`, `brochures/`, and the notes in `notes.db`. The files in `examples/forest/` are made up, and so are their places and prices.
