<p align="center">
  <img src="docs/images/banner.png" alt="Tracings: the map on a computer and the report on a phone" width="100%">
</p>

<p align="center">
  <a href="https://cptbatur.github.io/Tracings/"><b>Open the site</b></a> ·
  <a href="#how-to-use-it">How to use it</a> ·
  <a href="#limits">Limits</a> ·
  <a href="#for-developers">For developers</a>
</p>

<p align="center">
  <a href="https://github.com/Cptbatur/Tracings/actions/workflows/scrape.yml"><img src="https://github.com/Cptbatur/Tracings/actions/workflows/scrape.yml/badge.svg" alt="Weekly notice update"></a>
</p>

Tracings compares a ship's route with the ADMIRALTY Temporary and Preliminary (T&P) Notices to Mariners.
It lists the notices on or near the track and draws them on a map.

> [!WARNING]
> **Not for navigation.** Tracings is an unofficial cross-check. It is not affiliated with or approved by the UKHO.
> The official notices, charts and publications always come first, and the master's decision is final.

## What it does

- **Checks the whole track.** Notices within the cross track distance are a *conflict*. Notices within the wider limit are a *caution*. You set both distances.
- **Draws what the notice says.** Points, lines, cables, circles and areas are read from the wording of the notice.
- **Follows cancellations.** Weekly bulletins and the monthly in-force list are both used.
- **Keeps your route private.** The route file is read in your browser and is not uploaded.
- **Converts routes.** Opens RTZ, GPX, RT3, CVT, RTE and CSV. Saves RTZ and GPX.
- **Prints.** A list for the passage plan, with or without the full texts.

## Screenshots

**Map:** route in blue, conflicts in red, cautions in amber.

![Map with a demo route through the English Channel](docs/images/map.png)

**Report:** the most urgent notices first.

![Report with conflicts and cautions](docs/images/report.png)

**Day, dusk and night colours** for the bridge.

![The report in day, dusk and night colours](docs/images/lights.png)

The pictures show an invented route, [docs/demo-route.gpx](docs/demo-route.gpx). You can use it to try the site.

## How to use it

1. Open **[cptbatur.github.io/Tracings](https://cptbatur.github.io/Tracings/)**.
2. In **Route**, open your route file and set the two distances. No file at hand? Press **Try a sample route**.
3. Press **Check route**.
4. Read every notice in **Report**. Press a notice to see its text, or see it in **Map**.
5. Check the bulletin week and the in-force list date at the top of the page.

## Limits

- Only ADMIRALTY T&P notices are checked. NAVAREA, coastal and local warnings are **not** included.
- An empty result does not mean that the route is clear.
- Software reads the notice texts, so mistakes are possible. Compare with the original notice.
- The coastline is approximate.
- An up-to-date ENC does not mean that all T&Ps are in the ECDIS.

## How it works

```mermaid
flowchart LR
  A[Weekly bulletins<br>and in-force list] --> B[scraper.py<br>inforce.py]
  B --> C[notice_shapes.py<br>wording to shapes]
  C --> D[(tp_notices.json)]
  D --> E[index.html]
  R[Your route file] --> E
  E --> F[Report and map]
```

GitHub Actions runs the update every Friday, and again on Monday. If a bulletin cannot be read, the previous data stays in place.

## For developers

| Path | Content |
|---|---|
| `index.html` | The whole site: route reading, distances, report, map |
| `scraper.py` | Downloads the bulletins and writes the notice data |
| `inforce.py` | Reads the monthly in-force list |
| `notice_shapes.py` | Turns the wording of a notice into points, lines and areas |
| `data/` | Notice data and coastline |
| `lib/` | Leaflet, stored here so that the site needs no other server |
| `pdf_cache/` | Downloaded bulletins |
| `tests/` | Tests |
| `docs/` | Pictures and the demo route |

```bash
pip install -r requirements.txt
python -m unittest            # tests
python -m http.server 8000    # then open http://localhost:8000
```

## Sources

- Notices to Mariners: © Crown Copyright, UK Hydrographic Office. All rights reserved. The official source is [admiralty.co.uk/msi](https://www.admiralty.co.uk/msi).
- Coastline: [Natural Earth](https://www.naturalearthdata.com/), public domain.
- Map library: [Leaflet](https://leafletjs.com/), BSD 2-Clause. See [lib/LICENSES.txt](lib/LICENSES.txt).
