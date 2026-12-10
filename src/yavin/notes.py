"""Personal notes and their public directory."""

import datetime as dt

import flask
import htpy as h
from markdown_it import MarkdownIt
from markupsafe import Markup

from yavin import components, util

markdown = MarkdownIt("commonmark", {"html": False})
SORT_LABELS = {"title": "Title", "created": "Created", "modified": "Modified"}


def _page(title: str, breadcrumb: h.Element, content: h.Element) -> str:
    title = f"Yavin / {title}"
    if flask.g.email:
        return components.signed_in(
            flask.g.email, flask.g.permissions, breadcrumb, content, title
        )
    return str(components._base(title, breadcrumb=breadcrumb, content=content))


def _timestamp(value: dt.datetime) -> h.Element:
    return h.time(datetime=value.isoformat())[util.format_datetime(value)]


def list_page(*, public: bool) -> str:
    sort = flask.request.args.get("sort", "modified")
    if sort not in SORT_LABELS:
        sort = "modified"
    direction = flask.request.args.get("direction")
    if direction not in ("asc", "desc"):
        direction = "asc" if sort == "title" else "desc"
    notes = flask.g.db.notes_list(
        None if public else flask.g.email, sort, direction == "desc"
    )
    endpoint = "notes_public" if public else "notes"
    headers = []
    for key, label in SORT_LABELS.items():
        if sort == key:
            next_direction = "desc" if direction == "asc" else "asc"
            aria_sort = "ascending" if direction == "asc" else "descending"
            arrow = " ↑" if direction == "asc" else " ↓"
        else:
            next_direction = "asc" if key == "title" else "desc"
            aria_sort = None
            arrow = ""
        headers.append(
            h.th(scope="col", aria_sort=aria_sort)[
                h.a(href=flask.url_for(endpoint, sort=key, direction=next_direction))[
                    label, h.span(aria_hidden="true")[arrow]
                ]
            ]
        )

    title = "Public notes" if public else "Your notes"
    content = h.main[
        h.h1(".mt-3")[title],
        h.div(".d-flex.flex-wrap.gap-2.mb-3")[
            h.a(".btn.btn-primary", href=flask.url_for("notes_create"))["New note"]
            if not public
            else None,
            h.a(".btn.btn-outline-primary", href=flask.url_for("notes_public"))[
                "Public notes"
            ]
            if not public
            else None,
            h.a(".btn.btn-outline-primary", href=flask.url_for("notes"))["Your notes"]
            if public and flask.g.email
            else None,
        ],
        h.div(".table-responsive")[
            h.table(".table.table-striped.align-middle")[
                h.thead[h.tr[headers, h.th(scope="col")["Visibility"]]],
                h.tbody[
                    [
                        h.tr[
                            h.td(".text-break")[
                                h.a(
                                    href=flask.url_for(
                                        "notes_detail", note_id=note["id"]
                                    )
                                )[note["title"]]
                            ],
                            h.td[_timestamp(note["created_at"])],
                            h.td[_timestamp(note["modified_at"])],
                            h.td["Public" if note["is_public"] else "Private"],
                        ]
                        for note in notes
                    ]
                ],
            ]
        ]
        if notes
        else h.p["No public notes yet." if public else "You have no notes yet."],
    ]
    return _page(title, components._back_to_home(), content)


def detail_page(note: dict) -> str:
    owned = note["owner"] == flask.g.email
    breadcrumb = components._breadcrumb(
        flask.url_for("notes" if owned else "notes_public"),
        "Your notes" if owned else "Public notes",
    )
    metadata = (
        ("Owner", note["owner"]),
        ("Created", _timestamp(note["created_at"])),
        ("Modified", _timestamp(note["modified_at"])),
        ("Visibility", "Public" if note["is_public"] else "Private"),
    )
    content = h.main[
        h.header(".mt-3.mb-3")[
            h.div(".d-flex.align-items-baseline.justify-content-between.gap-3")[
                h.h1(".text-break")[note["title"]],
                h.a(
                    ".btn.btn-sm.btn-outline-secondary.flex-shrink-0",
                    href=flask.url_for("notes_edit", note_id=note["id"]),
                )["Edit note"]
                if owned
                else None,
            ],
            h.dl(
                ".d-flex.flex-wrap.column-gap-3.row-gap-1.mb-0.small.text-body-secondary"
            )[
                (
                    h.div(".text-break")[
                        h.dt(".d-inline.fw-normal")[label],
                        " ",
                        h.dd(".d-inline")[value],
                    ]
                    for label, value in metadata
                )
            ],
        ],
        h.article(".text-break")[
            Markup(markdown.render(note["content"]))  # noqa: S704
        ],
    ]
    return _page(note["title"], breadcrumb, content)


def edit_form(
    note_id: str | None, title: str, content: str, is_public: bool, error: str = ""
) -> str:
    heading = "Edit note" if note_id is not None else "New note"
    back = (
        flask.url_for("notes_detail", note_id=note_id)
        if note_id
        else flask.url_for("notes")
    )
    form = h.main(".col-lg-8")[
        h.h1(".mt-3")[heading],
        h.div(".alert.alert-danger", role="alert")[error] if error else None,
        h.form(method="post")[
            h.label(".form-label", for_="title")["Title"],
            h.input(
                "#title.form-control.mb-3", name="title", value=title, required=True
            ),
            h.label(".form-label", for_="content")["Content (Markdown)"],
            h.textarea(
                "#content.form-control.font-monospace.mb-3", name="content", rows=14
            )["\n", content],
            h.div(".form-check.mb-3")[
                h.input(
                    "#is_public.form-check-input",
                    type="checkbox",
                    name="is_public",
                    checked=is_public,
                ),
                h.label(".form-check-label", for_="is_public")["Public"],
            ],
            h.button(".btn.btn-primary.me-2", type="submit")["Save note"],
            h.a(".btn.btn-outline-secondary", href=back)["Cancel"],
            h.button(
                ".btn.btn-outline-danger.ms-2",
                type="button",
                popovertarget="delete-note",
            )["Delete"]
            if note_id
            else None,
        ],
        h.form(
            "#delete-note.border.rounded.p-3",
            popover="auto",
            role="alertdialog",
            aria_labelledby="delete-question",
            method="post",
            action=flask.url_for("notes_delete", note_id=note_id),
        )[
            h.p("#delete-question")["Permanently delete this note?"],
            h.button(
                ".btn.btn-outline-secondary.me-2",
                type="button",
                popovertarget="delete-note",
                popovertargetaction="hide",
            )["Cancel"],
            h.button(".btn.btn-danger", type="submit")["Delete note"],
        ]
        if note_id
        else None,
    ]
    return _page(
        heading,
        components._breadcrumb(back, "Your note" if note_id else "Your notes"),
        form,
    )
