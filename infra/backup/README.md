# Kamilora database backups

Every night a separate **backup machine** pulls a copy of each region's database onto an
encrypted **external drive**. Once a week it proves the newest copy restores, and every
Friday the drive is mirrored to a second drive that is taken off-site. Nothing goes to any
cloud service. Uploaded files (Cloudflare R2) are copied *down* to the same drive.

Separately, every production deploy takes a dump on the region VM itself before it runs
migrations, so a bad deploy can be undone in minutes.

```
infra/backup/
  lib.sh                        shared helpers
  vm/kamilora-db-dump.sh             runs ON a region VM: streams a dump (or its facts) to stdout
  vm/kamilora-predeploy-backup.sh    runs ON a region VM: verified dump to local disk, newest 5 kept
  host/kamilora-backup-pull.sh       backup machine, nightly: pull a region's dump onto the drive
  host/kamilora-restore-test.sh      backup machine, weekly: restore the newest dump and check it
  host/kamilora-uploads-pull.sh      backup machine, nightly: copy R2 uploads onto the drive
  host/kamilora-backup-mirror.sh     backup machine, Fridays: mirror the drive to the off-site drive
  host/kamilora-backup.conf.example  per-region settings
  host/systemd/                 timers for the three scheduled jobs
  windows/kamilora-backup-pull.ps1   INTERIM: a Windows PC does the nightly pull until the backup machine exists
```

Design and reasons: `docs/BACKUP_AND_FAILOVER_PLAN.md` §5.

| Job | When (UTC) | Keeps |
|---|---|---|
| Database dump | daily 01:30 | 35 daily + 12 monthly (`RETENTION_DAYS`, `RETENTION_MONTHS`) |
| Uploaded files (R2 → drive) | daily 02:30 | everything; old versions of changed files for `RETENTION_MONTHS` |
| Restore test | Sunday 04:00 | one line per run in `restore-tests.log` on the drive |
| Off-site mirror | Fridays, by hand | the whole drive |
| Pre-deploy dump (on the VM) | every deploy | newest 5 per region |

To change how long backups are kept (QA's 1 year today), edit `RETENTION_MONTHS` in each
`/etc/kamilora-backup/<region>.conf` on the backup machine.

---

## Setup on each region VM

Do this once on every production region VM (as an admin user with sudo). `<region>` is the
name the deploy uses: `us`, `au`, `uae` or `kenya`.

**V1. A folder for pre-deploy dumps**, owned by the user the GitHub runner runs as:

```bash
sudo install -d -m 700 -o <runner-user> -g <runner-user> /opt/kamilora/<region>/backups
```

Check there's room: a dump is roughly a tenth of the database's size (`make prod-backup`
refuses to start if free space is below the database's size).

**V2. A backup user that can only produce dumps.**

```bash
sudo adduser --disabled-password --gecos "Kamilora backup" kamilorabackup
sudo usermod -aG docker kamilorabackup        # needed to run pg_dump inside the postgres container
sudo install -d -m 700 -o kamilorabackup -g kamilorabackup /home/kamilorabackup/.ssh
```

**V3. Lock the backup machine's key to the dump script.** Put this as ONE line in
`/home/kamilorabackup/.ssh/authorized_keys` (the key comes from step H3):

```
command="/opt/kamilora/<region>/repo/infra/backup/vm/kamilora-db-dump.sh",restrict ssh-ed25519 AAAA...the-backup-machine-key... kamilora-backup-machine
```

```bash
sudo chown kamilorabackup:kamilorabackup /home/kamilorabackup/.ssh/authorized_keys
sudo chmod 600 /home/kamilorabackup/.ssh/authorized_keys
```

With `command=` and `restrict`, that key can run the dump script and nothing else: no
shell, no port forwarding, no file copy. Anyone holding the key can still read the whole
database through it, which is what a backup is, so keep the key on the backup machine only.

**V4. Allow the backup machine in the firewall** (SSH only, from its IP only):

```bash
sudo ufw allow from <backup-machine-ip> to any port 22 proto tcp
```

**V5. Try it once by hand:** `make prod-backup r=<region> label=first-test` from
`/opt/kamilora/<region>/repo`. It prints the dump path and size.

---

## Setup on the backup machine

Ubuntu Server 24.04 (bare-metal mini-PC, or a VM if that's the decision, §11 Q11 of the plan).

**H1. Packages.**

```bash
sudo apt update && sudo apt install -y rsync cryptsetup rclone smartmontools git
curl -fsSL https://get.docker.com | sudo sh
sudo adduser --disabled-password --gecos "Kamilora backup" kamilorabackup
sudo usermod -aG docker kamilorabackup
```

**H2. Encrypt and mount the drives.** All three drives are LUKS-encrypted, so a drive that
is lost or stolen on its way off-site gives nothing away. Drive 1 stays plugged in and
unlocks automatically at boot with a key file on this machine's own disk. Drives 2 and 3
(off-site) unlock only with the passphrase, which lives in the password manager.

```bash
# Drive 1 (always attached). Check the device name first with lsblk: this WIPES it.
sudo cryptsetup luksFormat --label KAMILORA-BACKUP-1 /dev/sdX
sudo dd if=/dev/urandom of=/root/kamilora-backup-1.key bs=64 count=1 && sudo chmod 400 /root/kamilora-backup-1.key
sudo cryptsetup luksAddKey /dev/sdX /root/kamilora-backup-1.key
sudo cryptsetup open /dev/sdX kamilora-backup && sudo mkfs.ext4 -L kamilora-backup /dev/mapper/kamilora-backup
echo "kamilora-backup LABEL=KAMILORA-BACKUP-1 /root/kamilora-backup-1.key luks,nofail" | sudo tee -a /etc/crypttab
echo "/dev/mapper/kamilora-backup /mnt/backup ext4 defaults,nofail 0 2" | sudo tee -a /etc/fstab
sudo mkdir -p /mnt/backup && sudo mount /mnt/backup && sudo chown kamilorabackup:kamilorabackup /mnt/backup

# Drives 2 and 3 (off-site): passphrase only, no key file.
sudo cryptsetup luksFormat --label KAMILORA-OFFSITE-2 /dev/sdY
sudo cryptsetup open /dev/sdY kamilora-offsite && sudo mkfs.ext4 -L kamilora-offsite-2 /dev/mapper/kamilora-offsite
sudo cryptsetup close kamilora-offsite
# (repeat for KAMILORA-OFFSITE-3)
sudo mkdir -p /mnt/offsite
```

Write the LUKS passphrases into the password manager **before** anything is backed up.

**H3. SSH key for pulling dumps.**

```bash
sudo -u kamilorabackup ssh-keygen -t ed25519 -N "" -f /home/kamilorabackup/.ssh/id_ed25519_kamilora -C kamilora-backup-machine
sudo cat /home/kamilorabackup/.ssh/id_ed25519_kamilora.pub    # goes into each VM, step V3
# Accept each VM's host key once:
sudo -u kamilorabackup ssh -i /home/kamilorabackup/.ssh/id_ed25519_kamilora kamilorabackup@<vm-ip> "<region> meta"
```

The last command prints the region's database facts (size, tables, Alembic revision). If
it prints them, the key and the forced command both work.

**H4. Install the scripts.**

```bash
sudo git clone --depth 1 https://github.com/<org>/kamilora.git /opt/kamilora-repo
sudo ln -sfn /opt/kamilora-repo/infra/backup /opt/kamilora-backup
```

**H5. Read-only access to R2 (uploaded files).** In the Cloudflare dashboard, create an R2
API token with **Object Read only** on the uploads bucket(s). Then, as `kamilorabackup`:

```bash
sudo -u kamilorabackup rclone config create r2 s3 provider=Cloudflare \
  access_key_id=<token-key-id> secret_access_key=<token-secret> \
  endpoint=https://<account-id>.r2.cloudflarestorage.com acl=private
sudo -u kamilorabackup rclone lsd r2:     # should list the bucket(s)
```

**H6. Settings per region.**

```bash
sudo install -d -m 755 /etc/kamilora-backup
sudo cp /opt/kamilora-backup/host/kamilora-backup.conf.example /etc/kamilora-backup/us.conf
sudo nano /etc/kamilora-backup/us.conf     # SSH_TARGET, R2_BUCKET, monitor URLs
sudo chown root:kamilorabackup /etc/kamilora-backup/*.conf && sudo chmod 640 /etc/kamilora-backup/*.conf
```

**H7. First run by hand, then turn on the timers.**

```bash
sudo -u kamilorabackup /opt/kamilora-backup/host/kamilora-backup-pull.sh us
sudo -u kamilorabackup /opt/kamilora-backup/host/kamilora-restore-test.sh us
sudo -u kamilorabackup /opt/kamilora-backup/host/kamilora-uploads-pull.sh us

sudo cp /opt/kamilora-backup/host/systemd/* /etc/systemd/system/ && sudo systemctl daemon-reload
for r in us kenya uae; do
  sudo systemctl enable --now kamilora-backup@$r.timer kamilora-uploads@$r.timer kamilora-restore-test@$r.timer
done
systemctl list-timers 'kamilora-*'
```

**H8. Monitoring (optional but recommended).** Run Uptime Kuma on this machine
(`docker run -d --restart=always -p 3001:3001 -v uptime-kuma:/app/data --name uptime-kuma louislam/uptime-kuma:1`),
create one **Push** monitor per job and region (heartbeat interval: 25 h for the daily
jobs, 8 days for the restore test), and paste each push URL into the region's conf. Point
its notifications at the support Slack channel. A job that fails, or doesn't run at all,
then shows up as down.

---

## Interim: a Windows PC as the backup machine

Until the backup machine exists, a Windows PC can take the nightly database dump instead,
with `windows/kamilora-backup-pull.ps1`. It uses the same locked-down key on the VM and the same
file layout and retention (35 daily + 12 monthly), so switching to the backup machine later
only means moving the key. It covers the **database only**: no R2 uploads, no weekly
restore test, no off-site mirror.

### W1. Choose the PC and the folder

- **Not the PC that runs the region's VM, if you can avoid it.** If that PC's disk dies, the
  VM and its backups go together. If it has to be that PC, put the folder on an **external
  USB drive**.
- **Must be switched on at night** and reach the VM on port 22. Check from that PC:
  `Test-NetConnection <vm-ip> -Port 22` → `TcpTestSucceeded : True`. US: `10.0.0.6`.
- **The folder holds the whole database**, including password hashes and e-signature PINs.
  Restrict it (right-click → Properties → Security) to administrators and the boss, and
  turn on **BitLocker** for an external drive.
- **Space:** about a tenth of the database's size per night, times 35 days, plus 12 monthly
  copies.

Below, the folder is `D:\Kamilora-Backups`. Use your own.

### W2. Key and script on the Windows PC

In PowerShell, signed in as the Windows account the task will run as:

```powershell
# A folder only this account, Administrators and SYSTEM can read. Windows' ssh refuses a
# private key that other users can read.
New-Item -ItemType Directory -Force C:\ProgramData\Kamilora-Backup | Out-Null
icacls C:\ProgramData\Kamilora-Backup /inheritance:r /grant:r "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" "${env:USERNAME}:(OI)(CI)F"

# The key. Press Enter twice when asked for a passphrase: the task runs unattended.
ssh-keygen -t ed25519 -C kamilora-backup-windows -f C:\ProgramData\Kamilora-Backup\id_ed25519
Get-Content C:\ProgramData\Kamilora-Backup\id_ed25519.pub     # goes into the VM in W3
```

Copy `infra/backup/windows/kamilora-backup-pull.ps1` into `C:\ProgramData\Kamilora-Backup\`. For example,
open it on GitHub, click **Raw** and save it there. Then run
`Unblock-File C:\ProgramData\Kamilora-Backup\kamilora-backup-pull.ps1`.

To check each dump completely, install the **PostgreSQL command line tools** on this PC
(PostgreSQL installer → only "Command Line Tools"). Without them, the script checks only
the file header, and says so in the status file.

### W3. On the region VM

Do steps **V2, V3 and V4** above. In V3, use the public key from W2, and in V4 this PC's IP
address (`ipconfig` on it). The VM's repo must include `infra/backup` (`prod/us` does).

### W4. First run by hand (on the Windows PC)

Accept the VM's host key once, and check that the key works. This should print the
database's facts (region, size, revision):

```powershell
ssh -i C:\ProgramData\Kamilora-Backup\id_ed25519 -o UserKnownHostsFile=C:\ProgramData\Kamilora-Backup\known_hosts kamilorabackup@10.0.0.6 "us meta"
```

Type `yes` to the host-key question. Then take a real backup:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File C:\ProgramData\Kamilora-Backup\kamilora-backup-pull.ps1 -Region us -Target kamilorabackup@10.0.0.6 -Dest D:\Kamilora-Backups
```

Look in `D:\Kamilora-Backups\db\us`. You should see `_STATUS - OK - <today>.txt`, plus the dump in
`daily\` and `monthly\`.

### W5. Schedule it nightly

In PowerShell, as the same account:

```powershell
$cred     = Get-Credential -UserName "$env:USERDOMAIN\$env:USERNAME" -Message 'Windows password for the account the backup runs as'
$action   = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '-NoProfile -ExecutionPolicy Bypass -File "C:\ProgramData\Kamilora-Backup\kamilora-backup-pull.ps1" -Region us -Target kamilorabackup@10.0.0.6 -Dest "D:\Kamilora-Backups"'
$trigger  = New-ScheduledTaskTrigger -Daily -At 2am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'Kamilora backup - us' -Action $action -Trigger $trigger -Settings $settings -User $cred.UserName -Password $cred.GetNetworkCredential().Password
Start-ScheduledTask 'Kamilora backup - us'      # optional: run it once now
```

- **2 AM is the PC's local time.** `-StartWhenAvailable` catches up a run that was missed
  because the PC was off.
- **If that account's Windows password changes**, re-run `Register-ScheduledTask` with the new
  one. Otherwise the task stops running, and the `_STATUS` date stops changing.

### W6. The morning check (the boss)

Open `D:\Kamilora-Backups\db\us` in Explorer. The top file's **name** says it all:

| You see | Meaning | Do |
|---|---|---|
| `_STATUS - OK - <today's date>.txt` | Last night's backup worked and was checked | Nothing |
| `_STATUS - FAILED - <date>.txt` | It ran and failed. Earlier backups are untouched | Send that file to the dev team |
| `_STATUS - OK - <an older date>.txt` | Last night's backup **didn't run** (PC off or asleep, password changed, drive unplugged) | Tell the dev team |

`backup-log.txt` in the same folder has one line per night, for the history.

### W7. When the backup machine is ready

Remove this PC's line from the VM's `authorized_keys` (`/home/kamilorabackup/.ssh/`) and from
`ufw`. Delete the task (`Unregister-ScheduledTask 'Kamilora backup - us'`). Keep the folder's
dumps until the backup drive holds the same 35 days. To restore from one of these dumps,
see "Restoring" below; copy the `.dump` to the VM first.

---

## The Friday drive swap (Hai or the boss)

1. Plug the off-site drive that's in the office into the backup machine.
2. Unlock and mount it (the passphrase is in the password manager):
   ```bash
   sudo cryptsetup open /dev/disk/by-label/KAMILORA-OFFSITE-2 kamilora-offsite
   sudo mount /dev/mapper/kamilora-offsite /mnt/offsite
   ```
3. Run the mirror, which checks every dump before and after copying, then locks the drive:
   ```bash
   sudo -u kamilorabackup /opt/kamilora-backup/host/kamilora-backup-mirror.sh --eject
   ```
   (`--eject` needs the user to have sudo for `umount` and `cryptsetup`; otherwise run those
   two commands yourself afterwards, as the script prints.)
4. Only if it ends with **"off-site copy verified"**: unplug it, take it off-site, and bring
   the other off-site drive back.
5. Note the date, the drive label and your name in the swap log.

If it refuses ("damaged dumps" or "far fewer dumps"), don't take the drive away: tell the
dev team. The off-site drive still holds last week's good copy.

---

## Restoring

### Undo a bad deploy (pre-deploy dump on the VM)

Every deploy leaves `/opt/kamilora/<region>/backups/predeploy/<region>-<time>-before-<sha>.dump`.
On the region VM, from `/opt/kamilora/<region>/repo`:

```bash
R=<code>
C="docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.production"
ls -1t /opt/kamilora/$R/backups/predeploy/*.dump | head      # pick the one before the bad deploy
DUMP=/opt/kamilora/$R/backups/predeploy/<file>.dump

# 1. Stop everything that writes (the site shows an error page from here on).
REGION=$R $C stop frontend backend celery-beat celery-worker celery-worker-env celery-worker-ai celery-worker-timetable

# 2. Keep the bad state too, for working out what went wrong.
make prod-backup r=$R label=bad-state

# 3. Replace the database with the dump.
docker exec kamilora-$R-postgres sh -c 'dropdb -U "$POSTGRES_USER" --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker exec -i kamilora-$R-postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --exit-on-error' < "$DUMP"
```

4. Revert the bad commit on the `prod/<region>` branch in GitHub and push. The deploy
   brings back the previous code, and its `alembic upgrade head` does nothing, because the
   restored database is already at that code's revision.
5. Check the site, then record what happened in the Incident Log.

Anything entered between that dump and step 1 is lost, so do this only for a deploy that
damaged data, and say so in the incident record.

### Restore a region from the backup drive

For when the VM's database is gone or damaged. On the backup machine, find the dump:
`ls -1t /mnt/backup/db/<region>/daily/` (or `monthly/`). Copy it to the region VM (any VM,
if rebuilding), bring up the stack with migrations **not** run, then do steps 1, 3 and 5
above with that file. Check `sha256sum -c` on the `.sha256` file first.

### Restore one school, leaving the others as they are

Many schools share a region's database, so a whole-database restore turns all of them back.
For one school use the runbook "Restoring one school from a backup" in
`docs/SERVER_SETUP_GUIDE.md` (C8): the dump goes into a scratch database beside the live one
and `backend/scripts/copy_school.py` copies that school across.

### Get back one record or table, without touching production

On the backup machine, restore into a throwaway container and read what you need:

```bash
docker run -d --name kamilora-recover -e POSTGRES_PASSWORD=recover postgres:16-alpine
sleep 5
docker exec -i kamilora-recover pg_restore -U postgres -d postgres --no-owner --no-privileges < /mnt/backup/db/<code>/daily/<file>.dump
docker exec -it kamilora-recover psql -U postgres     # find the rows; export them with \copy
docker rm -f kamilora-recover                          # when done
```

Put the rows back through the app or a reviewed SQL script, and log the recovery.
