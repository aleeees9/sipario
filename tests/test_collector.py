import datetime as dt, json, pathlib, sys, tempfile, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from collector import outputs, util
from collector.run import merge


def e(title, start, end=None, venue="Teatro Massimo", city="cagliari", **k):
    return {**dict(title=title, start=start, end=end or start, venue=venue, city=city, genre="teatro", sessions=[], status="", official=False,
                   place="", url="https://x.it/" + title.replace(" ", ""), source_name="x", sid="x"), **k}


class T(unittest.TestCase):
    def test_ranges(self):
        for text, want in {"19 Nov 2026 &ndash; 16 Jan 2027": ("2026-11-19", "2027-01-16"), "9 – 24 Dec 2026": ("2026-12-09", "2026-12-24"),
                           "24 gennaio 2027": ("2027-01-24", "2027-01-24"), "Thursday 14th January 2027": ("2027-01-14", "2027-01-14"),
                           "26 Nov–09 Jan 2028": ("2027-11-26", "2028-01-09"), "18–24 December 2026": ("2026-12-18", "2026-12-24"),
                           "15 Jan&ndash;29 Jan 2027": ("2027-01-15", "2027-01-29"), "January – July 2027": None}.items():
            self.assertEqual(util.parse_range(text), want, text)

    def test_year_guess(self):
        t = dt.date(2026, 12, 24)
        self.assertEqual(util.next_date(22, 1, t), dt.date(2027, 1, 22))
        self.assertEqual(util.next_date(22, 12, t), dt.date(2026, 12, 22))

    def test_year_from_weekday(self):
        t = dt.date(2026, 12, 24)
        self.assertEqual(util.year_by_weekday("gio", 23, 12, t), 2027)  # Giselle
        self.assertEqual(util.year_by_weekday("mar", 22, 12, t), 2026)  # Schiaccianoci
        self.assertEqual(util.year_by_weekday("merc", 24, 6, t), 2026)

    def test_sessions(self):
        s = "martedì 22 dicembre alle ore 20; mercoledì 23 dicembre alle ore 15.30 e alle ore 20.30; giovedì 24 dicembre alle ore 11."
        self.assertEqual(util.sessions_from_text(s, "2026-12-22", "2026-12-24"),
                         ["2026-12-22T20:00", "2026-12-23T15:30", "2026-12-23T20:30", "2026-12-24T11:00"])

    def test_merge(self):
        a = e("Lo schiaccianoci – Istanbul State Opera and Ballet", "2026-12-22", "2026-12-24", "Teatro Lirico di Cagliari", official=True)
        b = e("Lo schiaccianoci - Opera e Balletto di Stato di Istanbul", "2026-12-22", "2026-12-24", "Teatro Lirico")
        self.assertEqual(len(merge([a, b])), 1)
        self.assertEqual(len(merge([e("Luca Ravenna", "2027-02-15"), e("Luca Ravenna", "2027-02-13", city="sassari")])), 2)
        self.assertEqual(len(merge([e("COBO : Comedy Shutdown", "2027-02-07"), e("Double Trouble : Richard Blackwood", "2027-02-07")])), 2)
        z = [e(t + " – Wolfgang Amadeus Mozart", "2027-04-09", "2027-04-17") for t in ("Die Zauberflöte", "Il flauto magico")]
        self.assertEqual(len(merge(z)), 1)
        self.assertEqual(len(merge([e("Tosca", "2027-02-04"), e("Tosca", "2027-02-07")])), 2)

    def test_genres(self):
        self.assertEqual(util.classify("Lo schiaccianoci"), "danza")
        self.assertEqual(util.classify("Panpers - Terapia di coppia"), "comicita")
        self.assertEqual(util.classify("Parliamo d’opera: Alcina"), "incontro")
        self.assertIsNone(util.classify("Aperitivo in centro"))
        self.assertEqual(util.classify("Mostra fotografica di Nabil Boutros"), "mostre")
        self.assertEqual(util.classify("Mostra mercato dell'artigianato"), "feste")
        self.assertIsNone(util.classify("Cena sociale", "vicino alla mostra"))
        self.assertEqual(util.parse_range("16 luglio al 17 gennaio 2027"), ("2026-07-16", "2027-01-17"))

    def test_ics(self):
        ev = e("Prova, con; segni " + "à" * 80, "2026-12-28", sessions=["2026-12-28T21:00"], id="abc", links=[{"name": "x", "url": "https://x.it"}])
        out = outputs.ics("x", "Europe/Rome", [ev])
        self.assertIn("DTSTART;TZID=Europe/Rome:20261228T210000", out)
        self.assertTrue(all(len(l.encode()) <= 75 for l in out.split("\r\n")))
        self.assertIn("Prova\\, con\\; segni", out.replace("\r\n ", ""))

    def test_digest_escapes(self):
        p = pathlib.Path(tempfile.mkdtemp()) / "d.md"
        ev = e("Ciao @tizio <img> [x](y)", "2027-01-10", watch=True, links=[{"name": "x", "url": "https://x.it"}])
        outputs.write_digest(p, [{"id": "cagliari", "name": "Cagliari"}], [ev], [ev], [], dt.date(2026, 12, 24))
        t = p.read_text()
        self.assertNotIn("@tizio", t)
        self.assertNotIn("<img>", t)
        outputs.write_digest(p, [], [], [], [], dt.date(2026, 12, 24))
        self.assertFalse(p.exists())

    def test_novelty_and_outage(self):
        """Giorno 1 base, giorno 2 fonte vuota/in errore, giorno 3 ricompare: niente finte novità; un titolo inedito sì."""
        from collector import run
        root = pathlib.Path(tempfile.mkdtemp())
        (root / "cities.json").write_text(json.dumps({"watch": [], "cities": [{"id": "cagliari", "name": "Cagliari", "country": "IT", "tz": "Europe/Rome", "sources": [
            {"type": "a", "name": "A", "url": "https://a"}, {"type": "b", "name": "B", "url": "https://b"}]}]}))
        far = (dt.date.today() + dt.timedelta(days=90)).isoformat()
        keys = ("title", "start", "end", "venue", "place", "url", "genre", "sessions", "status", "official")
        mk = lambda t: {k: v for k, v in e(t, far).items() if k in keys}
        state = {}

        def reader(k):
            def f(*_):
                if state[k] is None:
                    raise OSError("giù")
                return [mk(t) for t in state[k]]
            return f
        keep = {k: getattr(run, k) for k in ("ROOT", "DATA", "CACHE", "RAW", "READERS")}
        run.ROOT, run.DATA, run.CACHE, run.RAW = root, root / "site/data/events.json", root / "cache.json", root / "raw.json"
        run.READERS = {"a": reader("a"), "b": reader("b")}
        try:
            def day(a, b):
                state.update(a=a, b=b)
                run.main()
                d = json.loads(run.DATA.read_text())
                return {x["title"] for x in d["events"]}, {x["title"] for x in d["events"] if x["added"]}
            self.assertEqual(day(["Amleto"], ["Zelig"]), ({"Amleto", "Zelig"}, set()))
            self.assertEqual(day([], None), ({"Zelig"}, set()))
            self.assertEqual(day(["Amleto", "Macbeth"], ["Zelig"]), ({"Amleto", "Macbeth", "Zelig"}, {"Macbeth"}))
        finally:
            for k, v in keep.items():
                setattr(run, k, v)


if __name__ == "__main__":
    unittest.main()
