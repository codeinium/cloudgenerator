FROM mwader/static-ffmpeg:7.1.1 AS ffmpeg
FROM python:3.12-slim-bookworm AS fonts
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core

FROM scratch AS function-package
COPY --from=ffmpeg /ffmpeg /bin/ffmpeg
COPY --from=ffmpeg /ffprobe /bin/ffprobe
COPY --from=fonts /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf /fonts/
COPY --from=fonts /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf /fonts/
COPY requirements.txt /
COPY app/ /
