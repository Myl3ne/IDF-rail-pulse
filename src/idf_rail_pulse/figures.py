"""Static figures for the README (PNG + one animated GIF)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402

from .csa import earliest_arrival  # noqa: E402
from .metrics import positions_at  # noqa: E402
from .towns import TOWNS  # noqa: E402

# Palette of the Île-de-France Mobilités network maps: white paper, light
# grey areas, slate frame, sky blue for accessibility (PMR).
BG = "#ffffff"
FG = "#1f262f"
MUTED = "#46505b"
GREY = "#e9e9e9"
MAP_BG = "#ffffff"  # white, like the paper of the IDFM plans
NAVIGO_BLUE = "#69b7e8"  # IDFM light blue (Navigo, accessibility on the plans)
COPYRIGHT = "© Mylène 12/15/2026"


def add_copyright(fig, color=None):
    fig.text(0.995, 0.008, COPYRIGHT, ha="right", va="bottom", fontsize=8,
             color=color or MUTED, alpha=0.9)
TRACK = "#c9ccd1"
PMR_BLUE = "#69b7e8"
FAMILY_COLORS = {"RER": "#46505b", "Transilien": "#8d97a3", "TER": "#cdd2d8"}
WHEELCHAIR_COLORS = {0: "#c9ccd1", 1: PMR_BLUE, 2: "#46505b", 3: "#b9dff5"}
WHEELCHAIR_LABELS = {1: "accessible", 3: "partly accessible", 2: "not accessible",
                     0: "not confirmed in the open data"}


def _cmap(name, lo=0.0, hi=1.0):
    from matplotlib.colors import LinearSegmentedColormap
    base = plt.get_cmap(name)
    return LinearSegmentedColormap.from_list(f"{name}_cut", base(np.linspace(lo, hi, 256)))
BOUNDS = dict(lon=(1.45, 3.35), lat=(48.25, 49.30))  # Île-de-France, roughly


def _style(ax, title=None):
    ax.set_facecolor(MAP_BG)
    ax.set_xlim(*BOUNDS["lon"])
    ax.set_ylim(*BOUNDS["lat"])
    ax.set_aspect(1 / np.cos(np.radians(48.8)))
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    if title:
        ax.set_title(title, color=FG, fontsize=13, loc="left", pad=8)


def draw_towns(ax, stations, max_rank=2, fontsize=8.5):
    """Town names in slate with a white halo, like the IDFM plans,
    and PARIS as a big faded watermark under the lines."""
    import matplotlib.patheffects as pe

    xy = {r.name: (r.lon, r.lat) for r in stations.itertuples()}
    halo = [pe.withStroke(linewidth=3, foreground="white")]
    for label, anchor, rank in TOWNS:
        if anchor not in xy or rank > max_rank:
            continue
        lon, lat = xy[anchor]
        if label == "PARIS":
            ax.text(lon, lat, "PARIS", fontsize=fontsize * 4, fontweight="bold", color=MUTED,
                    alpha=0.13, ha="center", va="center", zorder=0.5)
            continue
        (x0, x1), (y0, y1) = BOUNDS["lon"], BOUNDS["lat"]
        if not (x0 <= lon <= x1 and y0 <= lat <= y1):
            continue
        # keep the name inside the frame: flip to the left near the right edge,
        # below the station near the top
        text = label.upper() if rank == 1 else label
        width = len(text) * 0.0105 * fontsize / 8.5 * (1.15 if rank == 1 else 1)
        left = lon + 0.012 + width > x1
        top = lat > y1 - 0.04
        ax.text(lon - 0.012 if left else lon + 0.012, lat - 0.012 if top else lat + 0.008, text,
                ha="right" if left else "left", va="top" if top else "baseline",
                fontsize=fontsize + (0.5 if rank == 1 else 0), color=MUTED,
                fontweight="bold" if rank == 1 else "normal", zorder=6, path_effects=halo,
                clip_on=True)


def network_segments(day, tracks) -> pd.DataFrame:
    """Track edges (chords removed), with the colour of a line that uses them."""
    st = day.stop_times.sort_values(["trip_id", "seq"])
    color_of = day.trips.set_index("trip_id").route_id.map(day.routes.set_index("route_id").color)
    edge_color = {}
    nxt = st.groupby("trip_id").shift(-1)
    for trip, a, b in zip(st.trip_id, st.station_id, nxt.station_id):
        if isinstance(b, str):
            p = tracks.path(a, b)
            for u, v in zip(p, p[1:]):
                edge_color.setdefault(tuple(sorted((u, v))), color_of[trip])
    rows = []
    for a, b in tracks.edges():
        (ay, ax), (by, bx) = tracks.xy[a], tracks.xy[b]
        rows.append((a, b, ax, ay, bx, by, edge_color.get((a, b), "#555555")))
    return pd.DataFrame(rows, columns=["a", "b", "ax", "ay", "bx", "by", "color"])


def _draw_network(ax, seg, color=None, alpha=0.35, lw=0.8):
    lines = np.stack([seg[["ax", "ay"]].to_numpy(), seg[["bx", "by"]].to_numpy()], axis=1)
    ax.add_collection(LineCollection(lines, colors=color or seg.color.tolist(),
                                     linewidths=lw, alpha=alpha, zorder=1))


def _clock(sec: int) -> str:
    sec %= 24 * 3600
    return f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}"


def fig_pulse(running: pd.DataFrame, out: Path, weekday, sunday):
    fig, ax = plt.subplots(figsize=(11, 4.6), facecolor=BG)
    ax.set_facecolor(BG)
    h = running.minute / 60
    fams = [f for f in ("RER", "Transilien", "TER") if f in running]
    ax.stackplot(h, *[running[f] for f in fams], labels=fams,
                 colors=[FAMILY_COLORS[f] for f in fams], alpha=1)
    sun = sum(running[f + "_sunday"] for f in fams if f + "_sunday" in running)
    ax.plot(h, sun, color="#e2231a", lw=1.6, ls="--", label=f"All trains, Sunday {sunday.day:%d %b}")
    ax.set_xlim(4, 26)
    ax.set_xticks(range(4, 27, 2), [f"{x % 24:02d}h" for x in range(4, 27, 2)], color=MUTED)
    ax.tick_params(colors=MUTED)
    ax.set_ylabel("trains running at the same time", color=MUTED)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(TRACK)
    ax.grid(axis="y", color=GREY, lw=0.6)
    ax.legend(frameon=False, labelcolor=FG, loc="upper left", ncols=4)
    ax.set_title(f"The daily pulse of Île-de-France trains, Tuesday {weekday.day:%d %b %Y}",
                 color=FG, loc="left", fontsize=13)
    fig.tight_layout()
    add_copyright(fig)
    fig.savefig(out / "pulse.png", dpi=150, facecolor=BG)
    plt.close(fig)


def _trains_scatter(ax, day, t, colors, tracks=None):
    pos = positions_at(day.stop_times, day.stations, t, tracks)
    c = pos.trip_id.map(colors)
    ax.scatter(pos.lon, pos.lat, s=12, c=c.tolist(), zorder=3, edgecolors="white", linewidths=0.4)
    return len(pos)


def trip_colors(day) -> pd.Series:
    return day.trips.set_index("trip_id").route_id.map(day.routes.set_index("route_id").color)


def fig_snapshots(weekday, seg, tracks, out: Path):
    colors = trip_colors(weekday)
    fig, axes = plt.subplots(1, 2, figsize=(13, 6.4), facecolor=BG)
    for ax, t in zip(axes, (8 * 3600 + 15 * 60, 22 * 3600 + 30 * 60)):
        _draw_network(ax, seg, color=TRACK, alpha=1, lw=0.7)
        n = _trains_scatter(ax, weekday, t, colors, tracks)
        _style(ax, f"{_clock(t)}  ·  {n} trains")
        draw_towns(ax, weekday.stations)
    fig.suptitle("Same network, two moments of a weekday", color=FG, x=0.02, ha="left", fontsize=14)
    fig.tight_layout()
    add_copyright(fig)
    fig.savefig(out / "snapshots.png", dpi=150, facecolor=BG)
    plt.close(fig)


def fig_isochrone(weekday, seg, tt, out: Path, origin_name="Châtelet - Les Halles"):
    st = weekday.stations.reset_index(drop=True)
    o = int(st.index[st.name == origin_name][0])
    t0 = 8 * 3600
    ea = earliest_arrival(tt, o, t0)
    mins = np.where(ea < 10**8, (ea - t0) / 60, np.nan)
    fig, ax = plt.subplots(figsize=(8.5, 7), facecolor=BG)
    _draw_network(ax, seg, color=TRACK, alpha=1, lw=0.7)
    sc = ax.scatter(st.lon, st.lat, c=mins, cmap=_cmap("magma_r", 0.1, 0.95), vmin=0, vmax=120, s=16,
                    zorder=3, edgecolors="white", linewidths=0.3)
    ax.scatter(st.lon[o], st.lat[o], s=120, facecolors="none", edgecolors=FG, zorder=4)
    _style(ax, f"Leaving {origin_name} at 08:00: minutes to each station")
    draw_towns(ax, weekday.stations)
    cb = fig.colorbar(sc, ax=ax, shrink=0.6, pad=0.01)
    cb.ax.tick_params(colors=MUTED)
    cb.outline.set_visible(False)
    fig.tight_layout()
    add_copyright(fig)
    fig.savefig(out / "isochrone_chatelet.png", dpi=150, facecolor=BG)
    plt.close(fig)


def fig_access(weekday, seg, access, out: Path):
    st = weekday.stations
    fig, ax = plt.subplots(figsize=(8.5, 7), facecolor=BG)
    _draw_network(ax, seg, color=TRACK, alpha=1, lw=0.7)
    order = np.argsort(access)
    sc = ax.scatter(st.lon.to_numpy()[order], st.lat.to_numpy()[order], c=access[order],
                    cmap=_cmap("viridis", 0.0, 0.9), s=14 + access[order] / 6, zorder=3,
                    edgecolors="white", linewidths=0.3)
    _style(ax, "How many stations can you reach in 45 min (leaving at 08:00)?")
    draw_towns(ax, weekday.stations)
    cb = fig.colorbar(sc, ax=ax, shrink=0.6, pad=0.01)
    cb.ax.tick_params(colors=MUTED)
    cb.outline.set_visible(False)
    fig.tight_layout()
    add_copyright(fig)
    fig.savefig(out / "access45.png", dpi=150, facecolor=BG)
    plt.close(fig)


def fig_retention(weekday, seg, retention, out: Path):
    st = weekday.stations.set_index("station_id").join(retention)
    st = st[st.weekday > 0]
    fig, ax = plt.subplots(figsize=(8.5, 7), facecolor=BG)
    _draw_network(ax, seg, color=TRACK, alpha=1, lw=0.7)
    sc = ax.scatter(st.lon, st.lat, c=st.retention.clip(0, 1.2), cmap="RdYlBu", vmin=0.2,
                    vmax=1.2, s=8 + np.sqrt(st.weekday) * 2, zorder=3, edgecolors=MUTED,
                    linewidths=0.3)
    _style(ax, "Sunday trains as a share of weekday trains")
    draw_towns(ax, weekday.stations)
    cb = fig.colorbar(sc, ax=ax, shrink=0.6, pad=0.01)
    cb.ax.tick_params(colors=MUTED)
    cb.outline.set_visible(False)
    fig.tight_layout()
    add_copyright(fig)
    fig.savefig(out / "sunday_retention.png", dpi=150, facecolor=BG)
    plt.close(fig)


def gif_day(weekday, seg, tracks, out: Path, start=4 * 3600 + 30 * 60, end=25 * 3600 + 30 * 60,
            step=600):
    """Same look as the web map: official line colours on light grey, white
    stations, trains as coloured dots with a white ring and a dark outline."""
    from matplotlib.animation import FuncAnimation, PillowWriter

    colors = trip_colors(weekday)
    paper = MAP_BG
    fig, ax = plt.subplots(figsize=(6.4, 5.4), facecolor=paper, dpi=90)
    _style(ax)
    ax.set_facecolor(paper)
    _draw_network(ax, seg, alpha=0.9, lw=1.6)
    st = weekday.stations
    ax.scatter(st.lon, st.lat, s=5, c="white", edgecolors=MUTED, linewidths=0.4, zorder=2)
    draw_towns(ax, st, fontsize=8)
    halo = ax.scatter([], [], s=44, c="white", edgecolors=FG, linewidths=0.6, zorder=3)
    scat = ax.scatter([], [], s=16, linewidths=0, zorder=4)
    label = ax.text(0.02, 0.97, "", transform=ax.transAxes, color=MUTED, fontsize=22,
                    fontweight="bold", va="top", zorder=5)
    sub = ax.text(0.02, 0.87, "", transform=ax.transAxes, color=MUTED, fontsize=9, va="top", zorder=5,
                  bbox=dict(facecolor=paper, edgecolor="none", pad=2, alpha=0.9))
    label.set_bbox(dict(facecolor=paper, edgecolor="none", pad=2, alpha=0.9))
    fig.tight_layout()

    def frame(t):
        pos = positions_at(weekday.stop_times, weekday.stations, t, tracks)
        xy = pos[["lon", "lat"]].to_numpy()
        halo.set_offsets(xy)
        scat.set_offsets(xy)
        scat.set_color(pos.trip_id.map(colors).tolist())
        label.set_text(_clock(t))
        sub.set_text(f"{len(pos)} trains  ·  IDFM timetable, {weekday.day:%a %d %b %Y}")
        return halo, scat, label, sub

    add_copyright(fig)
    anim = FuncAnimation(fig, frame, frames=range(start, end, step), blit=True)
    anim.save(out / "a_day_of_trains.gif", writer=PillowWriter(fps=8))
    plt.close(fig)


def fig_pmr(weekday, seg, tt, pmr, out: Path, origin_name="Gare de Lyon",
            change_pmr=300):
    """Left: accessibility of each station. Right: 45 min from Gare de Lyon,
    for everyone versus for a wheelchair user."""
    st = weekday.stations.reset_index(drop=True)
    o = int(st.index[st.name == origin_name][0])
    t0, limit = 8 * 3600, 8 * 3600 + 45 * 60
    any_ = earliest_arrival(tt, o, t0) <= limit
    wheel = earliest_arrival(tt, o, t0, change=change_pmr, **pmr) <= limit

    fig, axes = plt.subplots(1, 2, figsize=(13, 6.4), facecolor=BG)
    ax = axes[0]
    _draw_network(ax, seg, color=TRACK, alpha=1, lw=0.7)
    for code in (0, 2, 3, 1):
        m = st.wheelchair == code
        if not m.any():
            continue
        ax.scatter(st.lon[m], st.lat[m], s=16, c=WHEELCHAIR_COLORS[code], zorder=3,
                   edgecolors=MUTED, linewidths=0.3, label=f"{WHEELCHAIR_LABELS[code]} ({m.sum()})")
    ax.legend(frameon=False, loc="lower left", labelcolor=FG, fontsize=9)
    _style(ax, "Rail stations for wheelchair users")
    draw_towns(ax, weekday.stations)

    ax = axes[1]
    _draw_network(ax, seg, color=TRACK, alpha=1, lw=0.7)
    ax.scatter(st.lon[~any_], st.lat[~any_], s=8, c=GREY, zorder=2)
    only = any_ & ~wheel
    ax.scatter(st.lon[only], st.lat[only], s=16, c="#46505b", zorder=3,
               label=f"only without a wheelchair ({only.sum()})")
    ax.scatter(st.lon[wheel], st.lat[wheel], s=20, c=PMR_BLUE, zorder=4, edgecolors=MUTED,
               linewidths=0.3, label=f"also in a wheelchair ({wheel.sum()})")
    ax.scatter(st.lon[o], st.lat[o], s=120, facecolors="none", edgecolors=FG, zorder=5)
    ax.legend(frameon=False, loc="lower left", labelcolor=FG, fontsize=9)
    _style(ax, f"Reachable in 45 min from {origin_name} at 08:00")
    draw_towns(ax, weekday.stations)
    fig.tight_layout()
    add_copyright(fig)
    fig.savefig(out / "pmr.png", dpi=150, facecolor=BG)
    plt.close(fig)


def fig_preview(weekday, seg, tracks, out: Path, t=8 * 3600 + 15 * 60):
    """1200 x 630 image for link previews (LinkedIn, Open Graph)."""
    colors = trip_colors(weekday)
    paper = MAP_BG
    fig = plt.figure(figsize=(12, 6.3), dpi=100, facecolor=paper)
    ax = fig.add_axes([0.36, 0.0, 0.64, 1.0])
    _style(ax)
    ax.set_facecolor(paper)
    _draw_network(ax, seg, alpha=0.9, lw=1.6)
    st = weekday.stations
    ax.scatter(st.lon, st.lat, s=6, c="white", edgecolors=MUTED, linewidths=0.4, zorder=2)
    draw_towns(ax, st, fontsize=8)
    pos = positions_at(weekday.stop_times, weekday.stations, t, tracks)
    ax.scatter(pos.lon, pos.lat, s=50, c="white", edgecolors=FG, linewidths=0.6, zorder=3)
    ax.scatter(pos.lon, pos.lat, s=18, c=pos.trip_id.map(colors).tolist(), linewidths=0, zorder=4)
    fig.patches.append(plt.Rectangle((0, 0), 0.36, 1, transform=fig.transFigure, color=NAVIGO_BLUE,
                                     zorder=0))
    fig.text(0.03, 0.80, "Île-de-France\nrail pulse", color="white", fontsize=34, fontweight="bold",
             va="top", linespacing=1.1)
    fig.text(0.03, 0.50, f"{len(weekday.trips):,} trains, 471 stations,\none day replayed from the\n"
             "official IDFM timetable", color=FG, fontsize=15, va="top", linespacing=1.4)
    fig.text(0.03, 0.12, f"{_clock(t)}  ·  {len(pos)} trains running", color=FG, fontsize=15,
             fontweight="bold")
    add_copyright(fig)
    fig.savefig(out / "preview.png", dpi=100, facecolor=paper)
    plt.close(fig)


def make_all(weekday, sunday, tracks, tt, access, retention, running, out: Path, pmr=None):
    out.mkdir(parents=True, exist_ok=True)
    seg = network_segments(weekday, tracks)
    fig_pulse(running, out, weekday, sunday)
    fig_snapshots(weekday, seg, tracks, out)
    fig_isochrone(weekday, seg, tt, out)
    fig_access(weekday, seg, access, out)
    fig_retention(weekday, seg, retention, out)
    if pmr is not None:
        fig_pmr(weekday, seg, tt, pmr, out)
    fig_preview(weekday, seg, tracks, out)
    gif_day(weekday, seg, tracks, out)
