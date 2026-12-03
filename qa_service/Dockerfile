# The QA service. Build with this directory as the context:
#   docker build --build-arg QA_FRAMEWORK_COMMIT="$(git rev-parse HEAD)" -t qa-service:latest qa_service
# The base is pinned by tag. To pin by digest, replace the tag with
#   python:3.12-slim@sha256:<digest>   (docker buildx imagetools inspect python:3.12-slim)
FROM python:3.12-slim

# The template commit this image was built from; the view's footer compares it with the board's.
ARG QA_FRAMEWORK_COMMIT=""

# The in-container paths are fixed here, so `docker run` needs no -e. The host side is mounted onto them.
ENV QA_LISTEN=0.0.0.0:8080 \
    QA_PROJECTS_DIR=/etc/qa-service/projects \
    QA_SECRETS_DIR=/etc/qa-service/secrets \
    QA_DATA_DIR=/var/lib/qa-service \
    QA_FRAMEWORK_COMMIT=${QA_FRAMEWORK_COMMIT} \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --gid 10001 qa \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin qa

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt

COPY qa/ ./qa/
COPY bin/qa-service bin/qa-healthcheck ./bin/
RUN ln -s /app/bin/qa-service /usr/local/bin/qa-service \
 && ln -s /app/bin/qa-healthcheck /usr/local/bin/qa-healthcheck

EXPOSE 8080
# Numeric, so an orchestrator can see that the service is not root.
USER 10001:10001

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 CMD ["qa-healthcheck"]

# Exec form. Run with --init (see examples/docker-run.sh), PID 1 is the init, which passes signals on to the service.
ENTRYPOINT ["qa-service", "serve"]
