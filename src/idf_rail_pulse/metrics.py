"""Numbers behind the maps: where trains are, how often they stop, and
how much of the network each station can reach."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .csa import Timetable, earliest_arrival


def positions_at(stop_times: pd.DataFrame, stations: pd.DataFrame, t: int,
                 tracks=None) -> pd.DataFrame:
    """Where is every train at time t? Linear interpolation in time between
    two stops. With `tracks`, the train follows the rebuilt track instead of
    a straight line (matters for express trains that skip stations)."""
    st = stop_times.sort_values(["trip_id", "seq"])
    nxt = st.groupby("trip_id").shift(-1)
    seg = st.assign(n_station=nxt.station_id, n_arr=nxt.arr).dropna(subset=["n_station"])
    xy = stations.set_index("station_id")[["lat", "lon"]]

    # dwelling in a station
    dwell = st[(st.arr <= t) & (st.dep >= t)]
    d = xy.loc[dwell.station_id].reset_index(drop=True)
    d["trip_id"] = dwell.trip_id.to_numpy()

    # moving between two stations
    mv = seg[(seg.dep < t) & (seg.n_arr > t)]
    f = ((t - mv.dep) / (mv.n_arr - mv.dep)).to_numpy()
    if tracks is not None:
        pts = [tracks.point_along(a, b, g) for a, b, g in zip(mv.station_id, mv.n_station, f)]
        m = pd.DataFrame(pts if pts else None, columns=["lat", "lon"])
    else:
        a = xy.loc[mv.station_id].to_numpy()
        b = xy.loc[mv.n_station].to_numpy()
        m = pd.DataFrame(a + (b - a) * f[:, None], columns=["lat", "lon"])
    m["trip_id"] = mv.trip_id.to_numpy()
    return pd.concat([d, m], ignore_index=True).drop_duplicates("trip_id")


def trains_running(stop_times: pd.DataFrame, trips: pd.DataFrame, routes: pd.DataFrame,
                   step: int = 60) -> pd.DataFrame:
    """Number of trains in service each minute, split by family (RER, Transilien, TER)."""
    span = stop_times.groupby("trip_id").agg(start=("dep", "min"), end=("arr", "max"))
    fam = trips.set_index("trip_id").route_id.map(routes.set_index("route_id").family)
    span["family"] = fam
    t = np.arange(3 * 3600, 27 * 3600 + 1, step)
    out = {"minute": t // 60}
    for family, g in span.groupby("family"):
        s = np.sort(g.start.to_numpy())
        e = np.sort(g.end.to_numpy())
        out[family] = np.searchsorted(s, t, side="right") - np.searchsorted(e, t, side="left")
    return pd.DataFrame(out)


def departures_per_hour(stop_times: pd.DataFrame) -> pd.DataFrame:
    """station x hour (0-27) table of train departures (last stops excluded)."""
    last = stop_times.groupby("trip_id").seq.transform("max")
    dep = stop_times[stop_times.seq < last]
    hour = (dep.dep // 3600).clip(0, 27)
    return pd.crosstab(dep.station_id, hour).reindex(columns=range(28), fill_value=0)


def sunday_retention(weekday: pd.DataFrame, sunday: pd.DataFrame) -> pd.DataFrame:
    """How much service a station keeps on Sunday, compared with a weekday."""
    w = weekday.sum(axis=1).rename("weekday")
    s = sunday.sum(axis=1).reindex(w.index, fill_value=0).rename("sunday")
    df = pd.concat([w, s], axis=1)
    df["retention"] = df.sunday / df.weekday
    return df


def accessibility(tt: Timetable, t0: int, minutes: int = 45,
                  origins: list[int] | None = None, **csa_kw) -> np.ndarray:
    """For each origin station: how many stations can be reached within
    `minutes`, leaving at t0. Runs one CSA query per station."""
    origins = range(tt.n_stations) if origins is None else origins
    limit = t0 + minutes * 60
    out = np.zeros(tt.n_stations, dtype=np.int32)
    for o in origins:
        out[o] = int((earliest_arrival(tt, o, t0, **csa_kw) <= limit).sum())
    return out
