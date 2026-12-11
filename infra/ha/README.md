# Kamilora high availability: automatic failover

Each region runs on three VMs, each on a different host PC (plan §6.1b):

- **Main** (`kamilora-<region>-a`): the region's existing VM.
- **Failover** (`kamilora-<region>-b`): a live copy of the database, ready to take over.
- **Witness** (`kamilora-<region>-w`): a small VM whose only job is the third vote.

PostgreSQL runs under **Patroni**, which keeps the Failover's copy up to date (synchronous:
no committed write is lost) and, with **etcd** counting the three votes, promotes it if the
Main dies. **HAProxy**, under the old name `postgres`, sends the app to whichever database
is leader. A **role-watcher** on each database VM runs the app (backend, frontend, Celery)
and the Cloudflare tunnel only on the leader's VM.

Design and reasons: `docs/BACKUP_AND_FAILOVER_PLAN.md` §6. Backups are separate:
`infra/backup/README.md`.

```
infra/docker-compose.ha.yml        layered on docker-compose.prod.yml when HA_ENABLED=true
infra/ha/
  patroni.Dockerfile               PostgreSQL 16 (Debian) + Patroni 4.0.4 + pgBackRest
  patroni/                         config template, renderer, entrypoint, first-boot script
  haproxy.cfg                      routes "postgres:5432" to whichever node is leader
  docker-compose.witness.yml       a region's Witness: one etcd member, nothing else
  witness.env.example              its settings
  scripts/
    migrate-to-patroni.sh          Phase 2: the one-time move of a region (with --check)
    add-failover-node.sh           Phase 3: joins the Failover VM (with --check)
    role-watcher.sh                the app and tunnel follow the leader (systemd unit beside it)
    deploy-node.sh                 deploys one VM: full deploy on the leader, build on the standby
    env-fingerprint.sh             proves a region's VMs share the same secrets
    firewall.sh                    limits the database/etcd ports to the region's own VMs
    ha-lib.sh                      shared helpers
  test/failover-test.sh            2-node failover test on any Docker machine (~3 min)
  test/role-watcher-test.sh        the watcher's decisions, with fakes (~1 s)
```

| | Before | After |
|---|---|---|
| App's `DATABASE_URL` | `…@postgres:5432/…` | **unchanged**: `postgres` is now HAProxy |
| Database container | `kamilora-<region>-postgres` (Alpine) | `kamilora-<region>-postgres` (Patroni, compose service `db`) |
| Data volume | `kamilora-<region>-pgdata` | `kamilora-<region>-pgdata-ha` (the old one kept, untouched) |
| App containers | restart themselves | started/stopped only by the role-watcher, on the leader |
| Cloudflare tunnel | starts at boot | started by the role-watcher, on the leader only |
| App database role | superuser | owns its database, **not** superuser (nothing needs it) |
| Text sort order | code point (musl) | code point (`C.UTF-8`): identical |
| `make prod-*`, backup scripts, `docker exec kamilora-<region>-postgres psql` | | work as before |

Once a region has `HA_ENABLED=true` (written by the move, never by hand), the Makefile and
the deploy workflow always include `docker-compose.ha.yml`. **Use `make prod-*`, never a
bare `docker compose -f infra/docker-compose.prod.yml …`**: that would bring back the old
Alpine container on its stale volume, and start the app on a standby.

---

## Phase 2: move a region onto Patroni (one VM, one short outage)

### Before

1. **A fixed LAN address for the region VM**, reachable from the other PCs: Hyper-V
   External switch with a static IP (plan §6.2), never the Default Switch.
2. **Maintenance window agreed** (boss's question 8). Down for about one dump plus one
   restore: on the 2.9 GB dev database ~1.5 min + ~5.5 min.

### 1. The Witness VM

On the PC that is neither the region's Main nor its Failover. Ubuntu Server, 1 vCPU,
1.5 GB RAM, 20 GB disk, static LAN IP.

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo git clone --depth 1 https://github.com/<org>/kamilora.git /opt/kamilora/repo
sudo install -d -m 700 /opt/kamilora/witness
sudo cp /opt/kamilora/repo/infra/ha/witness.env.example /opt/kamilora/witness/us.env
sudo nano /opt/kamilora/witness/us.env      # HA_NODE_NAME=kamilora-us-w, its IP, members, firewall
cd /opt/kamilora/repo && sudo REGION=us docker compose -f infra/ha/docker-compose.witness.yml \
  --env-file /opt/kamilora/witness/us.env up -d
```

It waits for the Main's etcd to join (step 5). Apply its firewall as in step 3, with
`FIREWALL_SCRIPT=/opt/kamilora/repo/infra/ha/scripts/firewall.sh` and
`ENV_FILE=/opt/kamilora/witness/us.env`.

### 2. Settings on the Main

Copy the "High-availability database" section of `infra/.env.production.example` into
`infra/.env.production`, uncomment and fill it in. Generate the four passwords with
`make gen-secret` and keep them in the password manager: every VM of the region uses the
same ones. Leave `HA_ENABLED` out. Add `HA_ALERT_WEBHOOK` (a Slack incoming-webhook URL)
to be told about every takeover.

### 3. Firewall (Main), reapplied at every boot

```bash
sudo infra/ha/scripts/firewall.sh infra/.env.production --dry-run   # read it first
sudo infra/ha/scripts/firewall.sh infra/.env.production
printf 'FIREWALL_SCRIPT=%s\nENV_FILE=%s\n' "$PWD/infra/ha/scripts/firewall.sh" "$PWD/infra/.env.production" \
  | sudo tee /etc/default/kamilora-ha-firewall
sudo cp infra/ha/scripts/kamilora-ha-firewall.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable kamilora-ha-firewall
```

Check from a PC NOT in `HA_FIREWALL_ALLOW`: `nc -zv <vm-ip> 5432` must fail; from the
Witness it must succeed.

### 4. The role-watcher (Main)

```bash
sudo cp infra/ha/scripts/kamilora-ha-watcher@.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now kamilora-ha-watcher@<region>
sudo systemctl disable cloudflared     # stop it starting at boot; it keeps running now
journalctl -u kamilora-ha-watcher@<region> -f
```

Until the move finishes it only logs "idle, changing nothing": it acts only once
`HA_ENABLED=true`. After that it restarts the app and the tunnel after every reboot of a
leader, and keeps them off on a standby.

### 5. The move

```bash
infra/ha/scripts/migrate-to-patroni.sh <region> --check   # any time; changes nothing
infra/ha/scripts/migrate-to-patroni.sh <region>           # in the window
```

`--check` lists every problem at once (settings, IP, Witness not reachable, watcher not
installed, disk, already moved). The real run builds and pulls first (site still up),
then stops the app, dumps, stops the old container, starts Patroni, restores, **checks
table count, Alembic revision, users and companies against the dump**, starts the app and
waits for `/health`. If anything fails before the app is back, it puts the old container
back by itself, with nothing lost.

Afterwards: log in, open a few records, create and delete something harmless; watch the
first nightly backup and the next deploy.

### Going back to the old container

The old volume is untouched, so going back loses only what was written since the move:

```bash
make prod-backup r=<region> label=from-patroni      # keep what the new database has
sudo systemctl stop kamilora-ha-watcher@<region>
C="docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.production"
REGION=<region> $C -f infra/docker-compose.ha.yml stop
REGION=<region> $C -f infra/docker-compose.ha.yml rm -f db postgres
sed -i 's/^HA_ENABLED=true/HA_ENABLED=false/' infra/.env.production
REGION=<region> $C up -d                             # the old Alpine container, old volume
sudo systemctl enable --now cloudflared
```

To carry over what was written after the move, restore the `from-patroni` dump into the
old container (`infra/backup/README.md`, "Undo a bad deploy", step 3).

---

## Phase 3: add the Failover VM (no downtime)

Needs: the host PC from the agreed layout (boss's question 2) with enough RAM (question 3).

1. **The VM.** Ubuntu Server on the Failover PC, same size as the Main (8 GB RAM), static
   LAN IP. Docker with the DNS fix (`SERVER_SETUP_GUIDE.md`), the repo at
   `/opt/kamilora/<region>/repo`, host nginx via `infra/scripts/bootstrap-region.sh`, and the
   region's Cloudflare tunnel config + credentials copied from the Main
   (`/etc/cloudflared/`), installed but **disabled**: `sudo systemctl disable cloudflared`.
2. **Settings.** Copy the Main's `infra/.env.production` exactly, then change only:
   `HA_NODE_NAME=kamilora-<region>-b`, `HA_NODE_IP=<this VM>`, `HA_NODE_B_IP=<this VM>`,
   `HA_ETCD_CLUSTER_STATE=existing`, all three members in `HA_ETCD_HOSTS` and
   `HA_ETCD_INITIAL_CLUSTER`, and `HA_FIREWALL_ALLOW` (Main, Witness, backup machine).
   Prove nothing else differs: `make ha-fingerprint` on both VMs must print the same last line.
3. **Firewall and role-watcher** on this VM: steps 3 and 4 of Phase 2. On the Main and the
   Witness, add this VM to `HA_FIREWALL_ALLOW` and re-run `firewall.sh` there.
4. **Join:**
   ```bash
   infra/ha/scripts/add-failover-node.sh <region> --check   # incl. a real replication login
   infra/ha/scripts/add-failover-node.sh <region>
   ```
   It joins the region's etcd, builds the images, starts PostgreSQL as a replica (Patroni
   copies the database over the LAN), starts HAProxy, and prints three last steps for the
   Main (`HA_NODE_B_IP`, `HA_ETCD_HOSTS`, `make ha-proxy-reload`).
5. **Deploys.** Register a GitHub runner on this VM with labels
   `self-hosted,production-failover,<region>` (never `production`: a single-VM deploy must
   not land here), and add the region to the repository variable **`HA_REGIONS`** (Settings
   → Secrets and variables → Actions → Variables, e.g. `us,kenya`). Each deploy then runs
   `deploy-node.sh` on the Failover first (build only), then on the Main (backup, build,
   **migrate before the new code starts**, restart). If the first fails, the Main isn't
   touched, so both always run the same code.
6. **Backups.** In the backup machine's `/etc/kamilora-backup/<region>.conf`:
   `SSH_TARGET="kamilorabackup@<failover-ip> kamilorabackup@<main-ip>"` (dumps come from the standby,
   or from the Main if the Failover is down), after setting up the backup user on this VM
   (`infra/backup/README.md`, V2–V4).
7. **Test it, out of hours:** `make ha-switchover r=<region>` to the Failover and back
   (expect roughly a minute of errors each way: the app on the new leader has to start,
   because a standby doesn't keep it running), then a real failure on staging first: power off the
   Main VM in Hyper-V and time how long until the site works again (expected 1–2 minutes).

---

## Living with it

```bash
make ha-status r=<region>         # leader, sync standby, lag; this VM's watcher; HAProxy's view
make ha-switchover r=<region>     # planned move of the leader, no data lost
make ha-pause r=<region>          # no automatic failover until ha-resume (risky manual work)
make ha-fingerprint               # on each VM: settings that must match
journalctl -u kamilora-ha-watcher@<region> --since today   # every takeover, and why
```

**A switchover or failover costs about a minute** of downtime for users: the role-watcher
promotes after ~10 s, then starts the app, and opens the tunnel once the backend is
healthy. Data is never lost (synchronous replication).

**After a failover** the old Main rejoins by itself as the new standby when it comes back
(Patroni rewinds it). The Failover stays leader: move back with `make ha-switchover` in a
quiet moment, or don't. Either VM can lead.

**Patching a host PC:** one PC per night (each runs VMs of several regions). Before
restarting a PC, `make ha-switchover` away every region whose leader is on it.

**A VM that says BLOCKED** (alert, and `make ha-status`): its database is leader but this
VM's code doesn't know the database's migration version, because it missed a deploy.
Deploy to it (re-run the workflow). Only after checking, `sudo touch
/etc/kamilora-ha/<region>.skip-version-check` makes it serve anyway; remove the file afterwards.
A database merely *behind* the code (a deploy interrupted between the two VMs) is migrated
by the watcher before it takes over: that is not blocked.

**Rolling restart** (a new `patroni.Dockerfile`, or changed HA settings; deploys never
recreate the database layer): on the **standby** VM,
`REGION=<r> docker compose -f infra/docker-compose.prod.yml -f infra/docker-compose.ha.yml --env-file infra/.env.production up -d --no-deps --force-recreate db`,
wait for `make ha-status` to show it streaming, `make ha-switchover`, then the same on the
other VM.

**Watchdog** (reboots a VM whose Patroni hangs while leader). On each database VM:

```bash
echo softdog | sudo tee /etc/modules-load.d/softdog.conf && sudo modprobe softdog
echo 'KERNEL=="watchdog", OWNER="999", MODE="0600"' | sudo tee /etc/udev/rules.d/60-kamilora-watchdog.rules
sudo udevadm control --reload && sudo udevadm trigger
```

then `HA_WATCHDOG_DEVICE=/dev/watchdog` and `HA_WATCHDOG_MODE=automatic` in
`.env.production`, and a rolling restart.

---

## Testing on your own machine

```bash
docker build -f infra/ha/patroni.Dockerfile -t kamilora-patroni:test infra/ha
infra/ha/test/failover-test.sh       # real Patroni, etcd, HAProxy
infra/ha/test/role-watcher-test.sh   # the watcher's decisions
docker compose -f infra/ha/test/docker-compose.test.yml down -v   # clean up
```

Last runs: failover test 2026-10-27 (new leader in 32 s, writes back through HAProxy in
35 s, 500/500 rows kept, old leader rejoined); the 2.9 GB dev database restored into
Patroni as the non-superuser app role with every check matching (2026-10-27); watcher
test 16/16 and the watcher's Patroni probe against a live failover (2026-11-04).

## Not built yet

- **Point-in-time restore (WAL archiving to pgBackRest):** waits for the backup machine
  (boss's question 1). Until then `HA_ARCHIVE_COMMAND=/bin/true`, and the nightly dump is
  the backup.
