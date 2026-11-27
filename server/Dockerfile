# Katie AI Studio — processing server (FFmpeg + local Whisper + Claude planner)
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fontconfig curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Brand fonts (SIL Open Font Licence) for burned-in captions and titles
RUN mkdir -p /app/fonts \
 && curl -fsSL -o "/app/fonts/PlayfairDisplay.ttf" "https://github.com/google/fonts/raw/main/ofl/playfairdisplay/PlayfairDisplay%5Bwght%5D.ttf" \
 && curl -fsSL -o "/app/fonts/PlayfairDisplay-Italic.ttf" "https://github.com/google/fonts/raw/main/ofl/playfairdisplay/PlayfairDisplay-Italic%5Bwght%5D.ttf" \
 && curl -fsSL -o "/app/fonts/Inter.ttf" "https://github.com/google/fonts/raw/main/ofl/inter/Inter%5Bopsz%2Cwght%5D.ttf" \
 && cp /app/fonts/*.ttf /usr/local/share/fonts/ && fc-cache -f

# Download the speech model at build time so the first video isn't slow
ARG WHISPER_MODEL=small.en
ENV WHISPER_MODEL=${WHISPER_MODEL} HF_HOME=/app/models
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('${WHISPER_MODEL}', device='cpu', compute_type='int8')"

COPY app ./app
ENV DATA_DIR=/data FONTS_DIR=/app/fonts PYTHONUNBUFFERED=1
EXPOSE 8080
# --no-access-log: signed video links carry tokens in the query string; keep them out of logs
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--timeout-keep-alive", "75", "--no-access-log"]
