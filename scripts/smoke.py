"""Run the nine assignment scenarios against a deployed HTTPS URL."""

import argparse
import re
import time
from datetime import datetime, timezone
from html import unescape
from urllib.parse import urljoin

import requests


ROWS = re.compile(r'<li class="job" data-job-id="([^"]+)" data-status="([^"]+)">(.*?)</li>', re.S)
PENDING = {"queued", "working"}
TIME_FORMAT = "%d.%m.%Y %H:%M:%S UTC"


class Smoke:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.http = requests.Session()
        self.label = f"Проверка {int(time.time())}"

    def request(self, method, path, **kwargs):
        return self.http.request(method, self.base + path, timeout=30, **kwargs)

    def list(self):
        page = self.request("GET", "/jobs")
        page.raise_for_status()
        return {job_id: (status, unescape(detail)) for job_id, status, detail in ROWS.findall(page.text)}

    def submit(self, url, title):
        previous = set(self.list())
        response = self.request("POST", "/jobs", data={"video_url": url, "title": title}, allow_redirects=False)
        assert response.status_code == 303 and response.headers["Location"] == "/jobs", response.status_code
        found = [(job_id, row) for job_id, row in self.list().items() if job_id not in previous and title in row[1]]
        assert len(found) == 1, title
        return found[0]

    def wait(self, expected, seconds=1200):
        deadline = time.monotonic() + seconds
        saw_working = set()
        while time.monotonic() < deadline:
            rows = self.list()
            for job_id, wanted in expected.items():
                status, detail = rows[job_id]
                if status == "working":
                    saw_working.add(job_id)
                if status == "failed" and wanted != "failed":
                    raise AssertionError((job_id, detail))
            if all(rows[job_id][0] == wanted for job_id, wanted in expected.items()):
                return rows, saw_working
            time.sleep(3)
        raise TimeoutError({job_id: self.list()[job_id] for job_id in expected})

    def run(self, first_url, second_url, unavailable):
        home = self.request("GET", "/")
        assert home.ok and "Создать конспект" in home.text
        before = len(self.list())
        for fields in ({"title": "Без ссылки", "video_url": ""}, {"title": "", "video_url": first_url}):
            response = self.request("POST", "/jobs", data=fields)
            assert response.status_code == 400 and "Заполните оба обязательных поля" in response.text
        assert len(self.list()) == before
        print("TC-NEG-02 OK", flush=True)

        first, (status, detail) = self.submit(first_url, f"{self.label} · Лекция № 1")
        assert status in PENDING and first_url in detail
        timestamp = re.search(r"<time>([^<]+)", detail)[1]
        created = datetime.strptime(timestamp, TIME_FORMAT).replace(tzinfo=timezone.utc)
        assert abs((datetime.now(timezone.utc) - created).total_seconds()) < 60
        print("TC-POS-01 OK", flush=True)

        second, (status, _) = self.submit(second_url, f"{self.label} · Лекция № 2")
        assert first != second and status in PENDING
        rows = self.list()
        assert rows[first][0] in PENDING and rows[second][0] in PENDING
        print("TC-POS-04, TC-POS-06 OK", flush=True)

        invalid, _ = self.submit("invalid-url", f"{self.label} · Некорректная ссылка")
        missing, _ = self.submit(unavailable, f"{self.label} · Недоступное видео")
        rows, working = self.wait({first: "done", second: "done", invalid: "failed", missing: "failed"})
        assert working.intersection({first, second})
        print("TC-POS-05 OK", flush=True)

        assert "Некорректная ссылка" in rows[invalid][1]
        assert "по публичной ссылке Яндекс Диска недоступен" in rows[missing][1]
        print("TC-NEG-01, TC-NEG-03 OK", flush=True)

        assert len(rows) == before + 4
        ids = list(rows)
        order = [ids.index(key) for key in (missing, invalid, second, first)]
        assert order == sorted(order)
        for job_id, (status, detail) in rows.items():
            assert (f"/jobs/{job_id}/download" in detail) == (status == "done")
        print("TC-POS-02 OK", flush=True)

        download = self.request("GET", f"/jobs/{first}/download", allow_redirects=False)
        assert download.status_code == 303 and download.headers["Location"].startswith("https://")
        signed = urljoin(self.base, download.headers["Location"])
        pdf = self.http.get(signed, timeout=30)
        pdf.raise_for_status()
        assert pdf.content.startswith(b"%PDF-") and "application/pdf" in pdf.headers["Content-Type"]
        assert '.pdf"' in pdf.headers["Content-Disposition"]
        unsigned = self.http.get(signed.split("?", 1)[0], timeout=30)
        assert unsigned.status_code in (401, 403)
        target = f"proof-{first}.pdf"
        with open(target, "wb") as file:
            file.write(pdf.content)
        assert self.request("GET", f"/jobs/{missing}/download").status_code == 404
        print(f"TC-POS-03 OK · {target}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site_url")
    parser.add_argument("first_mp4")
    parser.add_argument("second_mp4")
    parser.add_argument("unavailable")
    arguments = parser.parse_args()
    Smoke(arguments.site_url).run(arguments.first_mp4, arguments.second_mp4, arguments.unavailable)
