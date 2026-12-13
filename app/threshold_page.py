"""The threshold trade-off page: what the confidence threshold costs.

Why it exists: the sidebar has one confidence slider and every value of it is a
compromise. Raise it and the detector stops reporting uncertain damage, so
precision rises and recall falls; lower it and the opposite happens. Saying
"0.25 is a good default" is an opinion. This page shows the measured curve so the
choice can be defended with numbers.

Where the numbers come from: ``eval/results/threshold_sweep.json``, written by
``eval/threshold_sweep.py``, which validates the same split once per threshold.
The page never invents a point: if that file is missing it says the sweep has not
been run, and if the file was produced with different weights it says which
weights it came from, because a curve measured on other weights is not evidence
about the weights in use.
"""

from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SWEEP = REPO_ROOT / "eval" / "results" / "threshold_sweep.json"


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def render(current_conf: float, sweep_path: Path | None = None) -> None:
    """Draw the measured precision/recall/F1 curve against the threshold."""
    path = sweep_path or DEFAULT_SWEEP
    payload = _load(path)

    if not payload or not payload.get("rows"):
        st.info(
            "No threshold sweep has been measured in this checkout, so there is no curve to show. "
            "Run `python eval/threshold_sweep.py --data <data.yaml> --weights <best.pt>` and reload this page."
        )
        return

    rows = payload["rows"]
    if payload.get("map50") is not None:
        st.markdown(
            f"On this split the model scored **mAP@0.5 {payload['map50']:.4f}** and "
            f"**mAP@0.5:0.95 {payload['map50_95']:.4f}**. Those are computed over the whole "
            "precision-recall curve, so they do not change with the threshold and are not repeated per row below."
        )

    st.caption(
        f"Measured {payload.get('generated_at', 'at an unknown time')} on split `{payload.get('split')}` at "
        f"{payload.get('imgsz')} px, weights `{payload.get('weights')}`, data `{payload.get('data')}`. "
        "If those are not the weights you are using, the curve describes different weights."
    )

    import plotly.graph_objects as go

    figure = go.Figure()
    for key, label, colour in (
        ("precision", "Precision", "#0a6eb4"),
        ("recall", "Recall", "#c2571a"),
        ("f1", "F1", "#1a7f37"),
    ):
        figure.add_trace(
            go.Scatter(
                x=[row["conf"] for row in rows],
                y=[row[key] for row in rows],
                mode="lines+markers",
                name=label,
                line=dict(color=colour, width=2),
            )
        )
    figure.add_vline(x=current_conf, line_dash="dash", line_color="#666",
                     annotation_text=f"in use: {current_conf:.2f}", annotation_position="top")
    figure.update_layout(
        height=380,
        margin=dict(l=10, r=10, t=30, b=10),
        xaxis_title="Confidence threshold",
        yaxis_title="Metric value",
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )
    st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})

    best_conf = payload.get("best_f1_conf")
    best_f1 = payload.get("best_f1")
    if best_conf is not None and best_f1 is not None:
        if abs(best_conf - current_conf) < 0.005:
            st.success(
                f"The threshold in use ({current_conf:.2f}) is the one with the best measured F1 ({best_f1:.4f}) on this split."
            )
        else:
            st.warning(
                f"The best measured F1 on this split is {best_f1:.4f} at confidence {best_conf:.2f}, while the app is "
                f"using {current_conf:.2f}. That is a trade-off, not a bug: the higher threshold reports fewer false "
                "positives and misses more real damage."
            )

    st.markdown("##### Every measured point")
    st.dataframe(
        [
            {
                "confidence": row["conf"],
                "precision": round(row["precision"], 4),
                "recall": round(row["recall"], 4),
                "F1": round(row["f1"], 4) if row["f1"] is not None else None,
            }
            for row in rows
        ],
        width="stretch",
        hide_index=True,
    )

    nearest = min(rows, key=lambda row: abs(row["conf"] - current_conf))
    st.markdown(f"##### Per class at the measured threshold nearest the one in use ({nearest['conf']:.2f})")
    if nearest.get("per_class"):
        st.dataframe(
            [
                {
                    "class": name,
                    "precision": round(values["precision"], 4),
                    "recall": round(values["recall"], 4),
                    "F1": round(values["f1"], 4) if values.get("f1") is not None else None,
                }
                for name, values in nearest["per_class"].items()
            ],
            width="stretch",
            hide_index=True,
        )
        st.caption(
            "A blank F1 means that class had no measurable precision or recall at that threshold on this split."
        )
    else:
        st.caption("This sweep did not record per-class values.")

    st.caption(
        "Reading the curve: precision is the share of reported defects that are real, recall is the share of real "
        "defects that were found. For road maintenance, recall usually matters more than precision, because a missed "
        "pothole costs more than an extra one on a repair list."
    )
    st.caption(
        "Each detection also carries a confidence band - High at 70% and above, Medium from 45% to 70%, Low below "
        "45% - so a single result says how sure the detector was about that box. The bands are this project's own "
        "reading of the curve above, and they are not a risk score: severity and priority are separate, documented "
        "rules in app/severity.py."
    )
