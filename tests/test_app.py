import json
import time
from decimal import Decimal
import unittest
from unittest.mock import Mock, patch

from cloud import Cloud
from server import create_app
from worker import JobError, Pipeline, process, recognize_text, split_text, valid_disk_link


class FakeCloud:
    def __init__(self):
        self.records = {}
        self.messages = []

    def enqueue(self, job, delay=0):
        self.messages.append((job.copy(), delay))

    def ensure_job(self, job):
        payload = {key: job[key] for key in ("id", "title", "video_url", "created")}
        self.records.setdefault(job["id"], dict(payload, status="queued", stage="extract",
                                                version=0, lease=0, attempts=0, due=0))

    def get_job(self, job_id):
        return self.records.get(job_id)

    def replace_job(self, job, previous):
        if self.records[job["id"]]["version"] != previous:
            return False
        self.records[job["id"]] = job.copy()
        return True

    def jobs(self):
        return sorted(self.records.values(), key=lambda job: job["created"], reverse=True)

    def download_url(self, job_id):
        return f"https://example.test/{job_id}.pdf?signed"


class FailingPipeline:
    def extract(self, job):
        raise JobError("Некорректная ссылка на видеофайл Яндекс Диска.")

    def cleanup(self, job):
        return {"stage": "terminal", "status": "failed"}, 0


class Tests(unittest.TestCase):
    def setUp(self):
        self.cloud = FakeCloud()
        self.client = create_app(self.cloud).test_client()

    def create(self, title="Лекция", video_url="invalid-url"):
        return self.client.post("/jobs", data={"title": title, "video_url": video_url})

    def test_queue_accepts_creation_timestamp_read_from_ydb(self):
        cloud = Cloud.__new__(Cloud)
        cloud.sqs = Mock()
        cloud.queue = "queue"
        cloud.enqueue({"id": "test", "title": "Лекция", "video_url": "link", "created": Decimal(1000)})
        message = json.loads(cloud.sqs.send_message.call_args.kwargs["MessageBody"])
        self.assertEqual(message["created"], 1000)

    def test_poll_accepts_submission_timestamp_read_from_ydb(self):
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.cloud_request = Mock()
        pipeline.cloud_request.return_value.json.return_value = {"done": False}
        job = {"operation": "op", "submitted": Decimal(100)}
        with patch("time.time", return_value=101.5):
            self.assertEqual(pipeline.poll(job), ({}, 30))

    def test_create_and_list_statuses(self):
        self.assertEqual(self.create(" ", "https://disk.yandex.ru/i/file").status_code, 400)
        self.assertEqual(self.create(video_url=" ").status_code, 400)
        self.assertFalse(self.cloud.jobs())
        with patch("time.time_ns", side_effect=[1000000000, 2000000000]):
            self.assertEqual(self.create("Первая").status_code, 303)
            response = self.create("Вторая <лекция>")
        self.assertEqual(response.headers["Location"], "/jobs")
        self.assertEqual(len(self.cloud.messages), 2)
        jobs = self.client.get("/jobs").get_data(as_text=True)
        self.assertLess(jobs.index("Вторая &lt;лекция&gt;"), jobs.index("Первая"))
        self.assertIn("В очереди", jobs)
        self.assertNotIn("Скачать PDF", jobs)

    def test_worker_stages_and_duplicate_delivery(self):
        self.create()
        payload, _ = self.cloud.messages.pop()
        process(self.cloud, FailingPipeline(), payload)
        self.assertEqual(self.cloud.get_job(payload["id"])["stage"], "cleanup")
        process(self.cloud, FailingPipeline(), payload)
        process(self.cloud, FailingPipeline(), payload)
        self.assertEqual(self.cloud.get_job(payload["id"])["status"], "failed")
        self.assertIn("Некорректная ссылка", self.client.get("/jobs").get_data(as_text=True))
        self.assertEqual(len(self.cloud.messages), 1)
        self.assertEqual(self.client.get(f'/jobs/{payload["id"]}/download').status_code, 404)

    def test_retry_delay_and_active_lease(self):
        class TransientPipeline:
            def extract(self, job):
                raise TimeoutError()

        self.create()
        payload, _ = self.cloud.messages.pop()
        with patch("time.time", return_value=100):
            process(self.cloud, TransientPipeline(), payload)
            job = self.cloud.get_job(payload["id"])
            self.assertEqual(job["due"], 130)
            self.assertEqual(job["attempts"], 1)
            process(self.cloud, TransientPipeline(), payload)
            self.assertEqual(self.cloud.get_job(payload["id"])["attempts"], 1)
            self.assertTrue(all(delay == 30 for _, delay in self.cloud.messages))
            job["lease"] = int(time.time()) + 500
            process(self.cloud, TransientPipeline(), payload)
            self.assertEqual(len(self.cloud.messages), 2)

    def test_pdf_link_only_after_success(self):
        self.create()
        job = self.cloud.jobs()[0]
        path = f'/jobs/{job["id"]}/download'
        self.assertEqual(self.client.get(path).status_code, 404)
        job["status"] = "done"
        self.assertIn("Скачать PDF", self.client.get("/jobs").get_data(as_text=True))
        response = self.client.get(path)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["Location"], self.cloud.download_url(job["id"]))

    def test_disk_url_and_recognition_formats(self):
        self.assertTrue(valid_disk_link("https://disk.yandex.ru/i/file"))
        self.assertFalse(valid_disk_link("https://disk.yandex.ru@example.test/i/file"))
        self.assertFalse(valid_disk_link("https://disk.yandex.ru/i/"))
        data = '''
          {"result":{"final":{"alternatives":[{"text":"пример"}]},"audioCursors":{"finalIndex":"0"}}}
          {"result":{"finalRefinement":{"finalIndex":"0","normalizedText":{"alternatives":[{"text":"Пример."}]}}}}
          {"result":{"final":{"alternatives":[{"text":"Дальше."}]},"audioCursors":{"finalIndex":"1"}}}
        '''
        self.assertEqual(recognize_text(data), "Пример. Дальше.")
        self.assertEqual(split_text("раз два три", 8), ["раз два", "три"])


if __name__ == "__main__":
    unittest.main()
