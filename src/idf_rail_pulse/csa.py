"""Connection Scan Algorithm (CSA) for earliest arrival times.

A timetable is turned into a flat list of "connections": one train going
from station A (departing at t1) to the next station B (arriving at t2).
Sorted by departure time, a single scan over that list answers
"when is the earliest I can be at every station if I leave X at time T?".

Reference: Dibbelt, Pajor, Strasser, Wagner, "Connection Scan Algorithm",
Journal of Experimental Algorithmics 23 (2018). https://arxiv.org/abs/1703.05997

Simplifications (documented in the README):
- a fixed minimum change time when switching trains at the same station;
- walking links only from the feed's transfers.txt, one hop at a time.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

INF = np.iinfo(np.int32).max
DEFAULT_CHANGE = 180  # seconds to change train in the same station


@dataclass
class Timetable:
    station_ids: list[str]
    dep_station: np.ndarray
    arr_station: np.ndarray
    dep_time: np.ndarray
    arr_time: np.ndarray
    trip: np.ndarray
    footpaths: list[list[tuple[int, int]]]  # per station: (other station, seconds)
    trip_ids: np.ndarray | None = None  # trip code -> GTFS trip_id

    @property
    def n_stations(self) -> int:
        return len(self.station_ids)


def build_timetable(stop_times: pd.DataFrame, station_ids: list[str],
                    transfers: pd.DataFrame | None = None) -> Timetable:
    idx = {s: i for i, s in enumerate(station_ids)}
    st = stop_times.sort_values(["trip_id", "seq"])
    nxt = st.groupby("trip_id").shift(-1)
    ok = nxt.station_id.notna()
    a, b = st[ok], nxt[ok]
    trip_codes, trip_ids = pd.factorize(a.trip_id)
    conn = pd.DataFrame({
        "ds": a.station_id.map(idx).to_numpy(),
        "as": b.station_id.map(idx).to_numpy(),
        "dt": a.dep.to_numpy(),
        "at": b.arr.to_numpy(),
        "trip": trip_codes,
    }).sort_values(["dt", "at"], kind="stable")

    foot: list[list[tuple[int, int]]] = [[] for _ in station_ids]
    if transfers is not None:
        for f, t, s in transfers[["from_station", "to_station", "seconds"]].itertuples(index=False):
            if f in idx and t in idx:
                foot[idx[f]].append((idx[t], int(s)))

    return Timetable(station_ids,
                     conn["ds"].to_numpy(np.int32), conn["as"].to_numpy(np.int32),
                     conn["dt"].to_numpy(np.int32), conn["at"].to_numpy(np.int32),
                     conn["trip"].to_numpy(np.int32), foot, np.asarray(trip_ids))


def earliest_arrival(tt: Timetable, origin: int, t0: int,
                     change: int = DEFAULT_CHANGE,
                     station_ok: np.ndarray | None = None,
                     trip_ok: np.ndarray | None = None) -> np.ndarray:
    """Earliest arrival time (seconds since midnight) at every station.

    `ready[s]` is when we can board a train at s: arrival time plus the
    change buffer (no buffer at the origin, where we are already waiting).

    Accessible (PMR) journeys: pass `station_ok` (stations where a wheelchair
    user can get on and off) and `trip_ok` (accessible trains, indexed like
    `tt.trip_ids`). A train still passes through other stations, it just
    cannot be boarded or left there. Walking links are skipped, since the
    feed does not say whether they are step-free.
    """
    pmr = station_ok is not None or trip_ok is not None
    if pmr:
        station_ok = np.ones(tt.n_stations, bool) if station_ok is None else station_ok
        if not station_ok[origin]:
            ea = np.full(tt.n_stations, INF, dtype=np.int64)
            ea[origin] = t0
            return ea
    ea = np.full(tt.n_stations, INF, dtype=np.int64)
    ready = np.full(tt.n_stations, INF, dtype=np.int64)
    ea[origin] = t0
    ready[origin] = t0
    for o, s in ([] if pmr else tt.footpaths[origin]):
        ea[o] = min(ea[o], t0 + s)
        ready[o] = min(ready[o], t0 + s)

    n_trips = int(tt.trip.max()) + 1 if len(tt.trip) else 0
    on_board = np.zeros(n_trips, dtype=bool)
    start = int(np.searchsorted(tt.dep_time, t0))

    ds, as_, dt_, at, tr = tt.dep_station, tt.arr_station, tt.dep_time, tt.arr_time, tt.trip
    for i in range(start, len(dt_)):
        c_trip = tr[i]
        if trip_ok is not None and not trip_ok[c_trip]:
            continue
        if on_board[c_trip] or ready[ds[i]] <= dt_[i]:
            on_board[c_trip] = True
            b, t = as_[i], int(at[i])
            if pmr and not station_ok[b]:
                continue  # the train goes through, but you cannot get off here
            if t < ea[b]:
                ea[b] = t
                ready[b] = min(ready[b], t + change)
                for o, s in ([] if pmr else tt.footpaths[b]):
                    if t + s < ea[o]:
                        ea[o] = t + s
                        ready[o] = min(ready[o], t + s + change)
    return ea


def reachable_within(tt: Timetable, origin: int, t0: int, minutes: int, **kw) -> int:
    ea = earliest_arrival(tt, origin, t0, **kw)
    return int((ea <= t0 + minutes * 60).sum())
