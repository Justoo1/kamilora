# PostgreSQL 16 managed by Patroni, for the high-availability layout
# (docs/BACKUP_AND_FAILOVER_PLAN.md §6, infra/ha/README.md).
#
# Debian-based on purpose: Patroni and pgBackRest come from the PostgreSQL apt
# repository the official image already trusts. The old single-node stack ran
# postgres:16-alpine; a data directory must never be copied or physically
# replicated between the two (musl and glibc sort text differently), so the
# move is a dump and restore (scripts/migrate-to-patroni.sh) and every node
# then runs this image.
FROM postgres:16-bookworm

ARG PATRONI_VERSION=4.0.4

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends python3 python3-venv pgbackrest curl ca-certificates; \
    python3 -m venv /opt/patroni; \
    /opt/patroni/bin/pip install --no-cache-dir "patroni[etcd3,psycopg3]==${PATRONI_VERSION}" "psycopg[binary]"; \
    ln -s /opt/patroni/bin/patroni /usr/local/bin/patroni; \
    ln -s /opt/patroni/bin/patronictl /usr/local/bin/patronictl; \
    apt-get purge -y --auto-remove python3-venv; \
    rm -rf /var/lib/apt/lists/*; \
    install -d -o postgres -g postgres -m 700 /var/lib/postgresql/data; \
    install -d -o postgres -g postgres -m 750 /var/log/pgbackrest /var/lib/pgbackrest /var/spool/pgbackrest

COPY patroni/patroni.yml.tmpl /etc/patroni/patroni.yml.tmpl
COPY patroni/render.py /usr/local/bin/kamilora-patroni-render
COPY patroni/post-bootstrap.sh /usr/local/bin/kamilora-post-bootstrap.sh
COPY patroni/entrypoint.sh /usr/local/bin/kamilora-patroni-entrypoint
RUN chmod 755 /usr/local/bin/kamilora-patroni-render /usr/local/bin/kamilora-post-bootstrap.sh /usr/local/bin/kamilora-patroni-entrypoint

USER postgres
EXPOSE 5432 8008
# Patroni answers 200 on /health whenever its postgres is running (leader or replica).
HEALTHCHECK --interval=10s --timeout=5s --start-period=60s --retries=6 \
  CMD curl -fsS -o /dev/null http://127.0.0.1:8008/health || exit 1
ENTRYPOINT ["/usr/local/bin/kamilora-patroni-entrypoint"]
