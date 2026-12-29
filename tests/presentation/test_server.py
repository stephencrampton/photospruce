import io
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from photospruce.constants import MODEL_LABELS
from photospruce.presentation.server import app
from tests.support import prediction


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
        with patch("photospruce.presentation.server.MAX_BYTES", 1):
            self.assertEqual(self.submit(self.data).status_code, 413)
        self.assertEqual(self.client.get("/jobs/unknown").status_code, 404)
        self.assertEqual(self.client.get("/", headers={"host": "example.com"}).status_code, 400)

    def test_bad_input_does_not_stop_queue(self):
        with self.assertLogs(level="ERROR"):
            bad = self.submit(b"bad").json()["id"]
            self.assertEqual(self.wait("/jobs/" + bad), "failed")
        good = self.submit(self.data).json()["id"]
        self.assertEqual(self.wait("/jobs/" + good), "done")

    @patch("photospruce.image.comparison.enhance_image")
    def test_web_comparison(self, predict):
        predict.side_effect = prediction
        response = self.client.post(
            "/jobs?extension=png&compare_models=true&strength=1",
            headers={"content-type": "application/octet-stream"},
            content=self.data,
        )
        path = "/jobs/" + response.json()["id"]
        self.assertEqual(self.wait(path), "done")
        data = self.client.get(path).json()
        self.assertEqual(data["models"], MODEL_LABELS)
        self.assertEqual(set(data["seconds"]), set(MODEL_LABELS))
        for key in ("before", "sheet", *MODEL_LABELS):
            response = self.client.get(path + "/" + key)
            self.assertEqual(response.status_code, 200)
            with Image.open(io.BytesIO(response.content)) as image:
                self.assertEqual(image.format, "PNG")
        for key in ("source", "after", "unknown"):
            self.assertEqual(self.client.get(path + "/" + key).status_code, 404)

    def test_2x_download(self):
        upload = self.client.post(
            "/jobs?extension=png&preset=pop&upscale=true",
            headers={"Content-Type": "application/octet-stream"},
            content=self.data,
        )
        path = "/jobs/" + upload.json()["id"]
        self.assertEqual(self.wait(path), "done")
        with Image.open(io.BytesIO(self.client.get(path + "/after").content)) as result:
            self.assertEqual(result.size, (256, 128))
            self.assertEqual(result.getchannel("A").getextrema(), (125, 125))
