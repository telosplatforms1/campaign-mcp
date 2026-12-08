FROM python:3.11-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --system --user-group --no-create-home campaign
ENV PYTHONUNBUFFERED=1
CMD ["sh", "-ec", "if [ -n \"${RAILWAY_VOLUME_MOUNT_PATH:-}\" ]; then install -d -m 700 -o campaign -g campaign \"$RAILWAY_VOLUME_MOUNT_PATH/campaign\"; fi; exec setpriv --reuid=campaign --regid=campaign --init-groups campaign-mcp serve-http"]
