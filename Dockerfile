FROM python:3.11-slim

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
RUN pip install --no-cache-dir . \
    && apt-get update && apt-get install -y --no-install-recommends libatomic1 tesseract-ocr tesseract-ocr-eng \
    && python -m playwright install --with-deps --only-shell chromium \
    && apt-get clean \
    && useradd --system --user-group --create-home campaign
ENV HOME=/home/campaign
ENV PYTHONUNBUFFERED=1
CMD ["sh", "-ec", "if [ -n \"${RAILWAY_VOLUME_MOUNT_PATH:-}\" ]; then install -d -m 700 -o campaign -g campaign \"$RAILWAY_VOLUME_MOUNT_PATH/campaign\"; fi; exec setpriv --reuid=campaign --regid=campaign --init-groups campaign-mcp serve-http"]
