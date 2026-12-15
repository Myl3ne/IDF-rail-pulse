"""Download the IDFM timetables and build everything: web data + figures.

    python -m idf_rail_pulse.build                # downloads the feed if needed
    python -m idf_rail_pulse.build --gtfs feed.zip
"""
from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from .csa import build_timetable
from .gtfs import (ACCESSIBLE, GTFS_URL, NOT_ACCESSIBLE, PARTIAL, UNKNOWN,
                   load_rail_days)
from .metrics import accessibility, departures_per_hour, sunday_retention, trains_running
from .tracks import Tracks

ROOT = Path(__file__).resolve().parents[2]
PMR_CHANGE = 300  # a wheelchair user needs more time to change trains (lifts)


def download(dest: Path) -> Path:
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading IDFM GTFS (~175 MB) to {dest} ...")
    urllib.request.urlretrieve(GTFS_URL, dest)
    return dest


def export_web(weekday, sunday, tracks, edge_colors, out: Path, access: np.ndarray,
               access_pmr: np.ndarray, retention: pd.DataFrame,
               running: pd.DataFrame) -> dict:
    """Compact JSON for the browser: station table + every trip as a list of
    (station index, arrival, departure)."""
    st = weekday.stations.reset_index(drop=True)
    sidx = {s: i for i, s in enumerate(st.station_id)}
    routes = weekday.routes.reset_index(drop=True)
    ridx = {r: i for i, r in enumerate(routes.route_id)}
    def trips_of(day):
        route_of = day.trips.set_index("trip_id").route_id.map(ridx)
        wheel = day.trips.set_index("trip_id").wheelchair_accessible == "1"
        rows = []
        for trip_id, g in day.stop_times.groupby("trip_id", sort=False):
            flat = np.column_stack([g.station_id.map(sidx), g.arr, g.dep]).ravel().tolist()
            rows.append([int(route_of[trip_id]), flat, int(wheel[trip_id])])
        rows.sort(key=lambda r: r[1][2])  # by first departure
        return rows

    ret = retention.reindex(st.station_id)
    # hops that skip stations: the stations they pass through, so the
    # browser can move express trains along the track and not across fields
    via = {}
    for day in (weekday, sunday):
        s_ = day.stop_times
        nxt = s_.groupby("trip_id").station_id.shift(-1)
        for a, b in set(zip(s_.station_id, nxt)):
            if isinstance(b, str):
                p = tracks.path(a, b)
                if len(p) > 2:
                    via[f"{sidx[a]},{sidx[b]}"] = [sidx[x] for x in p[1:-1]]
    data = {
        "weekday": weekday.day.isoformat(),
        "sunday": sunday.day.isoformat(),
        "stations": [[r.name, round(r.lat, 5), round(r.lon, 5), int(r.wheelchair)]
                     for r in st.itertuples()],
        "routes": [[r.line, r.color, r.family, r.route_long_name] for r in routes.itertuples()],
        "edges": [[sidx[a], sidx[b], edge_colors.get((a, b), "#555555")]
                  for a, b in tracks.edges()],
        "via": via,
        "transfers": [[sidx[a], sidx[b], int(s)] for a, b, s in
                      weekday.transfers.itertuples(index=False)],
        "access45": access.tolist(),
        "access45_pmr": access_pmr.tolist(),
        "dep_weekday": ret.weekday.fillna(0).astype(int).tolist(),
        "dep_sunday": ret.sunday.fillna(0).astype(int).tolist(),
        "running": {k: running[k].tolist() for k in running.columns},
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "network.json").write_text(json.dumps(data, separators=(",", ":")))
    for name, day in (("weekday", weekday), ("sunday", sunday)):
        (out / f"trips_{name}.json").write_text(json.dumps(trips_of(day), separators=(",", ":")))
    return data


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gtfs", type=Path, default=ROOT / "data" / "idfm_gtfs.zip")
    p.add_argument("--web", type=Path, default=ROOT / "web" / "data")
    p.add_argument("--figures", type=Path, default=ROOT / "docs" / "img")
    p.add_argument("--no-figures", action="store_true")
    a = p.parse_args(argv)

    (weekday, sunday), _ = load_rail_days(download(a.gtfs))
    print(f"Typical weekday: {weekday.day} ({len(weekday.trips)} trains); "
          f"Sunday: {sunday.day} ({len(sunday.trips)} trains)")

    tracks = Tracks(pd.concat([weekday.stop_times, sunday.stop_times]), weekday.stations)
    from .figures import network_segments
    seg = network_segments(weekday, tracks)
    edge_colors = {(r.a, r.b): r.color for r in seg.itertuples()}
    ids = list(weekday.stations.station_id)
    tt = build_timetable(weekday.stop_times, ids, weekday.transfers)
    access = accessibility(tt, 8 * 3600, 45)
    pmr = pmr_filters(weekday, tt)
    access_pmr = accessibility(tt, 8 * 3600, 45, change=PMR_CHANGE, **pmr)
    retention = sunday_retention(departures_per_hour(weekday.stop_times),
                                 departures_per_hour(sunday.stop_times))
    running = trains_running(weekday.stop_times, weekday.trips, weekday.routes)
    running_sun = trains_running(sunday.stop_times, sunday.trips, sunday.routes)
    running = running.join(running_sun.drop(columns="minute").add_suffix("_sunday"))

    export_web(weekday, sunday, tracks, edge_colors, a.web, access, access_pmr, retention, running)

    summary = summarize(weekday, sunday, access, retention, running, access_pmr)
    (a.web / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    print(json.dumps(summary, indent=2, ensure_ascii=False))

    if not a.no_figures:
        from .figures import make_all
        make_all(weekday, sunday, tracks, tt, access, retention, running, a.figures, pmr)
        import shutil
        shutil.copy(a.figures / "preview.png", a.web.parent / "preview.png")  # link preview image


def pmr_filters(day, tt) -> dict:
    """Stations and trains a wheelchair user can use (see csa.earliest_arrival)."""
    station_ok = (day.stations.set_index("station_id").wheelchair
                  .reindex(tt.station_ids) == ACCESSIBLE).to_numpy()
    acc = day.trips.set_index("trip_id").wheelchair_accessible == "1"
    return {"station_ok": station_ok, "trip_ok": acc.reindex(tt.trip_ids).fillna(False).to_numpy()}


def summarize(weekday, sunday, access, retention, running, access_pmr) -> dict:
    st = weekday.stations.assign(access45=access, access45_pmr=access_pmr).set_index("station_id")
    wc = st.wheelchair.value_counts()
    gdl = st[st.name == "Gare de Lyon"].iloc[0]
    st = st.join(retention)
    busy = st[st.weekday >= 40]  # ignore stations with only a handful of trains
    fam = [c for c in running.columns if c in ("RER", "Transilien", "TER")]
    total = running[fam].sum(axis=1)
    peak = int(total.idxmax())
    return {
        "weekday": weekday.day.isoformat(),
        "sunday": sunday.day.isoformat(),
        "trains_weekday": len(weekday.trips),
        "trains_sunday": len(sunday.trips),
        "stations": len(st),
        "peak_trains_running": int(total.max()),
        "peak_time": f"{int(running.minute[peak]) // 60:02d}:{int(running.minute[peak]) % 60:02d}",
        "best_access45_at_8am": st.nlargest(5, "access45")[["name", "access45"]].values.tolist(),
        "lowest_sunday_retention": busy.nsmallest(8, "retention")[["name", "weekday", "sunday"]]
        .values.tolist(),
        "median_sunday_retention": round(float(busy.retention.median()), 3),
        "stations_wheelchair": {"accessible": int(wc.get(ACCESSIBLE, 0)),
                                "partial": int(wc.get(PARTIAL, 0)),
                                "not_accessible": int(wc.get(NOT_ACCESSIBLE, 0)),
                                "unknown": int(wc.get(UNKNOWN, 0))},
        "accessible_trains_share": round(float((weekday.trips.wheelchair_accessible == "1").mean()), 3),
        "gare_de_lyon_45min": {"any": int(gdl.access45), "pmr": int(gdl.access45_pmr)},
        "median_access45_accessible_stations": {
            "any": float(np.median(access[(st.wheelchair == ACCESSIBLE).to_numpy()])),
            "pmr": float(np.median(access_pmr[(st.wheelchair == ACCESSIBLE).to_numpy()]))},
    }


if __name__ == "__main__":
    main()
