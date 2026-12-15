"""Read the IDFM GTFS feed and keep only the trains (RER, Transilien, TER).

The full feed is large (stop_times.txt is over 1 GB once unzipped), so it is
read straight from the zip, in chunks, keeping only the rows we need.
"""
from __future__ import annotations

import datetime as dt
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

GTFS_URL = (
    "https://data.iledefrance-mobilites.fr/explore/dataset/"
    "offre-horaires-tc-gtfs-idfm/files/a925e164271e4bca93433756d6a340d1/download/"
)

RAIL_ROUTE_TYPE = "2"  # GTFS: 2 = rail (RER, Transilien, TER)
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


class Feed:
    """Tiny wrapper that reads files from a GTFS zip or from a folder."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._zip = zipfile.ZipFile(self.path) if self.path.suffix == ".zip" else None

    def has(self, name: str) -> bool:
        if self._zip:
            return name in self._zip.namelist()
        return (self.path / name).exists()

    def open(self, name: str):
        if self._zip:
            return io.TextIOWrapper(self._zip.open(name), encoding="utf-8-sig")
        return open(self.path / name, encoding="utf-8-sig")

    def read(self, name: str, **kw) -> pd.DataFrame:
        with self.open(name) as fh:
            return pd.read_csv(fh, dtype=str, **kw)


def to_seconds(hms: pd.Series) -> pd.Series:
    """'25:10:00' -> 90600. GTFS times can go past midnight."""
    parts = hms.str.split(":", expand=True).astype(int)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def active_services(feed: Feed, day: dt.date) -> set[str]:
    ds = day.strftime("%Y%m%d")
    services: set[str] = set()
    if feed.has("calendar.txt"):
        cal = feed.read("calendar.txt")
        wd = WEEKDAYS[day.weekday()]
        mask = (cal.start_date <= ds) & (cal.end_date >= ds) & (cal[wd] == "1")
        services |= set(cal.loc[mask, "service_id"])
    if feed.has("calendar_dates.txt"):
        cd = feed.read("calendar_dates.txt")
        cd = cd[cd.date == ds]
        services |= set(cd.loc[cd.exception_type == "1", "service_id"])
        services -= set(cd.loc[cd.exception_type == "2", "service_id"])
    return services


def feed_dates(feed: Feed) -> tuple[dt.date, dt.date]:
    cal = feed.read("calendar.txt")
    f = lambda s: dt.datetime.strptime(s, "%Y%m%d").date()  # noqa: E731
    return f(cal.start_date.min()), f(cal.end_date.max())


def pick_days(feed: Feed, rail_trips: pd.DataFrame) -> tuple[dt.date, dt.date]:
    """Pick a 'typical' Tuesday and Sunday: the ones with the most trains.

    Feeds often start during school holidays, so taking the first Tuesday
    would give a quiet, untypical day.
    """
    start, end = feed_dates(feed)
    best: tuple[int, dt.date] | None = None
    day = start
    while day <= end:
        if day.weekday() == 1:
            n = int(rail_trips.service_id.isin(active_services(feed, day)).sum())
            if best is None or n > best[0]:
                best = (n, day)
        day += dt.timedelta(days=1)
    tuesday = best[1]
    # the Sunday of the same week (before or after, whichever is in the feed)
    sunday = tuesday + dt.timedelta(days=5)
    if sunday > end:
        sunday = tuesday - dt.timedelta(days=2)
    return tuesday, sunday


@dataclass
class RailDay:
    """Every train running on one day, at station level."""

    day: dt.date
    stations: pd.DataFrame  # station_id, name, lat, lon
    routes: pd.DataFrame  # route_id, line, color, family
    trips: pd.DataFrame  # trip_id, route_id, headsign
    stop_times: pd.DataFrame  # trip_id, seq, station_id, arr, dep (seconds)
    transfers: pd.DataFrame  # from_station, to_station, seconds


def rail_routes(feed: Feed) -> pd.DataFrame:
    r = feed.read("routes.txt")
    r = r[r.route_type == RAIL_ROUTE_TYPE].copy()
    r["line"] = r.route_short_name.fillna(r.route_long_name)
    r["color"] = "#" + r.route_color.fillna("888888")
    r["family"] = "Transilien"
    r.loc[r.line.isin(list("ABCDE")), "family"] = "RER"
    r.loc[r.line.str.startswith("TER"), "family"] = "TER"
    return r[["route_id", "line", "route_long_name", "color", "family"]]


def load_rail_days(feed_path: str | Path, days: list[dt.date] | None = None,
                   chunksize: int = 2_000_000) -> tuple[list[RailDay], pd.DataFrame]:
    """Load the trains for a few days in one pass over stop_times.txt."""
    feed = Feed(feed_path)
    routes = rail_routes(feed)
    trips = feed.read("trips.txt")
    if "wheelchair_accessible" not in trips:
        trips["wheelchair_accessible"] = "0"
    trips["wheelchair_accessible"] = trips.wheelchair_accessible.fillna("0")
    trips = trips[trips.route_id.isin(routes.route_id)]
    if days is None:
        days = list(pick_days(feed, trips))

    per_day = {d: trips[trips.service_id.isin(active_services(feed, d))] for d in days}
    wanted = set().union(*(set(t.trip_id) for t in per_day.values()))

    # stop_times: chunked, keep only rail trips of the chosen days
    keep = []
    with feed.open("stop_times.txt") as fh:
        for chunk in pd.read_csv(fh, dtype=str, chunksize=chunksize,
                                 usecols=["trip_id", "arrival_time", "departure_time",
                                          "stop_id", "stop_sequence"]):
            keep.append(chunk[chunk.trip_id.isin(wanted)])
    st = pd.concat(keep, ignore_index=True)

    stops = feed.read("stops.txt")
    for col in ("wheelchair_boarding", "parent_station"):
        if col not in stops:
            stops[col] = None
    parent = stops.set_index("stop_id").parent_station
    st["station_id"] = st.stop_id.map(parent).fillna(st.stop_id)
    st["arr"] = to_seconds(st.arrival_time)
    st["dep"] = to_seconds(st.departure_time)
    st["seq"] = st.stop_sequence.astype(int)
    wheelchair = station_wheelchair(st, stops)
    st = st.sort_values(["trip_id", "seq"])[["trip_id", "seq", "station_id", "arr", "dep"]]

    used = set(st.station_id)
    stations = stops[stops.stop_id.isin(used)].rename(
        columns={"stop_id": "station_id", "stop_name": "name", "stop_lat": "lat", "stop_lon": "lon"})
    stations = stations[["station_id", "name", "lat", "lon"]].copy()
    stations[["lat", "lon"]] = stations[["lat", "lon"]].astype(float)
    stations["wheelchair"] = stations.station_id.map(wheelchair).fillna(UNKNOWN).astype(int)
    stations = stations.reset_index(drop=True)

    transfers = station_transfers(feed, parent, used)

    out = []
    for d in days:
        t = per_day[d]
        out.append(RailDay(
            day=d,
            stations=stations,
            routes=routes,
            trips=t[["trip_id", "route_id", "trip_headsign", "wheelchair_accessible"]]
            .reset_index(drop=True),
            stop_times=st[st.trip_id.isin(set(t.trip_id))].reset_index(drop=True),
            transfers=transfers,
        ))
    return out, routes


# Station accessibility for wheelchair users (PMR, "personnes à mobilité réduite")
UNKNOWN, ACCESSIBLE, NOT_ACCESSIBLE, PARTIAL = 0, 1, 2, 3


def station_wheelchair(st: pd.DataFrame, stops: pd.DataFrame) -> pd.Series:
    """Combine the GTFS wheelchair_boarding of the rail platforms actually used
    by trains: all platforms accessible -> ACCESSIBLE, none -> NOT_ACCESSIBLE,
    a mix -> PARTIAL (some lines or directions only)."""
    used = st[["station_id", "stop_id"]].drop_duplicates()
    wb = used.stop_id.map(stops.set_index("stop_id").wheelchair_boarding).fillna("0")
    used = used.assign(wb=wb)

    def combine(values: pd.Series) -> int:
        v = set(values)
        if v == {"1"}:
            return ACCESSIBLE
        if "1" in v:
            return PARTIAL
        if "2" in v:
            return NOT_ACCESSIBLE
        return UNKNOWN

    return used.groupby("station_id").wb.agg(combine)


def station_transfers(feed: Feed, parent: pd.Series, used: set[str]) -> pd.DataFrame:
    """Walking links between different rail stations (e.g. Haussmann St-Lazare
    and Saint-Lazare), lifted from stop level to station level."""
    cols = ["from_station", "to_station", "seconds"]
    if not feed.has("transfers.txt"):
        return pd.DataFrame(columns=cols)
    tr = feed.read("transfers.txt")
    tr["from_station"] = tr.from_stop_id.map(parent).fillna(tr.from_stop_id)
    tr["to_station"] = tr.to_stop_id.map(parent).fillna(tr.to_stop_id)
    tr = tr[tr.from_station.isin(used) & tr.to_station.isin(used)
            & (tr.from_station != tr.to_station)]
    tr["seconds"] = pd.to_numeric(tr.min_transfer_time, errors="coerce").fillna(300).astype(int)
    return tr.groupby(["from_station", "to_station"], as_index=False).seconds.min()[cols]
