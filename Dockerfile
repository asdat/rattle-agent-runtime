FROM rust:1.92.0-slim AS compiler
WORKDIR /src
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
COPY . .
RUN python3 build.py

FROM python:3.13-slim
LABEL org.opencontainers.image.source="https://github.com/asdat/rattle-agent-runtime"
LABEL org.opencontainers.image.licenses="Apache-2.0"
WORKDIR /app
COPY team/otel.txt /tmp/otel.txt
COPY team/requirements.txt /tmp/team.txt
RUN pip install -r /tmp/otel.txt -r /tmp/team.txt --no-cache-dir mcp==2.4.0 PyYAML==6.0.5 && mkdir /data && chown 10001:10001 /data
COPY --from=compiler /src/build/rules ./build/rules
COPY engine.py server.py store.py gateway.py dashboard.py config_io.py LICENSE ./
COPY team ./team
COPY team_ops.py ./
COPY examples ./examples
COPY web/index.html web/team.html web/dashboard.html ./web/
ARG REVISION=local
LABEL org.opencontainers.image.revision="${REVISION}"
RUN test "$REVISION" = local || printf '%s' "$REVISION" | grep -Eq '^[0-9a-f]{40}$'
RUN python -c 'import json,sys; from team.version import inventory,ROOT; (ROOT/"release.json").write_text(json.dumps({"revision":sys.argv[1],"files":inventory(ROOT)}))' "$REVISION"
USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python","gateway.py","--db","/data/firewall.db"]
CMD ["serve","10"]
