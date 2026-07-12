"""
The figure the thesis rests on.

Two panels, one shared hour-of-day axis:

    top    — calls per hour. Delhi's demand swings 10.9x between 04:00 and 22:00.
    bottom — median delay from call received to unit dispatched. Dead flat.

If calls were waiting for a free vehicle, the bottom panel would trace the top one.
It does not move. That is the whole argument, and it is why the delay cannot be
queueing: it is the fixed cost of a human processing the call.

Deliberately NOT a dual-axis chart. Two measures on two y-scales invites the reader to
compare the wiggles of two arbitrarily-scaled curves, and any correlation they think
they see is an artifact of how the axes were stretched. Two panels sharing an x-axis
make the same comparison honestly: the eye tracks shape against shape, and the flatness
speaks for itself.

    python make_bottleneck_figure.py     ->  figures/the_bottleneck.png
"""
from __future__ import annotations

import json
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import FuncFormatter

import config as C

CAL = C.ROOT / "training-kit" / "build" / "calibration.json"

# Validated against scripts/validate_palette.js — all four checks pass,
# worst adjacent CVD dE 96.7 (target >= 12).
BLUE, ORANGE = "#2a78d6", "#eb6834"
INK, INK_2, MUTED = "#0b0b0b", "#52514e", "#898781"
GRID, SURFACE = "#e1e0d9", "#fcfcfb"


def main() -> None:
    if not CAL.exists():
        sys.exit(f"Run training-kit/calibrate.py first — {CAL} not found.")
    cal = json.loads(CAL.read_text(encoding="utf-8"))
    qd = cal["queueing"]

    if "by_hour_median_min" not in qd:
        sys.exit("calibration.json has no by_hour data — re-run training-kit/calibrate.py.")

    hours = sorted(int(h) for h in qd["by_hour_calls"])
    calls = np.array([qd["by_hour_calls"][str(h)] for h in hours], dtype=float)
    delay = np.array([qd["by_hour_median_min"][str(h)] for h in hours], dtype=float)
    r = qd.get("corr_volume_vs_delay", float("nan"))
    swing = calls.max() / calls.min()
    n = qd["n_rows"]

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Segoe UI", "DejaVu Sans"],
        "axes.spines.top": False, "axes.spines.right": False,
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE,
    })

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(10, 7.4), sharex=True,
        gridspec_kw={"height_ratios": [1, 1], "hspace": 0.22})

    # ---------------------------------------------------------------- top: demand
    ax1.fill_between(hours, calls, color=BLUE, alpha=0.13, zorder=1)
    ax1.plot(hours, calls, color=BLUE, lw=2, zorder=3,
             solid_capstyle="round", clip_on=False)

    peak, trough = int(np.argmax(calls)), int(np.argmin(calls))
    for idx in (peak, trough):
        ax1.plot(hours[idx], calls[idx], "o", ms=8, color=BLUE,
                 mec=SURFACE, mew=2, zorder=4, clip_on=False)
    ax1.annotate(f"{int(calls[peak]):,} calls",
                 (hours[peak], calls[peak]), textcoords="offset points",
                 xytext=(-6, 12), ha="right", fontsize=11, color=INK, fontweight="600")
    ax1.annotate(f"{int(calls[trough]):,}",
                 (hours[trough], calls[trough]), textcoords="offset points",
                 xytext=(0, -20), ha="center", fontsize=11, color=INK, fontweight="600")

    ax1.set_ylabel("Calls received", fontsize=11.5, color=INK_2, labelpad=10)
    ax1.set_ylim(0, calls.max() * 1.22)
    ax1.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{int(v):,}"))
    ax1.set_title(f"Demand swings {swing:.1f}× across the day",
                  fontsize=13, color=INK, fontweight="600", loc="left", pad=14)

    # ---------------------------------------------------------------- bottom: delay
    ax2.plot(hours, delay, color=ORANGE, lw=2, zorder=3,
             solid_capstyle="round", clip_on=False)
    ax2.plot(hours, delay, "o", ms=5, color=ORANGE, mec=SURFACE, mew=1.5,
             zorder=4, clip_on=False)

    med = float(np.median(delay))
    ax2.axhline(med, color=MUTED, lw=1, ls=(0, (4, 4)), zorder=2)
    ax2.annotate(f"flat at ~{med:.1f} min",
                 (hours[-1], med), textcoords="offset points", xytext=(-4, 8),
                 ha="right", fontsize=10.5, color=MUTED, style="italic")

    # The y-range is the honest crux: show a window wide enough that a real swing
    # WOULD be visible. Zoomed tight on 3.7-4.3 the line would look dramatic and mean
    # nothing. Anchored at zero, the flatness is the finding.
    ax2.set_ylim(0, max(delay.max() * 1.9, 8))
    ax2.set_ylabel("Median delay,\ncall → unit dispatched (min)",
                   fontsize=11.5, color=INK_2, labelpad=10)
    ax2.set_title("But the dispatch delay does not move at all",
                  fontsize=13, color=INK, fontweight="600", loc="left", pad=14)

    ax2.set_xlabel("Hour of day", fontsize=11.5, color=INK_2, labelpad=8)
    ax2.set_xlim(0, 23)
    ax2.set_xticks(range(0, 24, 2))
    ax2.set_xticklabels([f"{h:02d}" for h in range(0, 24, 2)])

    for ax in (ax1, ax2):
        ax.grid(axis="y", color=GRID, lw=0.8, zorder=0)
        ax.set_axisbelow(True)
        ax.tick_params(colors=MUTED, labelsize=10.5, length=0)
        for s in ("left", "bottom"):
            ax.spines[s].set_color(GRID)

    fig.suptitle("The bottleneck is not the ambulance. It is the four minutes before it moves.",
                 fontsize=15.5, color=INK, fontweight="700", x=0.055, ha="left", y=0.980)
    fig.text(0.055, 0.936,
             f"Delhi Police dispatch log, January 2019 · n = {n:,} calls · "
             f"correlation between call volume and delay: r = {r:+.3f}",
             fontsize=10.5, color=MUTED, ha="left")
    fig.text(0.055, 0.030,
             "If calls were queueing for a free vehicle, the delay would rise with demand. "
             "It does not — so the delay is not\ncongestion, it is the fixed cost of a "
             "human taking the call. Fleet utilisation is 11%.",
             fontsize=10.5, color=INK_2, ha="left", linespacing=1.5)

    fig.subplots_adjust(top=0.845, bottom=0.140, left=0.10, right=0.965)

    out = C.FIGURES / "the_bottleneck.png"
    fig.savefig(out, dpi=200, facecolor=SURFACE)
    print(f"wrote {out}")
    print(f"  demand swing {swing:.1f}x · delay flat at ~{med:.1f} min · r = {r:+.3f}")


if __name__ == "__main__":
    main()
