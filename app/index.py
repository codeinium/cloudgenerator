"""Yandex API Gateway and Cloud Functions trigger adapters."""

import base64
import json
from functools import lru_cache

from cloud import Cloud
from server import create_app


@lru_cache(maxsize=1)
def cloud():
    return Cloud()


@lru_cache(maxsize=1)
def web_app():
    return create_app(cloud())


def web(event, context):
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body)
    content_type = next((value for name, value in (event.get("headers") or {}).items()
                         if name.lower() == "content-type"), None)
    response = web_app().test_client(use_cookies=False).open(
        path=event["path"], method=event["httpMethod"], data=body, content_type=content_type,
        base_url="https://localhost",
    )
    return {"statusCode": response.status_code, "headers": dict(response.headers),
            "body": response.get_data(as_text=True), "isBase64Encoded": False}


def worker(event, context):
    from worker import Pipeline, process, recover

    for message in event["messages"]:
        if message["event_metadata"]["event_type"].endswith(".TimerMessage"):
            recover(cloud())
        else:
            payload = json.loads(message["details"]["message"]["body"])
            process(cloud(), Pipeline(cloud(), context.token["access_token"]), payload)
    return {"statusCode": 200, "body": "OK"}
