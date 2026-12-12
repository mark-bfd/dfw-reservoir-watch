# DFW Lake Watch

A live map of the Dallas-Fort Worth water supply: how full each major reservoir is, who owns it, and how water moves between the lakes, the rivers and the cities they serve.

## What it shows
- **19 reservoirs** serving DFW, colored by owner: Tarrant Regional Water District, Dallas Water Utilities, North Texas Municipal Water District, and shared holders.
- **River flow** at about 60 USGS gages, averaged over 7 days.
- **A water balance for each lake**: gaged inflow − gaged release − evaporation − modeled withdrawals, compared with the observed change in storage. What the model cannot explain is shown, not hidden.

## Data
| What | Source | Measured or estimated |
|---|---|---|
| Lake level, storage, surface area | Texas Water Development Board, [waterdatafortexas.org](https://www.waterdatafortexas.org/reservoirs/statewide) | Measured (daily) |
| River flow | USGS daily values | Measured (daily) |
| Pipeline deliveries, city use | Typical annual demand × a monthly factor, split across each utility's sources | **Estimated** |
| Evaporation | Typical North Texas monthly lake evaporation × surface area | **Estimated** |

Ownership notes are summaries of public descriptions; contract volumes are approximate. The model is in `config/system.json`.

## Running it
- `python scripts/fetch.py` pulls the data and writes `data/snapshot.json`.
- `python scripts/serve.py` serves the page locally at http://127.0.0.1:7190/.
- Live at https://dfwlakewatch.com/ , rebuilt on GitHub's schedule by `.github/workflows/pages.yml` (hourly is requested; GitHub has been running it about twice a day).

Python standard library only. The page's one outside script is the GoatCounter visitor counter (no cookies, no personal data); the link preview image is `web/og.png`.

## Copyright
© 2026 BFD-Mapping ([www.BFD-Mapping.com](https://www.bfd-mapping.com/)). All rights reserved. The page design, code and model are not licensed for reuse. Lake and river data are public records of the Texas Water Development Board and the U.S. Geological Survey.
