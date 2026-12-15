# idf-rail-pulse

**A day of Île-de-France trains, replayed from the official timetable, and a few questions I was curious about along the way.**

![A day of trains in Île-de-France](docs/img/a_day_of_trains.gif)

Every RER, Transilien and TER train that runs on a typical Tuesday (5,473 trains, 471 stations), moving from station to station as the [IDFM](https://www.iledefrance-mobilites.fr/) timetable says it should. **Try the interactive map: [myl3ne.github.io/idf-rail-pulse](https://myl3ne.github.io/idf-rail-pulse/)** (or open [`web/`](web/) locally).

## Why this project

In August I came across a video by **Brian Greenlees**, a civil engineer at the University of Illinois, showing trains moving around San Francisco. I kept thinking about it, and I wondered what the same idea would look like for the network I know best: the trains of Île-de-France.

I did not want to copy it, though. Watching the dots is lovely, but the questions that came to me afterwards were more about people than about trains:

- When does the region *breathe* by rail, and how different is a Sunday?
- If I leave a given station at 8:00, where can I actually be 45 minutes later?
- Which stations are well connected, and which ones lose most of their trains at the weekend?

The second question is a graph problem at heart, which is how I first met these ideas in graph theory courses in Lille, and later from a more practical angle in supply chain analytics at West Virginia University. This repo is my attempt to answer those questions with open data and a small, readable algorithm.

## What is inside

| | |
|---|---|
| **Replay** | Every train of the day, interpolated between its stops. Express trains follow the rebuilt track instead of cutting across fields. Click a train to see its departure, its arrival at the final destination and its next stop. |
| **Time from a station** | Click a station, pick a departure time: the map shows the earliest arrival everywhere, computed in the browser with the Connection Scan Algorithm. |
| **Reach in 45 min** | For each of the 471 stations, how many others are reachable within 45 minutes when leaving at 8:00. |
| **Sunday vs weekday** | Trains calling at each station on a Sunday, as a share of a weekday. |
| **PMR button** | Switches every view to wheelchair users: accessible stations, accessible trains, and journeys that only use them. |

The look follows the Île-de-France Mobilités network maps (white paper, light grey, slate frame, official line colours, sky blue for accessibility), so it feels familiar to anyone who has stood in front of a plan in a station.

### The daily pulse

![Trains running at the same time](docs/img/pulse.png)

On the Tuesday studied, up to **422 trains** run at the same time (around 07:50). The two rush hours are very clear on weekdays. On Sunday the curve is much flatter, and it even stays above the weekday curve late in the evening.

### Same network, two moments

![08:15 versus 22:30](docs/img/snapshots.png)

### Where can you be in 45 minutes?

![Earliest arrival from Châtelet - Les Halles](docs/img/isochrone_chatelet.png)

Leaving **Châtelet - Les Halles** at 08:00, the timetable lets you reach 112 stations within 30 minutes, 213 within 45 and 297 within an hour. From Versailles Château Rive Gauche, the same 45 minutes reach 27 stations. The best connected stations at 8:00 are Gare du Nord (217 stations in 45 min), Châtelet - Les Halles (213), Gare de Lyon (205), Luxembourg (201) and Saint-Michel Notre-Dame (198).

![Stations reachable in 45 minutes](docs/img/access45.png)

### Who keeps their trains on Sunday?

![Sunday trains as a share of weekday trains](docs/img/sunday_retention.png)

The median station keeps about **75%** of its weekday trains on Sunday. The south end of line R (Ponthierry - Pringy, Le Coudray-Montceaux, Villabé...) drops to about 40%. Musée d'Orsay goes from 477 to 174 trains, which may be due to planned works on that specific Sunday rather than the usual pattern: one day of data can surprise you, so take single stations with care.

### And in a wheelchair?

![Accessible stations and journeys](docs/img/pmr.png)

This is the part that surprised me most. The IDFM data marks **236 of the 471** rail stations as accessible for wheelchair users (PMR, *personnes à mobilité réduite*); for the other 235 (Châtelet - Les Halles among them) the open data simply does not say. On the train side it looks much better: **92%** of weekday trains are flagged as wheelchair accessible.

When a journey may only start, change and end at confirmed accessible stations, with accessible trains and 5 minutes to change instead of 3, the 45 minutes from **Gare de Lyon** reach **119 stations instead of 205**. For the typical accessible station, the reach in 45 minutes is roughly halved (34 stations instead of 69). Part of this gap comes from missing data rather than missing lifts, which is itself a finding: open accessibility data matters.

## How it works

```
IDFM GTFS (175 MB zip)
   │  gtfs.py     keep rail routes only (GTFS route_type 2), pick a busy Tuesday
   │              and the Sunday of the same week, read stop_times in chunks
   ▼
station-level timetable
   │  tracks.py   rebuild the track shape from the timetable alone
   │  csa.py      Connection Scan Algorithm (earliest arrival, optional PMR mode)
   │  metrics.py  positions, trains running, departures per hour, reach in 45 min
   ▼
web/data/*.json  +  docs/img/*.png, *.gif
```

**Connection Scan Algorithm.** A timetable becomes a flat list of *connections* (one train going from one station to the next), sorted by departure time. A single pass over that list gives the earliest arrival at every station. It is simple enough to run in the browser in a few milliseconds, which is why the "Time from a station" view can be interactive. I use a fixed 3 minutes to change trains in the same station, and the walking links between stations that the feed provides (for example Haussmann Saint-Lazare and Gare Saint-Lazare).

**Accessible journeys.** A station counts as accessible when every rail platform used by trains there has `wheelchair_boarding = 1` in the feed, and a train when its trip has `wheelchair_accessible = 1`. In PMR mode the algorithm can stay on a train through any station, but can only get on or off at accessible ones, and skips walking links because the feed does not say whether they are step-free.

**Rebuilding the tracks.** GTFS shapes exist, but I was curious whether the timetable alone was enough. Express trains skip stations, so "consecutive stops" include long chords (a train running from Paris to the outer suburbs without stopping). An edge is treated as a chord when the other edges already connect its two ends with a detour of at most 35%. Chords are removed, and trains are routed along what is left.

## Run it yourself

```bash
pip install -e ".[dev]"
python -m idf_rail_pulse.build          # downloads the IDFM feed (~175 MB) and rebuilds everything
python -m http.server -d web 8000       # then open http://localhost:8000
pytest                                  # tests run on a tiny hand-made feed
```

The build takes about a minute. You can also pass your own feed with `--gtfs path/to/gtfs.zip`; any GTFS feed with `route_type = 2` should work, with a few tweaks to the map bounds.

## Limits, honestly

- This is the **planned** timetable, not live positions: delays, cancellations and strikes are not in it.
- Trains move at constant speed between two stops, and on straight lines between stations (no curves).
- The track rebuild is a heuristic and can occasionally route a train along a parallel line.
- The analysis covers one Tuesday and one Sunday (`2027-01-05` and `2027-01-10` in the current feed). A different week, especially in school holidays, will give different numbers.
- Metro, tram and buses are left out on purpose: this project is about trains.
- PMR results only use what the open data confirms. A station marked "not confirmed" may well be accessible in real life: for a real trip, check the official IDFM accessibility maps and services.

## Sources and credits

- **Inspiration:** a video by Brian Greenlees (civil engineer, University of Illinois) visualising trains in San Francisco, which I saw in August 2026.
- **Timetable data:** Île-de-France Mobilités, [*Horaires prévus sur les lignes de transport en commun d'Île-de-France (GTFS)*](https://data.iledefrance-mobilites.fr/explore/dataset/offre-horaires-tc-gtfs-idfm/), under the [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/). The files in `web/data/` are derived from it and shared under the same licence.
- **Algorithm:** J. Dibbelt, T. Pajor, B. Strasser, D. Wagner, [*Connection Scan Algorithm*](https://arxiv.org/abs/1703.05997), ACM Journal of Experimental Algorithmics 23 (2018).
- **GTFS format:** [GTFS Schedule reference](https://gtfs.org/documentation/schedule/reference/).
- **Colours:** inspired by the Île-de-France Mobilités network and accessibility (PMR) maps; line colours come from the GTFS feed itself. This is a personal project, not affiliated with IDFM.
- **Map:** [Leaflet](https://leafletjs.com/) (BSD-2, vendored in `web/vendor/`), base map © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors.

Code under the MIT licence.
