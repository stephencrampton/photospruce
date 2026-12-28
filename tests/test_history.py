import io
import json
import os
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from photospruce import db as storage
from photospruce import history, main, metrics
from photospruce.orchestration.resources import Resources


class HistoryTests(unittest.TestCase):
    def test_legacy_features_in_reports(self):
        fields = ("light", "spread", "cast", "noise", "edge", "clip")
        edit = {"features": dict.fromkeys(fields, 5), "after": dict.fromkeys(fields, 3)}
        self.assertIn("| noise | 5.0 | 3.0 |", history.measurements([edit]))

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = folder / "private"
        self.enterContext(
            patch.dict(os.environ, PHOTOSPRUCE_DATA_DIR=str(self.store), PHOTOSPRUCE_METRICS="1")
        )
        self.source = folder / "private-family-name.jpg"
        self.source.write_bytes(b"sensitive")
        self.args = SimpleNamespace(
            no_metrics=False, log_level="debug", independent=False, choose=None
        )

    def add_run(self):
        with metrics.session(self.args) as s:
            with metrics.measure(s) as samples, metrics.stage("faces"):
                pass
            metrics.record(
                s,
                self.source,
                "done",
                dict(method="original", scores={"original": 0}, error=str(self.source), score=0),
                False,
                samples,
            )
            metrics.record(s, self.source, "failed", {"error": str(self.source)}, False, {})
            metrics.finish(
                s,
                "finished",
                Resources(4, 2, 4096, "cpu", None, None, False),
                dict(processed=1, failed=1),
            )
            return s.id

    def test_comparison_export_and_privacy(self):
        a, b = self.add_run(), self.add_run()
        with closing(storage.connect()) as db:
            report = history.report(db, b, a)
            self.assertIn("Matched 1 successful inputs", report)
            self.assertIn("faces", report)
            self.assertNotIn(self.source.name, " ".join(db.iterdump()))
        events = (self.store / "events.jsonl").read_text()
        self.assertNotIn(self.source.name, events)
        self.assertEqual(
            [json.loads(x)["level"] for x in events.splitlines()][:4],
            ["INFO", "DEBUG", "ERROR", "INFO"],
        )
        for args in (
            ["metrics", "history"],
            ["metrics", "summary"],
            ["metrics", "compare", str(a), str(b)],
            ["metrics", "bottlenecks"],
            ["metrics", "export", "--format", "csv"],
            ["report", "--run", str(b)],
        ):
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(args), 0)
            self.assertTrue(out.getvalue())
        self.assertEqual(main(["metrics", "clear", "--yes"]), 0)
        self.assertFalse((self.store / "events.jsonl").exists())
        with closing(storage.connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM observations").fetchone()[0], 0)

    def test_disabled_and_unavailable(self):
        self.args.log_level = "off"
        self.args.no_metrics = True
        self.assertIsNone(self.add_run())
        self.assertFalse(self.store.exists())
        self.store.touch()
        self.args.no_metrics = False
        self.args.log_level = "info"
        with redirect_stderr(io.StringIO()) as errors:
            self.assertIsNone(self.add_run())
        self.assertIn("unavailable", errors.getvalue())
