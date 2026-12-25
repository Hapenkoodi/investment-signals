# ADR 0012: Forest listings without scraping

## Status

Accepted, 24 December 2026. Since version 1.8.0, the owner can have one listing page read ([ADR 0013](0013-one-listing-page-on-request.md)).

## Context

The second domain follows forest properties for sale. Listing sites own their content, and a public robots.txt is not a permission. A price per hectare says little without past sales to compare with. ADR 0002 promised that a new domain needs no change in the core.

## Decision

- Nothing is fetched from a listing site. The owner types a listing or pastes its text. Code reads the numbers from the text, and asks when the text has more than one candidate.
- Past sales come from the open statistics service of the National Land Survey of Finland (CC BY 4.0, no key). The tables of the whole country are downloaded each time, so the service does not learn which places are followed.
- A listing is compared with the nearest area that has at least 30 sales of the same size class. The service itself warns about smaller samples.
- The plugin has its own folder and run log. Its notes do not mix with the briefs of the portfolio.

A short search found no open-source tool that compares Finnish forest listings with past sales.

## Consequences

- The core did not change. A test checks that the plugin imports nothing from the investing plugin.
- The owner adds each listing and each new price by hand.
- The median does not know the trees of a property. The page says so, and shows the price per cubic metre of timber when the volume is known.
