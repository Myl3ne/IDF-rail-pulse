"""Tests on a tiny hand-made GTFS feed (tests/fixtures/mini_gtfs).

Line A: One - Two - Three - Four (a local train and an express skipping Two
and Three). Line P: Three - Five. A bus that must be ignored.
"""
import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from idf_rail_pulse.csa import Timetable, build_timetable, earliest_arrival
from idf_rail_pulse.gtfs import (ACCESSIBLE, NOT_ACCESSIBLE, Feed, active_services,
                                 load_rail_days, to_seconds)
from idf_rail_pulse.metrics import departures_per_hour, positions_at, sunday_retention, trains_running
from idf_rail_pulse.tracks import Tracks

FEED = Path(__file__).parent / "fixtures" / "mini_gtfs"
WED, SUN = dt.date(2027, 1, 6), dt.date(2027, 1, 10)


@pytest.fixture(scope="module")
def days():
    (wed, sun), _ = load_rail_days(FEED, [WED, SUN])
    return wed, sun


def hhmm(h, m=0):
    return h * 3600 + m * 60


def test_times_after_midnight():
    assert to_seconds(pd.Series(["25:10:00", "08:00:30"])).tolist() == [90600, 28830]


def test_calendar_exceptions():
    feed = Feed(FEED)
    assert "WK" in active_services(feed, WED)
    assert "WK" not in active_services(feed, dt.date(2027, 1, 5))  # removed by calendar_dates
    assert active_services(feed, SUN) == {"SU"}


def test_only_trains_are_kept(days):
    wed, sun = days
    assert set(wed.trips.trip_id) == {"A_local", "A_express", "B_1", "B_2", "A_night"}
    assert set(sun.trips.trip_id) == {"A_sunday"}
    # platforms are lifted to their station
    assert set(wed.stop_times.station_id) == {"S1", "S2", "S3", "S4", "S5"}


def ids(wed):
    return list(wed.stations.station_id)


def test_csa_takes_the_express(days):
    wed, _ = days
    st = ids(wed)
    tt = build_timetable(wed.stop_times, st, wed.transfers)
    ea = earliest_arrival(tt, st.index("S1"), hhmm(8))
    assert ea[st.index("S4")] == hhmm(8, 25)  # express beats local (08:30)
    assert ea[st.index("S3")] == hhmm(8, 20)


def test_csa_respects_change_time(days):
    wed, _ = days
    st = ids(wed)
    tt = build_timetable(wed.stop_times, st, wed.transfers)
    s1, s5 = st.index("S1"), st.index("S5")
    # arrive at Three 08:20, P leaves 08:22: too short with 3 min to change
    assert earliest_arrival(tt, s1, hhmm(8), change=180)[s5] == hhmm(8, 50)
    assert earliest_arrival(tt, s1, hhmm(8), change=60)[s5] == hhmm(8, 40)


def test_csa_unreachable_before_departure(days):
    wed, _ = days
    st = ids(wed)
    tt = build_timetable(wed.stop_times, st, wed.transfers)
    ea = earliest_arrival(tt, st.index("S1"), hhmm(9))
    assert ea[st.index("S4")] == hhmm(25, 10)  # only the night train is left


def test_csa_footpath():
    # 0 -> 1 by train, then walk 1 -> 2 (120 s)
    tt = Timetable(["a", "b", "c"], np.array([0]), np.array([1]), np.array([100]),
                   np.array([200]), np.array([0]), [[], [(2, 120)], []])
    assert earliest_arrival(tt, 0, 0).tolist()[2] == 320


def test_tracks_remove_the_express_chord(days):
    wed, _ = days
    tr = Tracks(wed.stop_times, wed.stations)
    assert ("S1", "S4") in tr.chords
    assert tr.path("S1", "S4") == ["S1", "S2", "S3", "S4"]
    lat, lon = tr.point_along("S1", "S4", 0.5)  # halfway is close to Two/Three, not off-track
    assert 48.81 <= lat <= 48.82


def test_positions(days):
    wed, _ = days
    pos = positions_at(wed.stop_times, wed.stations, hhmm(8, 5)).set_index("trip_id")
    # local train halfway between One (48.80) and Two (48.81)
    assert pos.loc["A_local", "lat"] == pytest.approx(48.805)
    # express is dwelling at One
    assert pos.loc["A_express", "lat"] == pytest.approx(48.80)
    assert "B_1" not in pos.index


def test_trains_running_and_retention(days):
    wed, sun = days
    run = trains_running(wed.stop_times, wed.trips, wed.routes).set_index("minute")
    assert run.loc[8 * 60 + 23].sum() == 3  # local, express, B_1
    ret = sunday_retention(departures_per_hour(wed.stop_times), departures_per_hour(sun.stop_times))
    assert ret.loc["S1", "weekday"] == 3 and ret.loc["S1", "sunday"] == 1


def test_station_wheelchair_flags(days):
    wed, _ = days
    flags = wed.stations.set_index("station_id").wheelchair
    assert flags["S1"] == ACCESSIBLE
    assert flags["S3"] == NOT_ACCESSIBLE


def test_csa_accessible_journeys(days):
    wed, _ = days
    st = ids(wed)
    tt = build_timetable(wed.stop_times, st, wed.transfers)
    station_ok = (wed.stations.wheelchair == ACCESSIBLE).to_numpy()
    acc = wed.trips.set_index("trip_id").wheelchair_accessible == "1"
    trip_ok = acc.reindex(tt.trip_ids).to_numpy()
    ea = earliest_arrival(tt, st.index("S1"), hhmm(8), station_ok=station_ok, trip_ok=trip_ok)
    assert ea[st.index("S4")] == hhmm(8, 30)  # the express is not accessible
    assert ea[st.index("S3")] > hhmm(30)  # cannot get off at Three
    assert ea[st.index("S5")] > hhmm(30)  # so line P is out of reach
