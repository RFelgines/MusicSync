"""Tests hors ligne : python -m unittest test_musicsync"""

import tempfile
import unittest
from pathlib import Path

import musicsync
from matching import DOUBT, SURE, Track, base_words, compare, video_reading


def t(i, title, artist="The Examples", duration=200):
    return Track(i, title, (artist,), duration)


class Matching(unittest.TestCase):
    def level(self, a, b):
        return compare(a, b)[0]

    def test_same_recording(self):
        for other in ("Blue Morning Train", "Blue Morning Train - Remastered 2011", "Blue Morning Train (feat. Guest Singer)",
                      "Blue Morning Train (Radio Edit)", "Blue Morning Train (Official Video)"):
            self.assertEqual(SURE, self.level(t("a", "Blue Morning Train"), t("b", other)), other)

    def test_versions_are_not_sure(self):
        for other in ("Blue Morning Train (Live)", "Blue Morning Train - Remix", "Blue Morning Train (Acoustic Version)",
                      "Blue Morning Train (Sped Up)"):
            self.assertEqual(DOUBT, self.level(t("a", "Blue Morning Train"), t("b", other)), other)

    def test_duration_artist_numbers(self):
        self.assertEqual(DOUBT, self.level(t("a", "Paper Lantern"), t("b", "Paper Lantern", duration=300)))
        self.assertIsNone(self.level(t("a", "Margot", "Jean Exemple"), t("b", "Margot", "Autre", 100)))
        self.assertIsNone(self.level(t("a", "Sonata No 1"), t("b", "Sonata No 2")))

    def test_cyrillic_and_accents(self):
        self.assertEqual(SURE, self.level(t("a", "Песенка", "Группа"), t("b", "Песенка", "Группа")))
        self.assertIsNone(self.level(t("a", "Песенка", "Группа"), t("b", "Тропинка", "Группа")))
        self.assertEqual(SURE, self.level(t("a", "Été lointain", "Jean Exemple"), t("b", "Ete Lointain", "Jean Exemple")))

    def test_video_from_unrelated_channel(self):
        video = t("a", "The Samples - Glass Harbor (lyrics)", "some channel", 160)
        self.assertEqual(SURE, self.level(video, t("b", "Glass Harbor", "The Samples", 158)))
        self.assertIsNone(video_reading(t("c", "Margot - Remastered 2011")))

    def test_two_videos_of_same_artist_differ(self):
        a = t("a", "Demo Band - First Song", "Demo Band", 186)
        self.assertIsNone(self.level(a, t("b", "Demo Band - Other Tune", "Demo Band", 186)))
        video = t("c", "Sample Duo - Foxtrot (Official Audio) (feat. Guest)", "Sample Duo", 237)
        self.assertEqual(SURE, self.level(video, t("d", "Foxtrot", "Sample Duo", 238)))
        self.assertIn("foxtrot", base_words(video))

    def test_youtube_video_title(self):
        self.assertEqual(SURE, self.level(t("a", "Blue Morning Train"), t("b", "The Examples - Blue Morning Train")))


class Fake:
    def __init__(self, catalog=()):
        self.catalog, self.added = list(catalog), []

    def search(self, wanted):
        return self.catalog

    def like(self, track_id):
        self.added.append(track_id)


class Sync(unittest.TestCase):
    def test_union_without_duplicates(self):
        libraries = {"Deezer": [t("d1", "Blue Morning Train")],
                     "Spotify": [t("s1", "Blue Morning Train"), t("s2", "Northern Lights")],
                     "YouTube Music": []}
        backends = {"Deezer": Fake([t("d2", "Northern Lights")]), "Spotify": Fake(),
                    "YouTube Music": Fake([t("y1", "Blue Morning Train"), t("y2", "Northern Lights")])}
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            plan = musicsync.make_plan(libraries, backends, state, progress=lambda *_: None)
            self.assertEqual({("Deezer", "d2"), ("YouTube Music", "y1"), ("YouTube Music", "y2")},
                             {(e["destination"], e["candidate"]["id"]) for e in plan["add"]})
            self.assertEqual([], plan["check"] + plan["missing"])
            done, failed = musicsync.apply_plan(plan, backends, libraries, state, None, set(), progress=lambda *_: None)
            self.assertEqual((3, 0), (done, failed))
            self.assertEqual(["d2"], backends["Deezer"].added)
            self.assertEqual([], backends["Spotify"].added)

    def test_unavailable_like_gets_replacement_and_is_kept(self):
        libraries = {"Deezer": [t("old", "Blue Morning Train")]}
        backend = Fake([t("new", "Blue Morning Train")])
        backend.unavailable = {"old"}
        with tempfile.TemporaryDirectory() as folder:
            plan = musicsync.make_plan(libraries, {"Deezer": backend}, Path(folder), progress=lambda *_: None)
            self.assertEqual(["new"], [e["candidate"]["id"] for e in plan["add"]])
            self.assertEqual("remplacement à ajouter", plan["unavailable"][0]["status"])

    def test_spreadsheet_formulas_are_neutralised(self):
        self.assertEqual("'=1+1", musicsync.cell("=1+1"))
        self.assertEqual("Blue Morning Train", musicsync.cell("Blue Morning Train"))

    def test_old_track_removed_only_once_replacement_is_liked(self):
        old, new = t("old", "Blue Morning Train"), t("new", "Blue Morning Train")

        class Library(Fake):
            removed: list = []
            items = [old]

            def liked(self):
                return self.items

            def unlike(self, track_id):
                self.removed.append(track_id)

        backend = Library([new])
        backend.unavailable = {"old"}
        with tempfile.TemporaryDirectory() as folder:
            plan = musicsync.make_plan({"Deezer": [old]}, {"Deezer": backend}, Path(folder), progress=lambda *_: None)
            quiet = lambda *_: None
            self.assertEqual((0, 0), musicsync.remove_replaced(plan, {"Deezer": backend}, Path(folder), set(), quiet))
            backend.items = [old, new]
            self.assertEqual((1, 0), musicsync.remove_replaced(plan, {"Deezer": backend}, Path(folder), set(), quiet))
            self.assertEqual(["old"], backend.removed)

    def test_other_performer_replacement_needs_approval(self):
        libraries = {"Deezer": [t("old", "The Old Ballad", "First Choir", 200)]}
        backend = Fake([t("new", "The Old Ballad", "Second Choir", 150)])
        backend.unavailable = {"old"}
        with tempfile.TemporaryDirectory() as folder:
            plan = musicsync.make_plan(libraries, {"Deezer": backend}, Path(folder), progress=lambda *_: None)
            self.assertEqual([], plan["add"])
            self.assertEqual(["new"], [e["candidate"]["id"] for e in plan["check"]])

    def test_near_match_is_not_added_without_approval(self):
        libraries = {"Deezer": [t("d1", "Paper Lantern")], "Spotify": [t("s1", "Paper Lantern (Live)")]}
        backends = {"Deezer": Fake(), "Spotify": Fake()}
        with tempfile.TemporaryDirectory() as folder:
            plan = musicsync.make_plan(libraries, backends, Path(folder), progress=lambda *_: None)
            self.assertEqual([], plan["add"])
            self.assertEqual(2, len(plan["check"]))
            self.assertEqual([], plan["present"])


if __name__ == "__main__":
    unittest.main()
