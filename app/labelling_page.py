"""The labelling page: mark road damage on Egyptian photos and save YOLO labels.

Why this exists: RDD2022 has almost no Egyptian road imagery, so a model trained
on it will not transfer to Egyptian roads for free. The only honest way to
measure that gap is to label Egyptian photos by hand and run the model over
them. This page is the part a human touches; ``app/labelling.py`` is the file
layer that turns what they marked into ``.txt`` files the training and
evaluation scripts already read.

How marking works, and why it is built this way:

* The photo is drawn inside a Plotly figure whose axes are the image's pixel
  coordinates (0..width, 0..height). That makes every click or drag come back as
  a pixel position without any arithmetic guesswork on the browser side.
* Two ways to mark a box, because they fail differently:
  - drag a rectangle on the photo (fast, good enough for a first pass);
  - type the four pixel numbers (exact, and the only route that works if a
    browser refuses the drag). The second exists so the page is never unusable.
* Everything is stored as fractions of the image size (see ``labelling.py``),
  so a box marked on a downscaled preview is still correct on the full photo.
* Nothing is written until Save is pressed. The draft lives in session state per
  image name, so moving between images does not silently drop work, and a
  browser refresh shows the file on disk rather than an unsaved draft.

This replaced an earlier version that drew on an HTML canvas through a custom
Streamlit component. That canvas loaded but its frame rendered at zero height,
so nothing could be drawn or clicked. This page uses only Streamlit's own
widgets, which is why it works.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from app import labelling
from data.rdd_classes import CLASS_CODES

# Longest side of the preview, in pixels. Phone photos are several megapixels;
# the figure is about 700 px tall on screen, so anything larger is wasted bytes
# on every rerun. Coordinates are fractions, so downscaling cannot shift them.
PREVIEW_MAX_SIDE = 1100

CLASS_LABELS = {
    "D00": "D00 - longitudinal crack",
    "D10": "D10 - transverse crack",
    "D20": "D20 - alligator crack",
    "D40": "D40 - pothole",
}


def _draft_key(image_path: Path) -> str:
    """Session-state key for one image's unsaved boxes."""
    return f"label-draft::{image_path.name}"


def _draft(image_path: Path, root: Path) -> list[dict]:
    """The boxes being edited for this image, seeded from the file on disk.

    Seeding once matters: without it, every rerun would reload the saved file and
    silently undo a box the labeller had just added but not saved.
    """
    key = _draft_key(image_path)
    if key not in st.session_state:
        st.session_state[key] = labelling.read_label(image_path, root)
    return st.session_state[key]


def _preview_size(image_path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(image_path) as handle:
        width, height = handle.size
    scale = min(1.0, PREVIEW_MAX_SIDE / max(width, height))
    return int(width * scale), int(height * scale)


def _figure(image_path: Path, boxes: list[dict]):
    """Draw the photo with its boxes, sized in the photo's own pixel coordinates.

    The y axis is reversed (top of the image is y=0, as in every image format and
    in YOLO itself) so a box's numbers match what the label file will contain.
    """
    import plotly.graph_objects as go
    from PIL import Image

    from app.visualise import CLASS_COLOURS, FALLBACK_COLOUR

    with Image.open(image_path) as handle:
        image = handle.convert("RGB")
    width, height = image.size

    figure = go.Figure()
    figure.add_layout_image(
        dict(source=image, xref="x", yref="y", x=0, y=0, sizex=width, sizey=height, sizing="stretch", layer="below")
    )
    def css_colour(name: str) -> str:
        """Plotly only accepts colour strings; the project stores (r, g, b) tuples."""
        value = CLASS_COLOURS.get(name, FALLBACK_COLOUR)
        if isinstance(value, (tuple, list)):
            return "#{:02x}{:02x}{:02x}".format(*[int(channel) for channel in value[:3]])
        return str(value)

    for box in boxes:
        colour = css_colour(box["cls"])
        x1, x2 = box["x1"] * width, box["x2"] * width
        y1, y2 = box["y1"] * height, box["y2"] * height
        figure.add_shape(
            type="rect", x0=x1, y0=y1, x1=x2, y1=y2,
            line=dict(color=colour, width=3),
            fillcolor="rgba(0,0,0,0)",
        )
        figure.add_annotation(
            x=x1, y=y1, text=box["cls"], showarrow=False, yshift=12,
            font=dict(color="white", size=12), bgcolor=colour, borderpad=3,
        )
    figure.update_xaxes(range=[0, width], showgrid=False, visible=False)
    figure.update_yaxes(range=[height, 0], showgrid=False, visible=False, scaleanchor="x", scaleratio=1)
    figure.update_layout(
        # "select" makes a drag on the photo draw a selection box instead of
        # panning, which is what turns the photo into a marking surface.
        dragmode="select",
        margin=dict(l=0, r=0, t=0, b=0),
        height=560,
        showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return figure


def _add_box(draft: list[dict], cls: str, x1: float, y1: float, x2: float, y2: float, width: int, height: int) -> str:
    """Add one box in pixel coordinates, clamped to the photo.

    Returns a short message for the page. Rejecting a box smaller than a few
    pixels is deliberate: a stray click would otherwise write a label that
    training treats as a real, tiny object.
    """
    x1, x2 = sorted((max(0.0, min(width, x1)), max(0.0, min(width, x2))))
    y1, y2 = sorted((max(0.0, min(height, y1)), max(0.0, min(height, y2))))
    if (x2 - x1) < 6 or (y2 - y1) < 6:
        return "That box is too small to be a defect. Drag again, or type the numbers."
    draft.append(
        {
            "cls": cls,
            "x1": x1 / width,
            "y1": y1 / height,
            "x2": x2 / width,
            "y2": y2 / height,
        }
    )
    return f"Added a {cls} box."


def render(root: Path) -> None:
    """Draw the whole labelling page for one set folder."""
    labelling.structure(root)

    with st.expander("Add photos to this set", expanded=not labelling.list_images(root)):
        st.caption(
            "Photos you add are copied into the set folder, because a label file is useless without its image "
            f"beside it: {root / 'images'}"
        )
        uploaded = st.file_uploader(
            "Road photos", type=["jpg", "jpeg", "png", "bmp", "webp"], accept_multiple_files=True, key="label-uploads"
        )
        if uploaded:
            for item in uploaded:
                labelling.save_uploaded(item, root)
            st.success(f"Added {len(uploaded)} photo(s).")
            st.rerun()

    images = labelling.list_images(root)
    counts = labelling.progress(root)
    metrics = st.columns(4)
    metrics[0].metric("Photos in set", counts["total"])
    metrics[1].metric("Labelled", counts["labelled"])
    metrics[2].metric("Remaining", counts["remaining"])
    metrics[3].metric("Classes", len(CLASS_CODES))

    if not images:
        st.info("No photos yet. Add some above, or copy them into the images folder yourself.")
        return

    if st.session_state.get("label_flash"):
        st.success(st.session_state.pop("label_flash"))

    # Resume: the saved index, clamped to the images that exist right now.
    if "label_index" not in st.session_state:
        st.session_state["label_index"] = min(labelling.load_state(root)["index"], len(images) - 1)
    index = max(0, min(int(st.session_state["label_index"]), len(images) - 1))
    st.session_state["label_index"] = index
    image_path = images[index]
    width, height = _preview_size(image_path)

    head = st.columns([3, 1])
    with head[0]:
        st.markdown(f"**Image {index + 1} of {len(images)}** &nbsp; `{image_path.name}`")
        state = "labelled" if labelling.is_labelled(image_path, root) else "not labelled yet"
        st.caption(f"Status: {state}. Photo is {width}x{height} px; boxes are stored as fractions of this size.")
    with head[1]:
        if st.button("First unlabelled", width="stretch"):
            for position, candidate in enumerate(images):
                if not labelling.is_labelled(candidate, root):
                    st.session_state["label_index"] = position
                    labelling.save_state(position, root)
                    st.rerun()
            st.info("Everything is labelled.")

    draft = _draft(image_path, root)
    cls = st.radio(
        "Class of the box you are about to add",
        list(CLASS_CODES),
        format_func=lambda code: CLASS_LABELS.get(code, code),
        horizontal=True,
        key="label-class",
    )

    surface, panel = st.columns([3, 2])

    with surface:
        st.caption("Drag a rectangle on the photo to mark a defect. Or use the form on the right.")
        event = st.plotly_chart(
            _figure(image_path, draft),
            on_select="rerun",
            selection_mode=("box", "points"),
            key=f"label-surface::{image_path.name}",
            config={"displayModeBar": False},
        )

    # Handle the drag before the panel is drawn so the box list below is current.
    message = None
    selection = getattr(event, "selection", None)
    signature = repr(selection) if selection else ""
    if signature == st.session_state.get("label_selection_seen"):
        # Already handled this exact selection on an earlier rerun. Without this
        # guard, changing the class or clicking anything re-added the same box.
        selection = None
    elif selection:
        st.session_state["label_selection_seen"] = signature
    if selection:
        chosen = selection.get("box") or []
        if chosen:
            # Streamlit reports a box selection as lists of x values and y values
            # ({"x": [left, right], "y": [top, bottom]}), not as corner pairs.
            # Reading the lists is what makes a dragged box land in the right
            # place; assuming x0/y0/x1/y1 keys silently produced 0x0 boxes.
            picked = chosen[-1]
            xs = picked.get("x") or [0, 0]
            ys = picked.get("y") or [0, 0]
            message = _add_box(draft, cls, float(xs[0]), float(ys[0]), float(xs[1]), float(ys[1]), width, height)
        elif selection.get("points"):
            # Click-to-mark, two clicks per box: first corner, then the opposite.
            point = selection["points"][-1]
            corner = (float(point.get("x", 0)), float(point.get("y", 0)))
            first = st.session_state.get("label-corner")
            if first is None:
                st.session_state["label-corner"] = corner
                message = "First corner set. Click the opposite corner to finish the box."
            else:
                st.session_state["label-corner"] = None
                message = _add_box(draft, cls, first[0], first[1], corner[0], corner[1], width, height)
    if message:
        st.session_state["label_message"] = message
    if st.session_state.get("label_message"):
        st.info(st.session_state.pop("label_message"))

    with panel:
        st.markdown("##### Type the numbers instead")
        form = st.form("label-coords", clear_on_submit=False)
        cols = form.columns(2)
        x1 = cols[0].number_input("left x", min_value=0, max_value=width, value=int(width * 0.2), step=5)
        y1 = cols[1].number_input("top y", min_value=0, max_value=height, value=int(height * 0.3), step=5)
        x2 = cols[0].number_input("right x", min_value=0, max_value=width, value=int(width * 0.6), step=5)
        y2 = cols[1].number_input("bottom y", min_value=0, max_value=height, value=int(height * 0.7), step=5)
        if form.form_submit_button("Add this box", width="stretch"):
            st.session_state["label_message"] = _add_box(draft, cls, x1, y1, x2, y2, width, height)
            st.rerun()

        st.markdown(f"##### Boxes on this image ({len(draft)})")
        if not draft:
            st.caption("None yet. An image with no defects is a real example: save it with no boxes.")
        for position, box in enumerate(draft):
            row = st.columns([4, 1])
            row[0].markdown(
                f"`{box['cls']}` x {box['x1'] * width:.0f}-{box['x2'] * width:.0f}, "
                f"y {box['y1'] * height:.0f}-{box['y2'] * height:.0f}"
            )
            if row[1].button("remove", key=f"rm-{image_path.name}-{position}"):
                draft.pop(position)
                st.rerun()

        st.divider()
        save, skip = st.columns(2)
        if save.button("Save and next", type="primary", width="stretch"):
            target = labelling.write_label(image_path, draft, root)
            labelling.write_classes(root)
            labelling.write_data_yaml(root)
            labelling.save_state(min(index + 1, len(images) - 1), root)
            st.session_state["label_index"] = min(index + 1, len(images) - 1)
            st.session_state.pop(_draft_key(image_path), None)
            st.session_state["label_flash"] = f"Saved {len(draft)} box(es) to {target.name}."
            st.rerun()
        if skip.button("Next without saving", width="stretch"):
            st.session_state["label_index"] = min(index + 1, len(images) - 1)
            labelling.save_state(st.session_state["label_index"], root)
            st.rerun()
        if st.button("Back one image", width="stretch"):
            st.session_state["label_index"] = max(index - 1, 0)
            labelling.save_state(st.session_state["label_index"], root)
            st.rerun()

    with st.expander("Check the file: draw the saved boxes back onto the photo"):
        st.caption(
            "This reads the .txt on disk, converts it back to pixels and draws it. If a box lands somewhere else "
            "here, the label is wrong and the file shows why."
        )
        if st.button("Draw the saved boxes", key="label-preview"):
            st.session_state["label_preview"] = True
        if st.session_state.get("label_preview"):
            st.image(
                labelling.draw_boxes_preview(image_path, root),
                caption=f"{image_path.name} with the boxes stored in {labelling.label_path(image_path, root).name}.",
                width="stretch",
            )
