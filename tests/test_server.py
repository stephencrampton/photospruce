import io
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from photospruce.cli import main
from photospruce.server import app


class LocalAPITests(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(TestClient(app, base_url="http://localhost"))
        buf = io.BytesIO()
        Image.new("RGBA", (128, 64), (50, 60, 70, 125)).save(buf, format="PNG")
        self.data = buf.getvalue()

    def submit(self, content, **kwargs):
        return self.client.post(
            "/jobs?extension=png&preset=natural&preview=64",
            headers={"Content-Type": "application/octet-stream", **kwargs},
            content=content,
        )

    def wait(self, path):
        for _ in range(200):
            result = self.client.get(path).json()
            if result["status"] in ("done", "failed"):
                return result["status"]
            time.sleep(0.01)
        self.fail("worker timed out")

    @patch("photospruce.server.main")
    def test_web_command(self, serve):
        self.assertEqual(main(["web"]), 0)
        serve.assert_called_once_with()

    def test_logo(self):
        self.assertIn('src="/logo.svg"', self.client.get("/").text)
        logo = self.client.get("/logo.svg")
        self.assertEqual(logo.status_code, 200)
        self.assertEqual(logo.headers["content-type"], "image/svg+xml")
        self.assertIn("<svg", logo.text)

    def test_local_viewer_and_download(self):
        page = self.client.get("/")
        self.assertIn("PhotoSpruce", page.text)
        upload = self.submit(self.data)
        self.assertEqual(upload.status_code, 202)
        path = "/jobs/" + upload.json()["id"]
        self.assertEqual(self.wait(path), "done")
        for endpoint in ("/before", "/after"):
            response = self.client.get(path + endpoint)
            self.assertEqual(response.headers["cache-control"], "no-store")
            with Image.open(io.BytesIO(response.content)) as result:
                self.assertEqual(result.size, (64, 32))
                self.assertEqual(result.getpixel((0, 0))[3], 125)

    def test_reject_origin_and_invalid_uploads(self):
        self.assertEqual(self.submit(self.data, Origin="https://example.com").status_code, 403)
        self.assertEqual(self.submit(b"").status_code, 400)
        with patch("photospruce.server.MAX_BYTES", 1):
            self.assertEqual(self.submit(self.data).status_code, 413)
        self.assertEqual(self.client.get("/jobs/unknown").status_code, 404)
        self.assertEqual(self.client.get("/", headers={"host": "example.com"}).status_code, 400)

    def test_bad_input_does_not_stop_queue(self):
        with self.assertLogs(level="ERROR"):
            bad = self.submit(b"bad").json()["id"]
            self.assertEqual(self.wait("/jobs/" + bad), "failed")
        good = self.submit(self.data).json()["id"]
        self.assertEqual(self.wait("/jobs/" + good), "done")
