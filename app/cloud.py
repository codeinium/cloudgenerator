import json
import os

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


class Cloud:
    def __init__(self):
        session = boto3.Session(
            aws_access_key_id=os.environ["S3_ACCESS_KEY"],
            aws_secret_access_key=os.environ["S3_SECRET_KEY"],
            region_name="ru-central1",
        )
        config = Config(
            retries={"total_max_attempts": 2},
            connect_timeout=3,
            read_timeout=12,
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            s3={"addressing_style": "path"},
        )
        self.s3 = session.client("s3", endpoint_url="https://storage.yandexcloud.net", config=config)
        self.sqs = session.client("sqs", endpoint_url="https://message-queue.api.cloud.yandex.net", config=config)
        self.table = session.resource("dynamodb", endpoint_url=os.environ["DOCUMENT_API"], config=config).Table(
            os.environ["TABLE_NAME"]
        )
        self.bucket = os.environ["BUCKET"]
        self.queue = os.environ["QUEUE_URL"]

    def enqueue(self, job, delay=0):
        payload = {key: job[key] for key in ("id", "title", "video_url")}
        payload["created"] = int(job["created"])
        self.sqs.send_message(QueueUrl=self.queue, MessageBody=json.dumps(payload), DelaySeconds=delay)

    def put_if(self, job, condition, **options):
        try:
            self.table.put_item(Item=job, ConditionExpression=condition, **options)
        except ClientError as error:
            if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            return False
        return True

    def ensure_job(self, payload):
        self.put_if(dict(payload, status="queued", stage="extract", version=0,
                         attempts=0, lease=0, due=0), "attribute_not_exists(id)")

    def get_job(self, job_id):
        return self.table.get_item(Key={"id": job_id}, ConsistentRead=True).get("Item")

    def jobs(self, active_only=False):
        args = {"ConsistentRead": True}
        if active_only:
            args.update(
                FilterExpression="#status IN (:queued, :working)",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={":queued": "queued", ":working": "working"},
            )
        jobs = []
        while True:
            page = self.table.scan(**args)
            jobs.extend(page["Items"])
            cursor = page.get("LastEvaluatedKey")
            if not cursor:
                return sorted(jobs, key=lambda job: (job["created"], job["id"]), reverse=True)
            args["ExclusiveStartKey"] = cursor

    def replace_job(self, job, previous):
        return self.put_if(job, "#version = :previous",
                           ExpressionAttributeNames={"#version": "version"},
                           ExpressionAttributeValues={":previous": previous})

    def put_object(self, key, body, content_type, **kwargs):
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=body, ContentType=content_type, **kwargs)

    def read_text(self, key):
        body = self.s3.get_object(Bucket=self.bucket, Key=key)["Body"]
        with body:
            return body.read().decode("utf-8")

    def delete_object(self, key):
        self.s3.delete_object(Bucket=self.bucket, Key=key)

    def download_url(self, job_id):
        return self.s3.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": f"pdf/{job_id}.pdf"}, ExpiresIn=300,
        )
