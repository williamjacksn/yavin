import html
import math
import os
import tempfile
import unittest
import uuid
from unittest.mock import patch

import lxml.html
from flask.sessions import SecureCookieSessionInterface

from yavin import koroks
from yavin.db import app as db_app

with (
    tempfile.TemporaryDirectory() as directory,
    patch.dict(os.environ, {"DATABASE": os.path.join(directory, "test.db")}),
):
    from yavin.app import app, settings

PLAYER = "player@example.com"
OTHER = "other@example.com"
SKY = "/koroks?x=0019&y=-1263&z=1419"
SKY_GOAL = "/koroks?x=-0091&y=-1241&z=1407"


class DirectionTests(unittest.TestCase):
    def test_compass_bearings_clockwise_from_north(self) -> None:
        for x, y, heading in (
            (0, 1, "&uarr; N (0°)"),
            (1, 1, "&nearr; NE (45°)"),
            (1, 0, "&rarr; E (90°)"),
            (1, -1, "&searr; SE (135°)"),
            (0, -1, "&darr; S (180°)"),
            (-1, -1, "&swarr; SW (225°)"),
            (-1, 0, "&larr; W (270°)"),
            (-1, 1, "&nwarr; NW (315°)"),
            (-1, 10, "&uarr; N (354°)"),
        ):
            with self.subTest(x=x, y=y):
                self.assertEqual(
                    koroks.directions((0, 0, 0), (x, y, 0)), f"{heading} · Same height"
                )

    def test_no_horizontal_direction(self) -> None:
        origin = (12, -40, -5)
        self.assertEqual(koroks.directions(origin, origin), "You're here")
        self.assertEqual(koroks.directions(origin, (12, -40, 3)), "8 m directly above")
        self.assertEqual(
            koroks.directions(origin, (12, -40, -20)), "15 m directly below"
        )


class KorokTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = os.path.join(directory, "yavin.db")
        db_app.init(path)
        self.enterContext(patch.object(settings, "database", path))
        self.enterContext(
            patch.dict(app.config, TESTING=True, SECRET_KEY=uuid.uuid4().hex)
        )
        self.db = db_app.YavinSqliteDatabase(path)
        self.addCleanup(self.db.close)
        self.db.user_permissions_set(PLAYER, ["koroks"])
        self.db.user_permissions_set(OTHER, ["admin"])
        self.client = app.test_client()
        self.sign_in(PLAYER)

    def sign_in(self, email: str) -> None:
        serializer = SecureCookieSessionInterface().get_signing_serializer(app)
        if serializer is None:
            self.fail("The test app requires a session signing key")
        self.client.set_cookie(
            app.config["SESSION_COOKIE_NAME"], serializer.dumps({"email": email})
        )

    def page(self, url: str) -> lxml.html.HtmlElement:
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return lxml.html.fromstring(response.data)

    def test_dashboard_and_initial_page(self) -> None:
        self.assertIn("/dashboard-card/koroks", self.page("/").xpath("//@hx-get"))
        card = self.page("/dashboard-card/koroks")
        self.assertEqual(card.xpath("//a/@href"), ["/koroks"])
        self.assertIn("0 of 1,000 seeds found", card.text_content())
        form = self.page("/koroks")
        self.assertEqual(form.xpath("//input[@required]/@name"), ["x", "y", "z"])
        self.assertFalse(form.xpath("//ol/li"))

    def test_resume_last_valid_search_per_player_across_sessions(self) -> None:
        self.page("/koroks?x=0&y=0&z=0")
        sky = self.page(SKY)
        for query in ("x=123", "x=0&y=bad&z=0"):
            self.assertEqual(self.client.get("/koroks?" + query).status_code, 400)

        self.sign_in(OTHER)
        self.assertFalse(self.page("/koroks").xpath("//ol/li"))
        self.page("/koroks?x=0019&y=-1263&z=0000")

        self.client = app.test_client()
        self.sign_in(PLAYER)
        resumed = self.page("/koroks")
        self.assertEqual(resumed.xpath("//input/@value"), ["0019", "-1263", "1419"])
        self.assertEqual(resumed.xpath("//ol/li/@id"), sky.xpath("//ol/li/@id"))
        self.sign_in(OTHER)
        self.assertEqual(self.page("/koroks").xpath("//ol/li[1]/@id"), ["HF43"])

    def test_resume_after_find_uses_goal_and_excludes_found(self) -> None:
        self.page("/koroks?x=3350&y=3668&z=0222")
        form = self.page("/koroks").get_element_by_id("EC03").xpath(".//form")[0]
        # The position is saved even if the player leaves before the redirect.
        self.assertEqual(self.client.post(form.get("action")).status_code, 302)
        resumed = self.page("/koroks")
        self.assertEqual(resumed.xpath("//input/@value"), ["2968", "3648", "0225"])
        self.assertEqual(resumed.xpath("//ol/li[1]/@id"), ["EC01"])
        self.assertNotIn("EC03", resumed.xpath("//ol/li/@id"))
        found = self.page(resumed.xpath("//nav/a[contains(.,'Found')]/@href")[0])
        self.assertEqual(found.xpath("//ol/li/@id"), ["EC03"])
        self.client.post(found.xpath("//ol/li//form/@action")[0], follow_redirects=True)
        self.assertEqual(
            self.page("/koroks").xpath("//input/@value"), ["2968", "3648", "0225"]
        )

    def test_full_data_and_nearest_starts_in_three_dimensions(self) -> None:
        self.assertEqual(len(koroks.KOROKS), 900)
        self.assertEqual(koroks.TOTAL, 1000)
        page = self.page(SKY)
        ids = page.xpath("//ol/li/@id")
        self.assertEqual(len(ids), 10)
        self.assertEqual(ids[0], "GSI04")
        first = page.get_element_by_id("GSI04")
        self.assertIn("0 m", first.text_content())
        self.assertIn("You're here", first.text_content())
        self.assertIn("0019, -1263, 1419", first.text_content())
        self.assertIn("-0091, -1241, 1407", first.text_content())
        self.assertIn("2 seeds", first.text_content())
        self.assertIn("Sky", first.xpath(".//a/@href")[0])
        distances = [math.dist((19, -1263, 1419), koroks.KOROKS[i].start) for i in ids]
        self.assertEqual(distances, sorted(distances))
        surface = self.page("/koroks?x=0019&y=-1263&z=0000")
        self.assertEqual(surface.xpath("//ol/li[1]/@id"), ["HF43"])
        self.assertNotIn("GSI04", surface.xpath("//ol/li/@id"))

    def test_directions_to_puzzle_start_from_saved_position(self) -> None:
        self.page("/koroks?x=0018&y=-1264&z=1409")
        source = self.client.get("/koroks").get_data(as_text=True)
        self.assertIn("&nearr; NE (45°) · 10 m above", source)
        self.assertIn("\u2197 NE (45°) · 10 m above", html.unescape(source))

    def test_mark_refreshes_coordinates_and_ranks_from_the_goal(self) -> None:
        page = self.page("/koroks?x=3350&y=3668&z=0222")
        self.assertEqual(page.xpath("//ol/li/@id")[:2], ["EC03", "UM02"])
        form = page.get_element_by_id("EC03").xpath(".//form")[0]
        response = self.client.post(
            form.get("hx-post"), headers={"HX-Request": "true"}, follow_redirects=True
        )
        goal = "/koroks?x=2968&y=3648&z=0225"
        self.assertEqual(response.history[0].location, goal)
        self.assertEqual(form.get("hx-replace-url"), goal)
        self.assertEqual(form.get("hx-target"), form.get("hx-select"))
        document = lxml.html.fromstring(response.data)
        (updated,) = document.cssselect(form.get("hx-select"))
        self.assertEqual(updated.xpath(".//input/@value"), ["2968", "3648", "0225"])
        ids = updated.xpath(".//ol/li/@id")
        self.assertNotIn("EC03", ids)
        self.assertEqual(ids[0], "EC01")
        first = updated.xpath(".//ol/li")[0].text_content()
        self.assertIn("116 m", first)
        self.assertIn("\u2192 E (72°) · 10 m below", first)

        # A single-location puzzle moves the next search to its marker too.
        next_url = updated.xpath(".//ol/li[1]//form/@action")[0]
        response = self.client.post(next_url, follow_redirects=True)
        self.assertEqual(response.history[0].location, "/koroks?x=3078&y=3683&z=0215")
        ids = lxml.html.fromstring(response.data).xpath("//ol/li/@id")
        self.assertFalse({"EC01", "EC03"}.intersection(ids))

    def test_mark_persists_per_player_without_double_count_and_undo(self) -> None:
        url = self.page(SKY).get_element_by_id("GSI04").xpath(".//form/@action")[0]
        for _ in range(2):
            response = self.client.post(url, data={"email": OTHER})
            self.assertEqual(response.location, SKY_GOAL)
        page = self.page(SKY_GOAL)
        self.assertEqual(len(page.xpath("//ol/li")), 10)
        self.assertNotIn("GSI04", page.xpath("//ol/li/@id"))
        self.assertIn("2 of 1,000 seeds found", page.text_content())
        self.assertIn("2 of 1,000", self.page("/dashboard-card/koroks").text_content())
        self.sign_in(OTHER)
        self.assertEqual(self.page(SKY).xpath("//ol/li[1]/@id"), ["GSI04"])
        self.sign_in(PLAYER)
        found = self.page(page.xpath("//nav/a[contains(.,'Found')]/@href")[0])
        self.assertEqual(found.xpath("//ol/li/@id"), ["GSI04"])
        undo = found.xpath("//ol/li//form/@action")[0]
        response = self.client.post(undo, follow_redirects=True)
        self.assertEqual(response.history[0].location, SKY_GOAL + "&found=1")
        self.assertIn("No finds yet", response.get_data(as_text=True))
        self.assertEqual(self.page(SKY).xpath("//ol/li[1]/@id"), ["GSI04"])

    def test_invalid_coordinates_and_updates(self) -> None:
        for query in ("x=0", "x=&y=1&z=2", "x=-1&y=NaN&z=2", "x=0&y=0&z=10000"):
            response = self.client.get("/koroks?" + query)
            self.assertEqual(response.status_code, 400)
            self.assertIn("whole numbers", response.get_data(as_text=True))
        for url in ("/koroks/unknown/found", "/koroks/GSI04/other"):
            self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(self.client.get("/koroks/GSI04/found").status_code, 405)
        self.assertEqual(self.db.koroks_found(PLAYER), set())

    def test_permissions_protect_reads_and_writes(self) -> None:
        self.sign_in("excluded@example.com")
        self.assertNotIn("/dashboard-card/koroks", self.page("/").xpath("//@hx-get"))
        self.assertFalse(self.page(SKY).xpath("//ol/li"))
        self.assertNotIn(
            "seeds found", self.page("/dashboard-card/koroks").text_content()
        )
        self.client.post("/koroks/GSI04/found")
        self.assertEqual(self.db.koroks_found("excluded@example.com"), set())

    def test_all_found(self) -> None:
        self.db.b(
            "insert into koroks_found values (:email, :id)",
            [{"email": PLAYER, "id": k} for k in koroks.KOROKS],
        )
        page = self.page(SKY)
        self.assertIn("You found every Korok seed!", page.text_content())
        self.assertIn("1,000 of 1,000", page.text_content())
        self.assertFalse(page.xpath("//ol/li"))
