#!/bin/bash
# Renders /etc/patroni/patroni.yml.tmpl from the environment, then hands over
# to Patroni, which starts, bootstraps or joins PostgreSQL itself.
set -euo pipefail
umask 077
/usr/local/bin/kamilora-patroni-render /etc/patroni/patroni.yml.tmpl > /tmp/patroni.yml
# `patroni --validate-config` catches typos before they become a crash loop.
patroni --validate-config /tmp/patroni.yml
exec patroni /tmp/patroni.yml
