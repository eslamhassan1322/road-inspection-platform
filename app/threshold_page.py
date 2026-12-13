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

from app import settings

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SWEEP = REPO_ROOT / "eval" / "results" / "threshold_sweep.json"


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None



def _band_settings_section() -> None:
    """The band thresholds, their editor and their history.

    Drawn whether or not a measured curve exists in this checkout: a setting nobody can change
    because a measurement file is missing is not a setting.
    """
    bands = settings.thresholds()
    st.divider()
    st.markdown("##### Band thresholds in use")
    st.markdown(
        f"High at **{bands['high']:.2f}** and above, Medium from **{bands['medium']:.2f}** to "
        f"{bands['high']:.2f}, Low below {bands['medium']:.2f}. "
        + (
            "These are the shipped defaults."
            if bands["source"] == "default"
            else "**These are not the shipped defaults (0.70 and 0.45).** Every page that shows a band says so, and "
                 "every stored record keeps the thresholds it was analysed under, so an old band still means what "
                 "it meant."
        )
    )
    st.caption(
        "A band describes the detector's confidence in a box and nothing else. Moving a threshold changes how many "
        "detections are labelled High, Medium or Low; it changes no severity, no priority and no stored number. "
        "Every change is recorded with the name of the person who made it."
    )
    with st.form("band-thresholds"):
        columns = st.columns(3)
        high_value = columns[0].number_input("High at or above", min_value=0.05, max_value=0.95,
                                             value=float(bands["high"]), step=0.05, format="%.2f")
        medium_value = columns[1].number_input("Medium at or above", min_value=0.05, max_value=0.95,
                                               value=float(bands["medium"]), step=0.05, format="%.2f")
        unsupported = columns[2].text_input("Classes the model cannot support", value=",".join(bands["unsupported_classes"]),
                                            help="Comma-separated. The Egyptian export measured D10 and D20 as unsupported.")
        changed_by = st.text_input("Changed by", value=_identity_name(), help="A change with no name is refused.")
        submitted = st.form_submit_button("Save the band thresholds")
    if submitted:
        try:
            settings.set_thresholds(high_value, medium_value, changed_by)
            settings.set_unsupported_classes(unsupported, changed_by)
        except settings.SettingsError as error:
            st.error(str(error))
        else:
            st.success(f"Saved. The next analysis bands at High {high_value:.2f} and Medium {medium_value:.2f}.")
            st.rerun()

    history = settings.events()
    if history:
        st.markdown("##### Every change, with the name against it")
        st.dataframe(
            [
                {
                    "when": row["changed_at"],
                    "setting": row["key"],
                    "from": row["from_value"] if row["from_value"] is not None else "default",
                    "to": row["to_value"],
                    "by": row["changed_by"],
                }
                for row in history
            ],
            hide_index=True,
            width="stretch",
        )
    else:
        st.caption("No threshold has been changed on this installation, so there is nothing in the history yet.")


def _identity_name() -> str:
    """The signed-in name, or an empty box when the page is drawn without a session."""
    try:
        from app import auth

        return auth.current_identity()["display_name"]
    except Exception:
        return ""

def render(current_conf: float, sweep_path: Path | None = None) -> None:
    """Draw the measured precision/recall/F1 curve against the threshold."""
    path = sweep_path or DEFAULT_SWEEP
    payload = _load(path)

    if not payload or not payload.get("rows"):
        st.info(
            "No threshold sweep has been measured in this checkout, so there is no curve to show. "
            "Run `python eval/threshold_sweep.py --data <data.yaml> --weights <best.pt>` and reload this page."
        )
        _band_settings_section()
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
    # The band thresholds sit on the same axes as the measured curve, so a person moving them
    # can see what they are trading: a High threshold further left labels more detections High,
    # and the curve is the only evidence for what that costs.
    bands = settings.thresholds()
    for value, label, colour in (
        (bands["high"], f'High band at {bands["high"]:.2f}', "#7b1fa2"),
        (bands["medium"], f'Medium band at {bands["medium"]:.2f}', "#00838f"),
    ):
        figure.add_vline(x=value, line_dash="dot", line_color=colour,
                         annotation_text=label, annotation_position="bottom")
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

    _band_settings_section()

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
