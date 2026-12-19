# syntax=docker/dockerfile:1
FROM python:3.12-slim AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir build && python -m build --wheel --outdir /dist

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --create-home --uid 10001 auditor
COPY --from=build /dist/*.whl /tmp/
RUN pip install --no-cache-dir /tmp/*.whl && rm /tmp/*.whl \
    && mkdir /reports && chown auditor:auditor /reports
USER auditor
WORKDIR /reports
# Examples:
#   docker run --rm -v "$PWD/reports:/reports" site-auditor audit https://example.com/ --json report.json --html report.html
#   docker run --rm -p 8104:8104 site-auditor demo --serve --host 0.0.0.0 --out /reports
#   (then open http://localhost:8104/report.html)
EXPOSE 8104
ENTRYPOINT ["site-auditor"]
CMD ["--help"]
