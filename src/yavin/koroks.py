"""Find nearby Tears of the Kingdom Koroks and track each player's finds."""

import csv
import math
import re
from dataclasses import dataclass
from pathlib import Path

import flask
import htpy as h
from werkzeug import Response

from yavin import components

type Point = tuple[int, int, int]
LIMIT = 10
COMPASS = ("↑ N", "↗ NE", "→ E", "↘ SE", "↓ S", "↙ SW", "← W", "↖ NW")


@dataclass(frozen=True)
class Korok:
    id: str
    region: str
    layer: str
    puzzle: str
    seeds: int
    start: Point
    marker: Point
    map_url: str


def load_koroks() -> dict[str, Korok]:
    locations = {}
    with (
        Path(__file__)
        .with_name("totk-korok-seeds.csv")
        .open(encoding="utf-8", newline="") as file
    ):
        for row in csv.DictReader(file):
            marker = int(row["x"]), int(row["y"]), int(row["z"])
            start = marker
            if row["start_x"]:
                start = int(row["start_x"]), int(row["start_y"]), int(row["start_z"])
            key = row["korok_id"]
            locations[key] = Korok(
                key,
                row["region"],
                row["layer"],
                row["puzzle"],
                int(row["seeds"]),
                start,
                marker,
                row["map_url"],
            )
    return locations


KOROKS = load_koroks()
TOTAL = sum(k.seeds for k in KOROKS.values())


def seed_count(found: set[str]) -> int:
    return sum(KOROKS[key].seeds for key in found if key in KOROKS)


def dashboard_card() -> str:
    count = seed_count(flask.g.db.koroks_found(flask.g.email))
    return components.dashboard_card(
        "Korok seeds", flask.url_for("koroks"), f"{count:,} of {TOTAL:,} seeds found"
    )


def nearest(
    origin: Point, found: set[str], *, show_found: bool
) -> list[tuple[float, Korok]]:
    distances = [
        (math.dist(origin, k.start), k)
        for k in KOROKS.values()
        if (k.id in found) == show_found
    ]
    distances.sort(key=lambda pair: (pair[0], pair[1].id))
    return distances[:LIMIT]


def coordinate(value: int) -> str:
    return f"{value:05d}" if value < 0 else f"{value:04d}"


def coordinates(point: Point) -> str:
    return ", ".join(map(coordinate, point))


def directions(origin: Point, target: Point) -> str:
    east = target[0] - origin[0]
    north = target[1] - origin[1]
    height = target[2] - origin[2]
    vertical = "above" if height > 0 else "below"
    if east == north == 0:
        return f"{abs(height):,} m directly {vertical}" if height else "You're here"

    # Compass bearings run clockwise from north, independent of elevation.
    bearing = round(math.degrees(math.atan2(east, north))) % 360
    heading = COMPASS[round(bearing / 45) % 8]
    elevation = f"{abs(height):,} m {vertical}" if height else "Same height"
    return f"{heading} ({bearing}°) · {elevation}"


def search_form(values: dict[str, str], error: bool) -> h.Element:
    return h.form(
        ".bg-body-tertiary.border.rounded-3.p-3.mb-4",
        action=flask.url_for("koroks"),
        method="get",
    )[
        h.fieldset[
            h.legend(".h5")["Your coordinates"],
            h.p(".small.text-body-secondary.mb-3")[
                "Enter the three numbers below the minimap, including minus signs."
            ],
            h.div(".row.g-2")[
                [
                    h.div(".col-4.col-md")[
                        h.label(".form-label.small.mb-1", for_=axis)[label],
                        h.input(
                            ".form-control.font-monospace",
                            id=axis,
                            name=axis,
                            value=values[axis],
                            placeholder=example,
                            required=True,
                            pattern=r"[+\-]?[0-9]{1,4}",
                            maxlength=5,
                            autocomplete="off",
                        ),
                    ]
                    for axis, label, example in (
                        ("x", "X", "0019"),
                        ("y", "Y", "-1263"),
                        ("z", "Z · Height", "1419"),
                    )
                ],
                h.div(".col-12.col-md-auto.align-self-end")[
                    h.button(".btn.btn-success.w-100", type="submit")[
                        h.i(".bi-crosshair.me-2"), "Find nearest"
                    ]
                ],
            ],
            h.div(".text-danger.mt-2", role="alert")[
                "Enter X, Y and Z as whole numbers from -9999 to 9999."
            ]
            if error
            else None,
        ]
    ]


def page_url(*, show_found: bool) -> str:
    return flask.url_for(
        "koroks",
        x=flask.request.args.get("x"),
        y=flask.request.args.get("y"),
        z=flask.request.args.get("z"),
        found="1" if show_found else None,
    )


def marker_url(k: Korok) -> str:
    x, y, z = map(coordinate, k.marker)
    return flask.url_for("koroks", x=x, y=y, z=z)


def result(k: Korok, distance: float, origin: Point, *, show_found: bool) -> h.Element:
    action = "undo" if show_found else "found"
    url = flask.url_for(
        "korok_update",
        korok_id=k.id,
        action=action,
        x=flask.request.args.get("x"),
        y=flask.request.args.get("y"),
        z=flask.request.args.get("z"),
    )
    return h.li(".list-group-item.px-0.py-3", id=k.id)[
        h.div(".row.align-items-center.g-2")[
            h.div(".col-12.col-md-5")[
                h.div(".d-flex.align-items-center.gap-2")[
                    h.strong[k.puzzle],
                    h.span(".badge.text-bg-warning")["2 seeds"]
                    if k.seeds == 2
                    else None,
                ],
                h.div(".small.text-body-secondary")[f"{k.region} · {k.layer} · {k.id}"],
            ],
            h.div(".col.col-md-4")[
                h.div(".d-flex.gap-3.align-items-baseline")[
                    h.strong(".text-success")[f"{distance:,.0f} m"],
                    h.a(
                        ".small.link-secondary",
                        href=k.map_url,
                        target="_blank",
                        rel="noopener noreferrer",
                        aria_label=f"Map for {k.id}",
                    )["Map ", h.i(".bi-box-arrow-up-right")],
                ],
                h.div(".small.fw-medium")[directions(origin, k.start)],
                h.div(".font-monospace")[coordinates(k.start)],
                h.div(".small.text-body-secondary")[
                    "Goal ", h.span(".font-monospace")[coordinates(k.marker)]
                ]
                if k.start != k.marker
                else None,
            ],
            h.form(
                ".col-auto.ms-auto",
                method="post",
                action=url,
                hx_post=url,
                hx_target="#korok-results",
                hx_select="#korok-results",
                hx_replace_url=None if show_found else marker_url(k),
                hx_swap="outerHTML",
            )[
                h.button(
                    class_="btn btn-outline-secondary"
                    if show_found
                    else "btn btn-outline-success",
                    type="submit",
                    aria_label=f"Undo {k.id}" if show_found else f"Mark {k.id} found",
                )[
                    [h.i(".bi-arrow-counterclockwise"), " Undo"]
                    if show_found
                    else [h.i(".bi-check-lg"), " Mark found"]
                ]
            ],
        ]
    ]


def results(origin: Point, found: set[str]) -> h.Element:
    show_found = flask.request.args.get("found") == "1"
    nearby = nearest(origin, found, show_found=show_found)
    return h.section[
        h.div(".d-flex.flex-wrap.align-items-center.justify-content-between.gap-2")[
            h.nav(".nav.nav-underline", aria_label="Korok locations")[
                [
                    h.a(
                        class_="nav-link active"
                        if selected == show_found
                        else "nav-link link-secondary",
                        aria_current="page" if selected == show_found else None,
                        href=page_url(show_found=selected),
                    )[label]
                    for selected, label in (
                        (False, f"Unfound ({len(KOROKS) - len(found)})"),
                        (True, f"Found ({len(found)})"),
                    )
                ]
            ],
            h.small(".text-body-secondary")[
                f"Nearest {len(nearby)} by 3D distance to the start"
            ]
            if nearby
            else None,
        ],
        h.ol(".list-group.list-group-flush.border-top")[
            [
                result(k, distance, origin, show_found=show_found)
                for distance, k in nearby
            ]
        ]
        if nearby
        else h.p(".py-4.text-body-secondary")[
            "No finds yet. Mark a location found to see it here."
            if show_found
            else "You found every Korok seed!"
        ],
    ]


def page() -> str | tuple[str, int]:
    values = {axis: flask.request.args.get(axis, "").strip() for axis in "xyz"}
    searching = any(axis in flask.request.args for axis in "xyz")
    error = searching and not all(
        re.fullmatch(r"[+-]?[0-9]{1,4}", value) for value in values.values()
    )
    saved = flask.g.db.korok_position(flask.g.email)
    origin = None
    if not searching and saved is not None:
        origin = saved
        values = dict(zip("xyz", map(coordinate, saved), strict=True))
    elif searching and not error:
        origin = int(values["x"]), int(values["y"]), int(values["z"])
        if origin != saved:
            flask.g.db.korok_save_position(flask.g.email, origin)
    found = flask.g.db.koroks_found(flask.g.email)
    count = seed_count(found)
    content = h.main(".row.justify-content-center.pt-4")[
        h.div(".col-12.col-lg-10.col-xl-8")[
            h.div(".small.text-success.fw-semibold")["Tears of the Kingdom"],
            h.h1(".mb-4")["Korok seeds"],
            h.div("#korok-results")[
                search_form(values, error),
                h.div(".d-flex.align-items-center.gap-3.mb-4", role="status")[
                    h.strong[
                        h.i(".bi-leaf-fill.text-success.me-2"),
                        f"{count:,} of {TOTAL:,} seeds found",
                    ],
                    h.div(".progress.flex-grow-1", style="height: 0.5rem")[
                        h.div(
                            ".progress-bar.bg-success",
                            style=f"width: {100 * count / TOTAL}%",
                        )
                    ],
                ],
                results(origin, found) if origin else None,
            ],
        ]
    ]
    html = components.signed_in(
        flask.g.email,
        flask.g.permissions,
        components._back_to_home(),
        content,
        "Yavin / Korok seeds",
    )
    return (html, 400) if error else html


def update(korok_id: str, action: str) -> Response:
    if korok_id not in KOROKS or action not in ("found", "undo"):
        flask.abort(404)
    if action == "found":
        korok = KOROKS[korok_id]
        flask.g.db.korok_save_position(flask.g.email, korok.marker, found_id=korok_id)
        return flask.redirect(marker_url(korok))
    flask.g.db.korok_undo(flask.g.email, korok_id)
    return flask.redirect(page_url(show_found=True))
