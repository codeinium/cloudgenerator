import json
import os
import time
from datetime import datetime, timezone
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, url_for

from cloud import Cloud


STATUSES = {
    "queued": "В очереди",
    "working": "В обработке",
    "done": "Успешно завершено",
    "failed": "Ошибка",
}


def create_app(cloud=None, role=None, pipeline=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 48 * 1024
    cloud = cloud or Cloud()
    role = role or os.environ["APP_ROLE"]

    if role == "worker":
        from worker import Pipeline, process

        pipeline = pipeline or Pipeline(cloud)

        @app.post("/")
        def receive():
            for message in request.get_json()["messages"]:
                payload = json.loads(message["details"]["message"]["body"])
                process(cloud, pipeline, payload)
            return "", 200

        @app.post("/recover")
        def recover():
            now = int(time.time())
            for job in cloud.jobs(active_only=True):
                if job["due"] + 90 < now and job["lease"] < now:
                    cloud.enqueue(job)
            return "", 200

        return app

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        return response

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.post("/jobs")
    def create_job():
        title = request.form.get("title", "").strip()
        video_url = request.form.get("video_url", "").strip()
        if not title or not video_url:
            return render_template("index.html", title=title, video_url=video_url,
                                   error="Заполните оба обязательных поля."), 400
        if len(title) > 250 or len(video_url) > 4096:
            return render_template("index.html", title=title, video_url=video_url,
                                   error="Сократите название до 250 символов или ссылку до 4096 символов."), 400

        job = dict(id=str(uuid4()), title=title, video_url=video_url, created=time.time_ns() // 1_000_000)
        cloud.enqueue(job)
        cloud.ensure_job(job)
        return redirect(url_for("jobs"), code=303)

    @app.get("/jobs")
    def jobs():
        return render_template("jobs.html", jobs=cloud.jobs(), statuses=STATUSES)

    @app.get("/jobs/<uuid:job_id>/download")
    def download(job_id):
        job = cloud.get_job(str(job_id))
        if not job or job["status"] != "done":
            abort(404)
        return redirect(cloud.download_url(str(job_id)), code=303)

    @app.template_filter("utc_time")
    def utc_time(milliseconds):
        return datetime.fromtimestamp(int(milliseconds) // 1000, tz=timezone.utc).strftime("%d.%m.%Y %H:%M:%S UTC")

    return app
