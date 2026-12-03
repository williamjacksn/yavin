import os
import tempfile
import unittest
import uuid
from unittest.mock import patch

import lxml.html
from flask.sessions import SecureCookieSessionInterface

from yavin.db import app as db_app

with (
    tempfile.TemporaryDirectory() as directory,
    patch.dict(os.environ, {"DATABASE": os.path.join(directory, "test.db")}),
):
    from yavin.app import app, settings

OWNER = "writer@example.com"
READER = "reader@example.com"


class NotesTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = os.path.join(directory, "yavin.db")
        db_app.init(path)
        self.enterContext(patch.object(settings, "database", path))
        self.enterContext(
            patch.dict(app.config, TESTING=True, SECRET_KEY=uuid.uuid4().hex)
        )
        self.client = app.test_client()

    def sign_in(self, email: str) -> None:
        serializer = SecureCookieSessionInterface().get_signing_serializer(app)
        if serializer is None:
            self.fail("The test app requires a session signing key")
        self.client.set_cookie(
            app.config["SESSION_COOKIE_NAME"], serializer.dumps({"email": email})
        )

    def create(self, title: str, content: str = "", *, public: bool = False) -> str:
        data = {"title": title, "content": content}
        if public:
            data["is_public"] = "on"
        response = self.client.post("/notes/new", data=data)
        self.assertEqual(response.status_code, 302)
        self.assertRegex(response.location, r"^/notes/[A-Za-z0-9_-]+$")
        return str(response.location)

    def titles(self, path: str) -> list[str]:
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        return lxml.html.fromstring(response.data).xpath("//tbody/tr/td[1]/a/text()")

    def test_create_render_edit_and_unpublish(self) -> None:
        self.sign_in(OWNER)
        form = lxml.html.fromstring(self.client.get("/notes/new").data)
        self.assertEqual(form.xpath("//input[@name='is_public']/@checked"), [])
        source = "\n## Heading\n\n**bold** and `code`\n\n<em>literal HTML</em>"
        path = self.create("Draft", source)
        detail = lxml.html.fromstring(self.client.get(path).data)
        self.assertEqual(detail.xpath("//article/h2/text()"), ["Heading"])
        self.assertEqual(detail.xpath("//article//strong/text()"), ["bold"])
        self.assertEqual(detail.xpath("//article//code/text()"), ["code"])
        self.assertEqual(detail.xpath("//article//em"), [])
        self.assertIn("<em>literal HTML</em>", detail.text_content())
        self.assertIn(OWNER, detail.text_content())
        self.assertIn("Private", detail.text_content())
        self.assertIn(path + "/edit", detail.xpath("//a/@href"))
        created, modified = detail.xpath("//time/@datetime")
        self.assertEqual(created, modified)
        edit = lxml.html.fromstring(self.client.get(path + "/edit").data)
        # HTML strips the first newline after the textarea start tag in a browser.
        self.assertEqual(edit.xpath("string(//textarea)"), "\n" + source)
        self.assertEqual(
            self.client.post(path + "/edit", data={"title": "  "}).status_code, 400
        )
        response = self.client.post(
            path + "/edit",
            data={
                "title": "Published",
                "content": "Revised",
                "is_public": "on",
                "owner": READER,
            },
        )
        self.assertEqual(response.location, path)
        detail = lxml.html.fromstring(self.client.get(path).data)
        self.assertEqual(detail.xpath("//h1/text()"), ["Published"])
        self.assertEqual(detail.xpath("//article/p/text()"), ["Revised"])
        self.assertEqual(detail.xpath("//time/@datetime")[0], created)
        self.assertGreater(detail.xpath("//time/@datetime")[1], modified)
        reader = app.test_client()
        self.assertEqual(reader.get(path).status_code, 200)
        self.client.post(
            path + "/edit", data={"title": "Draft again", "content": source}
        )
        self.assertEqual(reader.get(path).status_code, 404)
        self.assertNotIn(path, reader.get("/notes/public").get_data(as_text=True))

    def test_visibility_and_edit_permissions(self) -> None:
        self.sign_in(OWNER)
        private = self.create("Private draft")
        public = self.create("Published draft", public=True)
        self.client = app.test_client()
        for signed_in in (False, True):
            with self.subTest(signed_in=signed_in):
                if signed_in:
                    self.sign_in(READER)
                    self.create("Other author's note", public=True)
                    self.assertEqual(self.titles("/notes"), ["Other author's note"])
                else:
                    self.assertEqual(self.client.get("/notes").location, "/sign-in")
                    self.assertEqual(self.client.get("/notes/new").location, "/sign-in")
                    self.assertEqual(
                        self.client.post(
                            "/notes/new", data={"title": "Guest"}
                        ).location,
                        "/sign-in",
                    )
                self.assertEqual(self.client.get(private).status_code, 404)
                response = self.client.get(public)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(public + "/edit", response.get_data(as_text=True))
                for path in (private, public):
                    for response in (
                        self.client.get(path + "/edit"),
                        self.client.post(path + "/edit", data={"title": "Changed"}),
                    ):
                        self.assertEqual(
                            response.status_code, 404 if signed_in else 302
                        )
                expected = ["Published draft"]
                if signed_in:
                    expected.insert(0, "Other author's note")
                self.assertEqual(self.titles("/notes/public?sort=title"), expected)
        self.sign_in(OWNER)
        self.assertEqual(
            self.titles("/notes?sort=title"), ["Private draft", "Published draft"]
        )

    def test_owner_confirms_delete_from_edit_page(self) -> None:
        self.sign_in(OWNER)
        self.create("Keep this note")
        for public in (False, True):
            with self.subTest(public=public):
                path = self.create("Remove this note", public=public)
                edit = lxml.html.fromstring(self.client.get(path + "/edit").data)
                trigger = edit.xpath("//button[text()='Delete']")[0]
                self.assertEqual(trigger.get("type"), "button")
                confirm = edit.get_element_by_id(trigger.get("popovertarget"))
                self.assertEqual(confirm.get("popover"), "auto")
                self.assertIn("Permanently delete this note?", confirm.text_content())
                cancel = confirm.xpath(".//button[text()='Cancel']")[0]
                self.assertEqual(cancel.get("type"), "button")
                self.assertEqual(cancel.get("popovertarget"), confirm.get("id"))
                self.assertEqual(cancel.get("popovertargetaction"), "hide")
                self.assertEqual(confirm.get("method"), "post")
                self.assertEqual(
                    confirm.xpath(".//button[@type='submit']/text()"), ["Delete note"]
                )
                action = confirm.get("action")
                self.assertEqual(self.client.get(action).status_code, 405)
                self.assertEqual(self.client.get(path).status_code, 200)
                self.assertEqual(self.client.post(action).location, "/notes")
                self.assertEqual(self.titles("/notes"), ["Keep this note"])
                self.assertEqual(self.titles("/notes/public"), [])
                self.assertEqual(self.client.get(path).status_code, 404)
                self.assertEqual(self.client.post(action).status_code, 404)

    def test_only_the_owner_can_delete(self) -> None:
        self.sign_in(OWNER)
        paths = [self.create("Private"), self.create("Public", public=True)]
        self.client = app.test_client()
        for path in paths:
            response = self.client.post(path + "/delete")
            self.assertEqual(response.location, "/sign-in")
        self.sign_in(READER)
        for path in paths:
            response = self.client.post(path + "/delete", data={"owner": OWNER})
            self.assertEqual(response.status_code, 404)
        self.sign_in(OWNER)
        self.assertEqual(self.titles("/notes?sort=title"), ["Private", "Public"])

    def test_sorting_each_list(self) -> None:
        self.sign_in(OWNER)
        first = self.create("Zulu", public=True)
        self.create("alpha", public=True)
        self.client.post(first + "/edit", data={"title": "Zulu", "is_public": "on"})
        for path in ("/notes", "/notes/public"):
            for query, expected in (
                ("", ["Zulu", "alpha"]),
                ("?sort=title", ["alpha", "Zulu"]),
                ("?sort=created", ["alpha", "Zulu"]),
                ("?sort=modified", ["Zulu", "alpha"]),
                ("?sort=modified&direction=asc", ["alpha", "Zulu"]),
            ):
                with self.subTest(path=path, query=query):
                    self.assertEqual(self.titles(path + query), expected)
