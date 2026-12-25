# ADR 0013: One listing page is read on request

## Status

Accepted, 25 December 2026. Changes one decision of [ADR 0012](0012-forest-listings-without-scraping.md).

## Context

ADR 0012 decided that nothing is fetched from a listing site. Typing every value by hand took too long. The owner asked for a listing to be added from its link.

Metsätilat.fi was checked on 25 December 2026. Its robots.txt closes only `/back-office`. No terms about copying or automated use were found on its public pages. That is not a permission, so the use is kept as small as a person's own visit.

## Decision

- The owner gives the link of one listing, and one press reads that one page. Nothing is searched, no link on the page is followed, and nothing runs on a schedule.
- Only listing addresses of Metsätilat.fi are opened. Redirects are not followed.
- The totals, the description, and the forest tables are saved on the owner's machine. The seller's name, phone number, and mail address are not. Nothing is published.
- When the page is not understood, nothing is saved, and the owner adds the listing by hand.

## Consequences

- The site sees which listing was read, as when it is opened in a browser.
- A change in the layout of the site can stop the reading. Other sites still need typing.
- If the site forbids this later, the button has to go.
