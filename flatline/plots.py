"""Static PNG rendering for the vision critic (and for the README)."""

from __future__ import annotations

import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from .traces import Scenario  # noqa: E402
from .verifier import Spec, psd  # noqa: E402


def critic_png(scn: Scenario, spec: Spec, grid_w: np.ndarray, report: dict, title: str = "") -> bytes:
    t = scn.t
    fac = scn.facility_w / 1e6
    g = grid_w / 1e6
    m = report.get("metrics", {})
    worst = m.get("ramp_worst_t", 0.0) if not report.get("checks", {}).get("ramp", True) else m.get("band_rms_worst_t", 0.0)
    fig, ax = plt.subplots(3, 1, figsize=(11, 9), dpi=80)
    ax[0].plot(t, fac, lw=0.5, color="#bbbbbb", label="training demand (uncontrolled)")
    ax[0].plot(t, g, lw=0.7, color="#d9480f", label="grid draw with controller")
    for e in scn.events:
        ax[0].axvline(e["t"], color="#555", lw=0.6, ls=":")
        ax[0].text(e["t"], ax[0].get_ylim()[1] if False else fac.max() * 1.02, e["kind"], fontsize=7, rotation=90, va="bottom")
    ax[0].axvline(worst, color="#c92a2a", lw=1.2, alpha=0.6)
    ax[0].set_ylabel("MW"); ax[0].legend(loc="lower center", fontsize=8); ax[0].set_title(title or "Full run")
    lo, hi = max(0.0, worst - 30), min(t[-1], worst + 30)
    s = (t >= lo) & (t <= hi)
    ax[1].plot(t[s], fac[s], lw=0.8, color="#999", label="demand")
    ax[1].plot(t[s], g[s], lw=1.0, color="#d9480f", label="grid")
    ax[1].set_title(f"Zoom on worst window (t={worst:.1f}s)"); ax[1].set_ylabel("MW"); ax[1].legend(fontsize=8)
    f0, p0 = psd(scn.facility_w, scn.fs)
    f1, p1 = psd(grid_w, scn.fs)
    ax[2].loglog(f0[1:], p0[1:], lw=0.7, color="#999", label="uncontrolled")
    ax[2].loglog(f1[1:], np.maximum(p1[1:], 1e-6), lw=0.9, color="#d9480f", label="controlled")
    ax[2].axvspan(spec.band_lo_hz, spec.band_hi_hz, color="#ffe066", alpha=0.25, label="regulated band")
    ax[2].set_xlabel("Hz"); ax[2].set_ylabel("W²/Hz"); ax[2].legend(fontsize=8)
    ax[2].set_title(f"Spectrum: band RMS {m.get('band_rms_max_frac', 0) * 100:.2f}% (limit {spec.band_rms_max_frac * 100:.2f}%)")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()
