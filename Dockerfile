FROM mwader/static-ffmpeg:7.1.1 AS ffmpeg
FROM python:3.12-slim-bookworm AS dependencies
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core
COPY requirements.txt /build/requirements.txt
# Keep the three AWS-compatible API models used at runtime within the ZIP limit.
RUN pip install --no-cache-dir --no-compile --target /dependencies -r /build/requirements.txt \
    && find /dependencies/botocore/data -mindepth 1 -maxdepth 1 -type d \
         ! -name dynamodb ! -name s3 ! -name sqs -exec rm -rf {} +

FROM scratch AS function-package
COPY --from=ffmpeg /ffmpeg /bin/ffmpeg
COPY --from=ffmpeg /ffprobe /bin/ffprobe
COPY --from=dependencies /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf /fonts/
COPY --from=dependencies /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf /fonts/
COPY --from=dependencies /dependencies/ /
COPY app/ /
