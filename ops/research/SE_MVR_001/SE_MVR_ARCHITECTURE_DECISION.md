# Architecture and isolation

| Surface | Existing production or baseline | Local implementation |
| --- | --- | --- |
| structurevidence.org | Native GitHub Pages at remote main `1bc3e72c6f1693e9f550de86e975b51dff26eaf3`, deployment 8382290459. Homepage and Research index returned 200. | Six static research routes under /research/market-value-reconstruction/ with exact root/docs mirrors. Homepage retains the 800V chart and adds a second featured research entry. |
| 800V DC | Stage 2 .org owner-approved production change `bede41683aab28e02e85de6491e12c7d011bd1f8`, native deployment 8375376719. Full record under /cases/800vdc/. Main retains the homepage Evidence Chain, Evidence Evolution and Record History anchors. | Existing homepage chart and case bytes remain preserved. MVR uses the same palette, layout and navigation conventions. |
| structevidence.com | Apex returned HTTP 200. Production routing is defined in deploy/cloudflare-landing/wrangler.jsonc for apex and www. The newest prior tracked verification in the workspace identified Worker version `56dd16eb-4dbf-43e1-8724-2927a60652f2` on December 8. Version was not refreshed through Wrangler during this run. | No commerce, Worker, D1, checkout, credit or billing files changed. Future paid access would reuse the incumbent Worker only after owner and regulatory review. |
| Existing studies and jobs | Existing main owns research and deployment controls. | SE-LCR stayed paused. MOS, MET, PTP, PMD, MCL and ELD protocols, historical case bytes and scheduled tasks remained untouched. |

The isolated checkout branched from the verified remote SHA. The owner's original local main had pre-existing edits and diverged from its tracking branch. No reset, cleanup, merge or push was used. Builds require Python 3.11+ and a static browser. The preview only serves the exact docs tree at loopback and sends a noindex header. No external JS dependencies or new tracking are present on the six new routes.

Raw sources live in access-controlled local receipt directories. Five evidence axes remain distinguishable in practice: observation values, source time/provenance, recorded risks, threshold qualification and price outcomes. The graph JSON ships only approved preview fields. The raw-byte archive, private last-price records and request headers stay out of Git, the website and the owner ZIP. Read-only POST is used only for allowlisted protocol information and public Ethereum calls; no exchange order route exists.

## Future commercial integration

Consider optional, purpose-limited counts of unique visits, source interactions, replay, returning readership and voluntarily expressed interest only after consent/privacy review. Prefer already authorized aggregate analytics if any are later approved for this use. Do not add tracking tags, wallet IDs, events on external sources or personal account storage. Measure task time saved through a voluntary study. Evaluate forecasting separately. Before subscription review, validate fulfillment, permissions, retention, cancellation terms and regulatory language. No pricing or billing is configured for MVR.
