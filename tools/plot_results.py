"""Render benchmark charts (PNG) for the video / written submission.

    pip install matplotlib
    python tools/plot_results.py results

Reads results/summary_metrics.csv; writes results/charts/*.png.
Error bars = standard deviation across seeds. Values come straight from the CSV.
"""
import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

MODES = [("fixed", "A: Fixed schedule", "#257de0"),
         ("headway", "B: Headway control", "#f47230"),
         ("flowsync", "C: FlowSync", "#00b894")]
SCEN = ["normal", "rush", "traffic", "surge", "gps", "ALL"]
LABEL = {"ALL": "All", "gps": "GPS outage"}
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"


def load(path: Path) -> dict:
    out = {}
    with open(path) as f:
        for r in csv.DictReader(f):
            if r.get("mode") and r.get("scenario") and r.get("n_runs"):
                out[(r["scenario"], r["mode"])] = r
    return out


def chart(data, metric, title, unit, fname, out, decimals=0):
    scen = [s for s in SCEN if (s, "fixed") in data]
    fig, ax = plt.subplots(figsize=(10, 4.8), dpi=200)
    w = 0.26
    for j, (mode, label, color) in enumerate(MODES):
        xs, ys, es = [], [], []
        for i, s in enumerate(scen):
            r = data.get((s, mode))
            if r and r[f"{metric}_mean"]:
                xs.append(i + (j - 1) * (w + 0.02))
                ys.append(float(r[f"{metric}_mean"]))
                es.append(float(r[f"{metric}_sd"] or 0))
        ax.bar(xs, ys, w, color=color, label=label, edgecolor="white", linewidth=1.5, zorder=2)
        ax.errorbar(xs, ys, yerr=es, fmt="none", ecolor=TEXT2, elinewidth=1, capsize=2, zorder=3)
        for x, y, e in zip(xs, ys, es):
            ax.text(x, y + e + max(ys) * 0.015, f"{y:.{decimals}f}", ha="center", va="bottom",
                    fontsize=7.5, color=TEXT)
    ax.set_xticks(range(len(scen)), [LABEL.get(s, s.capitalize()) for s in scen], color=TEXT)
    ax.set_ylabel(unit, color=TEXT2)
    ax.set_title(title, loc="left", color=TEXT, fontsize=12, pad=12)
    ax.grid(axis="y", color=GRID, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT2, length=0)
    ax.legend(frameon=False, ncol=3, loc="upper left", bbox_to_anchor=(0, -0.08), fontsize=9)
    fig.text(0.01, 0.01, "Synthetic simulation; 10 held-out seeds per scenario; bars = mean, whiskers = SD.",
             fontsize=7, color=TEXT2)
    fig.tight_layout()
    fig.savefig(out / fname)
    plt.close(fig)
    print("wrote", out / fname)


def main():
    res = Path(sys.argv[1] if len(sys.argv) > 1 else "results")
    data = load(res / "summary_metrics.csv")
    out = res / "charts"
    out.mkdir(exist_ok=True)
    chart(data, "mean_wait_s", "Average passenger waiting time", "seconds", "mean_wait.png", out)
    chart(data, "p95_wait_s", "95th-percentile waiting time (worst 5% of passengers)", "seconds",
          "p95_wait.png", out)
    chart(data, "headway_cv", "Bus bunching: headway variation (lower = more even)", "coefficient of variation",
          "headway_cv.png", out, decimals=2)
    chart(data, "left_behind_pax", "Passengers left behind by a full bus", "passengers per run",
          "left_behind.png", out)


if __name__ == "__main__":
    main()
