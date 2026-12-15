"""Rebuild the shape of the tracks from the timetable alone.

Express trains skip stations, so "consecutive stops" include long chords
(Paris Nord -> Creil without stopping). Drawn as is, they cut straight
across the map. Here an edge is called a *chord* when the other edges
already offer a path between its two ends that is barely longer
(detour <= DETOUR x straight distance). Chords are removed, and every
train hop is then routed along the remaining "track" edges.
"""
from __future__ import annotations

import heapq
import math
from collections import defaultdict

import pandas as pd

DETOUR = 1.35


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(a))


class Tracks:
    def __init__(self, stop_times: pd.DataFrame, stations: pd.DataFrame, detour: float = DETOUR):
        self.xy = {r.station_id: (r.lat, r.lon) for r in stations.itertuples()}
        st = stop_times.sort_values(["trip_id", "seq"])
        nxt = st.groupby("trip_id").shift(-1)
        pairs = pd.DataFrame({"a": st.station_id, "b": nxt.station_id}).dropna()
        edges = {tuple(sorted(p)) for p in zip(pairs.a, pairs.b) if p[0] != p[1]}
        self.length = {e: self._dist(*e) for e in edges}

        # Try to remove the longest edges first: chords are long by nature.
        self.adj: dict[str, dict[str, float]] = defaultdict(dict)
        for (a, b), d in self.length.items():
            self.adj[a][b] = d
            self.adj[b][a] = d
        self.chords: set[tuple[str, str]] = set()
        for (a, b), d in sorted(self.length.items(), key=lambda kv: -kv[1]):
            del self.adj[a][b], self.adj[b][a]
            alt = self._shortest(a, b, limit=d * detour)
            if alt is not None:
                self.chords.add((a, b))
            else:
                self.adj[a][b] = d
                self.adj[b][a] = d
        self._cache: dict[tuple[str, str], list[str]] = {}

    def _dist(self, a, b) -> float:
        return haversine_km(*self.xy[a], *self.xy[b])

    def _shortest(self, src, dst, limit=math.inf):
        """Dijkstra, returning the path (list of stations) or None."""
        dist, prev = {src: 0.0}, {}
        heap = [(0.0, src)]
        while heap:
            d, u = heapq.heappop(heap)
            if u == dst:
                path = [u]
                while u in prev:
                    u = prev[u]
                    path.append(u)
                return path[::-1]
            if d > dist.get(u, math.inf) or d > limit:
                continue
            for v, w in self.adj[u].items():
                nd = d + w
                if nd < dist.get(v, math.inf) and nd <= limit:
                    dist[v], prev[v] = nd, u
                    heapq.heappush(heap, (nd, v))
        return None

    def edges(self) -> list[tuple[str, str]]:
        return [e for e in self.length if e not in self.chords]

    def path(self, a: str, b: str) -> list[str]:
        """Stations a train passes through between two consecutive stops."""
        if (a, b) not in self._cache:
            p = self._shortest(a, b) if a != b else [a]
            self._cache[(a, b)] = p or [a, b]
        return self._cache[(a, b)]

    def point_along(self, a: str, b: str, f: float) -> tuple[float, float]:
        """(lat, lon) of a train that has done a fraction f of the hop a -> b."""
        path = self.path(a, b)
        if len(path) == 2:
            (la, lo), (lb, lob) = self.xy[a], self.xy[b]
            return la + (lb - la) * f, lo + (lob - lo) * f
        legs = [self._dist(u, v) for u, v in zip(path, path[1:])]
        target = f * sum(legs)
        for (u, v), d in zip(zip(path, path[1:]), legs):
            if target <= d or v == path[-1]:
                g = target / d if d else 0.0
                (la, lo), (lb, lob) = self.xy[u], self.xy[v]
                return la + (lb - la) * g, lo + (lob - lo) * g
            target -= d
        return self.xy[b]
