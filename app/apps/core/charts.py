"""
Server-side chart geometry. Charts are plain HTML/SVG: no JavaScript charting
library, readable without JavaScript, and styled by the shared CSS tokens.

Mark specs: bars/columns at most 24px thick with 4px rounded data ends and a
square baseline; hairline gridlines; selective direct labels; every mark has a
hover/focus tooltip (data-tip) and every chart has a table or text equivalent.
All coordinates are pre-formatted strings so templates never localise them.
"""

import math


def compact_number(value):
    """1234 -> '1.2K', 25000 -> '25K', 2844047 -> '2.8M'."""
    value = float(value)
    for divisor, suffix in ((1_000_000, "M"), (1_000, "K")):
        if abs(value) >= divisor:
            scaled = value / divisor
            text = f"{scaled:.1f}".rstrip("0").rstrip(".") if scaled < 100 else f"{scaled:.0f}"
            return f"{text}{suffix}"
    return f"{value:.0f}"


def format_percent(value, digits=1):
    """25.63 -> '25.6%'; a small non-zero share never shows as '0.0%'."""
    value = float(value)
    smallest = 10 ** -digits
    if 0 < value < smallest / 2:
        return f"<{smallest:.{digits}f}%"
    return f"{value:.{digits}f}%"


def nice_ticks(max_value, target=4):
    """Round axis ticks from 0 to just above max_value (0, 10K, 20K, 30K)."""
    if max_value <= 0:
        return [0, 1]
    raw_step = max_value / target
    magnitude = 10 ** math.floor(math.log10(raw_step))
    step = magnitude
    for multiplier in (1, 2, 2.5, 5, 10):
        step = multiplier * magnitude
        if raw_step <= step:
            break
    count = math.ceil(max_value / step)
    ticks = [round(i * step, 6) for i in range(count + 1)]
    return [int(t) if float(t).is_integer() else t for t in ticks]


def bar_rows(items, *, label, value, url=None, total=None, unit="employees"):
    """Rows for a horizontal bar list. Bar length is relative to the largest value."""
    largest = max((item[value] for item in items), default=0)
    rows = []
    for item in items:
        amount = item[value]
        share = amount / total * 100 if total else None
        tip = f"{item[label]}: {amount:,} {unit}" + (f" ({format_percent(share)})" if share is not None else "")
        rows.append(
            {
                "label": item[label],
                "value": amount,
                "share": share,
                "fraction": f"{(amount / largest) if largest else 0:.4f}",
                "url": url(item) if url else None,
                "tip": tip,
            }
        )
    return rows


def column_chart(points, *, width=640, height=240, unit="hires"):
    """Geometry for a single-series SVG column chart.

    points: list of (label, value). Only the peak column is direct-labelled;
    the y-axis and tooltips carry the rest.
    """
    left, right, top, bottom = 44, 8, 22, 26
    plot_w, plot_h = width - left - right, height - top - bottom
    base = top + plot_h
    count = len(points)
    peak_value = max((v for _, v in points), default=0)
    ticks = nice_ticks(peak_value)
    y_max = ticks[-1] or 1
    band = plot_w / count if count else plot_w
    bar_w = min(24.0, band * 0.62)
    label_step = 1 if count <= 12 else 2
    peak_index = next((i for i, (_, v) in enumerate(points) if v == peak_value), None)

    columns = []
    for i, (label, value) in enumerate(points):
        h = value / y_max * plot_h
        x = left + i * band + (band - bar_w) / 2
        y = base - h
        r = min(4.0, bar_w / 2, h)
        path = ""
        if h > 0:
            path = (
                f"M{x:.2f},{base:.2f} V{y + r:.2f} Q{x:.2f},{y:.2f} {x + r:.2f},{y:.2f} "
                f"H{x + bar_w - r:.2f} Q{x + bar_w:.2f},{y:.2f} {x + bar_w:.2f},{y + r:.2f} V{base:.2f} Z"
            )
        columns.append(
            {
                "label": label,
                "value": value,
                "path": path,
                "hit_x": f"{left + i * band:.2f}",
                "hit_w": f"{band:.2f}",
                "center": f"{x + bar_w / 2:.2f}",
                "show_label": i % label_step == 0,
                "is_peak": i == peak_index,
                "value_y": f"{y - 6:.2f}",
                "value_label": f"{value:,}",
                "tip": f"{label}: {value:,} {unit}",
            }
        )
    return {
        "width": width,
        "height": height,
        "left": left,
        "right": width - right,
        "top": top,
        "plot_h": f"{plot_h:.2f}",
        "tick_x": left - 8,
        "x_label_y": f"{base + 17:.2f}",
        "columns": columns,
        "yticks": [
            {"label": compact_number(t), "y": f"{base - t / y_max * plot_h:.2f}", "is_base": t == 0} for t in ticks
        ],
    }


def segments(items, *, label="label", value="count", share="share"):
    """Parts of one whole for a tall segmented bar (each <= 2 series slots)."""
    return [
        {
            "label": item[label],
            "value": item[value],
            "share": item[share],
            "width": f"{item[share]:.3f}",
            "show_label": item[share] >= 9,
            "slot": index + 1,
            "tip": f"{item[label]}: {item[value]:,} ({format_percent(item[share])})",
        }
        for index, item in enumerate(items)
        if item[value] > 0
    ]
