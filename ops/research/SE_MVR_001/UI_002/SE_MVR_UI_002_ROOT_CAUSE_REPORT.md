# UI-002 root cause

Base commit d6a8120cb9357ab05b8758a272afa76c5648426f. The original port 8844 entrypoint served archived homepage SHA-256 a533b3c4688c0f590b4cc94890ebf6d29a51112418f603b479d0f6a4f9023d28. The old owner ZIP, 37.68-second recording, desktop/mobile images and fresh Chromium visits agreed.

| Reproduced result | Desktop 1440 × 900 | Mobile 390 × 844 |
| --- | ---: | ---: |
| Overview financial summary cards | 3 | 3 |
| Overview structural graphs | 0 | 0 |
| First HYPE graph top position | 1041 px | 1693 px |
| Graph viewport height | 900 px | 844 px |
| Play on the sole actual capture | Jumped to Dec 5, all 6 groups missing | Jumped to Dec 5, all 6 groups missing |

The route and evidence file loaded successfully. The overview renderer generated metric summaries instead of graphs. The asset renderer used a decorative connector over two rows of cards and placed it after the narrative. Runtime replay indexed all cutoff entries even though only one was acquired. The old test passed when Play moved into missing dates, and it treated a graph discovered below normal view as sufficient.

UI-002 renders a claim-centered SVG on the overview and the default asset viewport, binds each state to its recorded evidence IDs and relationships, and keeps missing cutoffs selectable without replaying them.
