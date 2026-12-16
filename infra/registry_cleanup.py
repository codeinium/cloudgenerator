"""Delete images from the registry created by this Terraform state."""

import json
import os
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


REGISTRY_API = "https://container-registry.api.cloud.yandex.net/container-registry/v1/images"
OPERATION_API = "https://operation.api.cloud.yandex.net/operations"


def request(url, method="GET"):
    req = Request(url, method=method, headers={"Authorization": f'Bearer {os.environ["YC_TOKEN"]}'})
    with urlopen(req, timeout=20) as response:
        return json.load(response)


def delete_image(image_id):
    try:
        operation = request(f"{REGISTRY_API}/{image_id}", "DELETE")
    except HTTPError as error:
        if error.code == 404:
            return
        raise
    deadline = time.monotonic() + 180
    while not operation.get("done") and time.monotonic() < deadline:
        time.sleep(2)
        operation = request(f'{OPERATION_API}/{operation["id"]}')
    if not operation.get("done") or operation.get("error"):
        raise RuntimeError(f"Image deletion failed for {image_id}")


def main(registry_id):
    while True:
        params = urlencode({"registryId": registry_id, "pageSize": 100})
        page = request(f"{REGISTRY_API}?{params}")
        images = page.get("images", [])
        if not images:
            return
        for image in images:
            delete_image(image["id"])


if __name__ == "__main__":
    main(sys.argv[1])
