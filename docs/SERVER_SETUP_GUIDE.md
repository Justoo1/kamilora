# Server Setup Guide — Hyper-V VM & Bare-Metal

A reusable, project-agnostic playbook for standing up an Ubuntu Server host to run a Dockerized web stack (Next.js/FastAPI-style, but applicable to any Compose-based app). Written from Kamilora's staging/production setup, generalized so it can be reused on the next project without editing this repo.

Every command below has a line explaining **what it does and why it's there** — not just "run this." If you already know a step, skip the prose and just copy the block.

> **Terminology — "client" vs "server," read this once:**
> - **Server** always means the Ubuntu machine you're setting up — the Hyper-V *guest* VM in Part A, or the physical/cloud box in Part B. This is what you SSH *into*.
> - **Client** always means whatever computer you are physically sitting at, typing the command *from*. This is **not always your personal laptop** — see the two topologies below.
> - **Topology 1 — working locally**: you sit down at the Windows PC that runs Hyper-V and do everything there. Client and Hyper-V host are the same machine — open PowerShell directly on that PC for anything marked "run on your client."
>   ```
>   Windows PC (client = Hyper-V host)  ⟷  Ubuntu VM (server, e.g. 192.168.1.50)
>   ```
> - **Topology 2 — managing a remote Hyper-V host** (e.g. you RDP into a US Windows PC from a laptop in another country): there are now **three** machines, and the VM's IP (e.g. `192.168.1.50`) is a *private LAN address* that only the Windows PC can reach — your personal laptop has no route to it and any direct `ssh` attempt from your laptop will just hang and time out, not fail with a clear error.
>   ```
>   Your laptop  --RDP-->  Windows PC (on the VM's LAN)  --Hyper-V network-->  Ubuntu VM (server)
>   ```
>   For setup steps in Part A and the early parts of C1, "client" here means **inside the RDP session** (the Windows PC's own PowerShell) — that machine is the one actually on the VM's network. If you later want to SSH straight from your own laptop without RDP-ing in first, see [the SSH-over-tunnel section in C5](#tunneling-ssh-itself-for-remotely-managed-hosts).

Pick your track:

| You have... | Go to |
|---|---|
| A Windows PC with Hyper-V, running a guest Ubuntu VM (e.g. Kamilora staging) | [Part A — Hyper-V VM](#part-a--hyper-v-vm-setup) |
| A dedicated physical machine / bare-metal server / cloud VM (production-grade) | [Part B — Physical / Bare-Metal Server](#part-b--physical--bare-metal-server-setup) |
| Either — once the OS is up | [Part C — Common Setup (both tracks)](#part-c--common-setup-applies-to-both-tracks) |

---

## Decision Cheat Sheet

| Factor | Hyper-V VM | Physical / Bare-Metal |
|---|---|---|
| Cost | Reuses existing Windows PC | Dedicated hardware or cloud bill |
| Isolation | Good (VM boundary) | Best (no host contention) |
| Performance | Overhead from virtualization + host OS | Full hardware access |
| Snapshots / rollback | Trivial (Hyper-V checkpoints) | Requires separate backup tooling |
| Networking | NAT'd behind host by default — needs explicit switch config | Direct network presence |
| Good for | Staging, dev/test, low-traffic internal tools, "borrowed" hardware | Production, high-traffic, anything SLA-bound |
| Power/uptime risk | Tied to a desk PC (sleep, reboots, power cuts) unless mitigated | Data-center grade (UPS, redundant PSU) if colo/cloud |

Rule of thumb: **staging and quick demos → VM is fine.** **Anything customers depend on for uptime → physical or cloud, not a Hyper-V VM on someone's desk.**

---

## Prerequisite — Domain & Cloudflare account

Do this **anytime — before, during, or after provisioning the server**. It has no dependency on the VM/hardware work in Part A/B, and nothing later depends on exactly when you did it, only that it's done before C5. Getting it out of the way early means no waiting around later.

**If your domain is registered somewhere other than Cloudflare** (GoDaddy, Namecheap, etc. — very common: the registrar and the DNS host don't have to be the same company):
1. In the **Cloudflare dashboard**: **Add a site** → enter the domain → Cloudflare scans your existing DNS records (this import matters — see the warning below) and assigns you two nameservers, e.g. `aida.ns.cloudflare.com` / `chad.ns.cloudflare.com` (Cloudflare assigns a random pair of names per domain).
2. **On GoDaddy specifically**: log in → **My Products** → find the domain → **DNS** → **Nameservers** section → change from "GoDaddy Nameservers" to **"Custom"** → enter the two Cloudflare nameservers from step 1 → **Save**. (Other registrars: look for a "Nameservers" or "DNS management" section — the concept is the same everywhere, only the menu labels differ.)
3. Wait for the domain to show **Active** in Cloudflare — usually minutes, occasionally a few hours depending on how fast the registrar and DNS caches pick up the nameserver change. GoDaddy will keep showing you as the registrant; Cloudflare just becomes the thing actually answering DNS queries for the domain from here on.

> **Before switching nameservers, check whether the domain has anything else relying on GoDaddy's DNS right now** — most commonly email (MX records) if you have a GoDaddy or Google Workspace mailbox on that domain. Cloudflare's "Add a site" scan usually imports existing records automatically, but always double-check the imported record list against what GoDaddy shows *before* completing the nameserver switch — if MX records get missed, email on that domain stops working the moment the nameserver change propagates, and it isn't always obvious right away why.

**If you already have a domain in Cloudflare** (as you do): you're done with this part already — skip straight to C5 when you get there. You don't need to pre-create any DNS records; `cloudflared tunnel route dns` does that automatically once you're setting up the actual tunnel.

**Using a personal domain to simulate a company setup** (e.g. rehearsing the Kenya production flow before the real `kamilora.example.com`-style domain exists): completely fine, and arguably better — you get a real end-to-end rehearsal without needing the company's actual domain wired up yet. Just pick a subdomain that won't collide with anything you actually use, e.g. `kenya-sim.yourpersonaldomain.com`, and use that everywhere `<region>.kamilora.example.com` appears in C5 and in `.env.production`'s `ALLOWED_ORIGINS`/`NEXT_PUBLIC_API_URL`/`FRONTEND_URL`. When the real domain is ready later, the only things that change are those hostname strings — nothing structural.

**One-time Cloudflare authorization for `cloudflared`** (do this on whichever machine will run `cloudflared tunnel create`/`route dns` — normally the server itself, in C5):
```bash
cloudflared tunnel login
# Opens a browser auth flow (or gives you a URL to open manually if there's no GUI) that links this
# machine to your Cloudflare account and lets it manage tunnels/DNS for the domains you choose.
```
This only needs to happen once per machine, not once per tunnel/region.

---

## Part A — Hyper-V VM Setup

### A1. Enable Hyper-V on the Windows host

Hyper-V is Windows' built-in hypervisor — it's what actually runs the VM. It's off by default and needs to be turned on as a Windows feature before you can create anything.

Requires Windows 10/11 **Pro, Enterprise, or Education** (not Home) and a CPU with virtualization extensions (Intel VT-x / AMD-V) enabled in BIOS — without that BIOS setting, the feature will "enable" but VMs won't start.

```powershell
# Run as Administrator (Hyper-V is a system-level feature — a normal user can't toggle it)
Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All
# "-All" pulls in the management tools (Hyper-V Manager GUI, PowerShell module) alongside the hypervisor itself.
# Reboot when prompted — the feature doesn't finish activating until Windows restarts.
```

Verify it actually turned on (skip guessing — check):
```powershell
Get-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V-All
# Look for State : Enabled in the output. If it says Disabled, the reboot didn't take or BIOS virtualization is off.
```

### A2. Decide the networking mode up front

A "switch" in Hyper-V is a virtual network your VM's virtual NIC plugs into — it decides who can talk to the VM and who the VM can talk to. Getting this wrong is the #1 cause of "I can't SSH into my VM" — decide it now, not after install.

| Switch type | VM can reach internet? | Host LAN can reach VM? | Use when |
|---|---|---|---|
| **Default Switch** | Yes (NAT) | No — NAT'd, IP changes on host reboot | Outbound-only workloads, quick tests |
| **External Switch** (bridged to physical NIC) | Yes | Yes — VM gets its own LAN IP via DHCP/static | You need the VM reachable on the LAN (SSH from another machine, CI runner, tunnels) — **recommended for staging/prod-like VMs** |
| **Internal Switch** | No (unless host routes it) | Host only, not LAN | Fully isolated multi-VM lab networks |

For a server you'll SSH into, deploy to, and expose via a tunnel, try an **External Switch** first — it bridges the VM directly onto your physical network, so it behaves like any other device on your LAN with its own IP address.

> **On a managed/corporate network, External Switch can silently fail.** Some office networks lock switch ports to a specific MAC address (port security) or require 802.1X authentication before handing out a DHCP lease — the VM's virtual NIC has a different MAC than the host's physical one, so its DHCP requests get dropped before ever reaching the network's DHCP server. Symptom: the VM's link comes up fine (no cable/switch-negotiation error), but `ip a` never shows an IPv4 address, and `networkctl status` sits stuck at `degraded (configuring)` with repeated lease-lost messages in the logs — no clear error anywhere. If you hit this, don't debug the corporate network — just switch the VM to **Default Switch** instead (`Set-VMNetworkAdapter -VMName <name> -SwitchName "Default Switch"`) and retry with `dhcp4: yes`. Default Switch NATs the VM's traffic through the host's own already-trusted identity, sidestepping port security entirely — and it's fully sufficient for this doc's pattern, since the host can still reach the VM (needed for your own SSH/admin access) and the VM still gets outbound internet (needed for `apt`, `git`, `cloudflared`). The only thing Default Switch can't do is let *other* LAN devices reach the VM directly — but a Cloudflare Tunnel (see C5) never needs that anyway, since it's an outbound-only connection initiated from inside the VM.

```powershell
# List physical adapters to find the right one — you need the exact adapter Name (e.g. "Ethernet" or "Wi-Fi")
# to bind the switch to. Picking the wrong one means the VM has no internet.
Get-NetAdapter

# Create an external switch bound to your physical NIC.
# -AllowManagementOS $true keeps the Windows host itself able to use that same NIC for its own networking
# (without it, creating the switch can momentarily/permanently cut the host's own network access).
New-VMSwitch -Name "ExternalSwitch" -NetAdapterName "Ethernet" -AllowManagementOS $true
```

If you only ever access the VM from the same host and it only needs outbound internet, Default Switch is simpler and needs no setup — it already exists after enabling Hyper-V.

### A3. Create the VM

Each flag below configures one piece of virtual hardware — same idea as choosing specs when buying a physical PC, just done via command instead of a store page.

```powershell
# Create the VM.
#   -Generation 2  = modern UEFI firmware (required to boot current Ubuntu images cleanly, supports Secure Boot)
#   -MemoryStartupBytes 4GB = RAM given to the VM
#   -NewVHDPath / -NewVHDSizeBytes = creates a new virtual hard disk file at this path/size, this is the VM's "hard drive"
#   -SwitchName = plugs the VM into the network switch you created/chose in A2
New-VM -Name "my-server" -MemoryStartupBytes 4GB -Generation 2 `
  -NewVHDPath "C:\VMs\my-server.vhdx" -NewVHDSizeBytes 80GB `
  -SwitchName "ExternalSwitch"

# New VMs default to 1 virtual CPU — bump it up so Docker has room to run multiple containers concurrently.
Set-VMProcessor -VMName "my-server" -Count 4

# Attach the Ubuntu Server ISO as a virtual DVD drive — this is how the VM "sees" the install media,
# equivalent to putting a USB installer into a physical PC.
Add-VMDvdDrive -VMName "my-server" `
  -Path "C:\Users\<you>\Downloads\ubuntu-24.04-live-server-amd64.iso"

# Tell the VM's firmware to boot from that virtual DVD first, so the Ubuntu installer actually starts
# instead of trying (and failing) to boot from the still-empty hard disk.
$vm = Get-VM -Name "my-server"
Set-VMFirmware -VM $vm -FirstBootDevice (Get-VMDvdDrive -VM $vm)

# IMPORTANT: disable Secure Boot for most Ubuntu ISOs on Gen2 VMs, or use the
# "Microsoft UEFI Certificate Authority" template if you want to keep it on.
# Without this, the installer can fail to boot at all with a cryptic firmware error.
Set-VMFirmware -VMName "my-server" -EnableSecureBoot Off

# Enable nested virtualization — required if Docker will run inside this VM. Docker itself uses
# lightweight virtualization/namespacing features that need the CPU's virtualization extensions passed
# through from the physical host into the VM. Skip this and some container workloads behave oddly.
Set-VMProcessor -VMName "my-server" -ExposeVirtualizationExtensions $true

# Power the VM on, then open an interactive console window on it (like plugging a monitor into the VM) —
# you need this console for the Ubuntu installer since there's no SSH access yet.
Start-VM -Name "my-server"
vmconnect localhost "my-server"
```

Sizing guidance: 4GB RAM / 2-4 vCPU / 80GB disk is a reasonable floor for a Docker Compose stack with Postgres + Redis + RabbitMQ + app containers. Bump RAM first if containers OOM (get killed for using too much memory).

### A4. Install Ubuntu Server

The `vmconnect` console from A3 now shows the Ubuntu installer. Walk through it normally, with these choices:

- Choose **Ubuntu Server** (not Desktop) — no GUI overhead, this machine will only ever be accessed via SSH/terminal.
- Enable **OpenSSH server** when prompted — this installs the SSH daemon so you can remotely log in after reboot; skipping it means you'd have to install it manually later from the console.
- Skip snap packages you don't need (the installer lets you deselect featured server snaps) — fewer background services competing for resources.
- Set a static hostname you'll recognize in `docker ps` / logs later (e.g. `my-server`, not `ubuntu`) — this becomes the machine's name on the network and in its own shell prompt.

During install you'll also create your first Linux user and password — remember these, you'll use them for the very first login in [C1](#c1-initial-hardening).

After install, eject the virtual ISO so the VM doesn't boot back into the installer on every restart (it would otherwise try to reinstall Ubuntu again):
```powershell
Set-VMDvdDrive -VMName "my-server" -Path $null
```

### A5. Post-install VM tuning

**Static IP inside the VM.** By default Ubuntu gets its IP from DHCP, which can change on reboot — annoying when you SSH in by IP or point DNS/nginx at it. Pinning a fixed address avoids that drift (matters most with the External Switch, since that's the address other machines on your LAN will use to reach it).

> **Find your actual subnet before typing any address below — do not copy the example numbers as-is.** The `192.168.1.x` / `192.168.1.1` values below are placeholders for a common home-router range; plenty of networks use something else entirely (`10.0.0.x`, `10.0.0.x`, etc.). Setting the VM to a subnet that doesn't match the network it's actually plugged into produces no error inside the VM — it just becomes silently unreachable from anywhere else (ping/SSH both time out, as if the VM weren't there). On the **host**, run `ipconfig` (Windows) and find the `vEthernet (<your switch name>)` adapter — its `IPv4 Address` and `Default Gateway` tell you the real subnet and gateway to use. Only then fill in the `addresses:`/`via:` values to match.

```bash
ip a   # lists network interfaces and their current addresses — find the interface name, e.g. eth0
sudo nano /etc/netplan/50-cloud-init.yaml   # netplan is Ubuntu's network config system; this file defines it
```
```yaml
network:
  version: 2
  ethernets:
    eth0:                              # must match the interface name from `ip a`
      dhcp4: no                        # turn off automatic IP assignment
      addresses: [192.168.1.50/24]     # the fixed IP you're assigning, /24 = standard home/office subnet mask
      routes:
        - to: default                  # "how to reach anything outside this subnet"
          via: 192.168.1.1              # your router's IP — replace with your actual gateway
      nameservers:
        addresses: [1.1.1.1, 8.8.8.8]   # DNS servers used to resolve domain names (Cloudflare + Google here)
```
```bash
sudo chmod 600 /etc/netplan/50-cloud-init.yaml   # restrict the file to root-only — netplan warns/refuses on world-readable configs
sudo netplan generate                            # validates syntax without touching live networking — catches typos safely
sudo netplan try                                 # applies the config, but auto-reverts if it breaks connectivity within ~2 minutes
```

> **YAML indentation is exact, not aesthetic.** `via` must sit directly under `to` (2 spaces right of the `-`), not under `routes` or under the `-` itself. Copy-pasting into some editors/terminals reflows indentation — if you get `did not find expected '-' indicator`, retype the `routes:` block by hand rather than pasting. Prefer `netplan try` over `netplan apply`: a bad config with `apply` is applied immediately and can drop your SSH session with no rollback, whereas `try` gives you a safety net.

**Integration services** are the drivers that let the VM cooperate with Hyper-V (clock sync, graceful shutdown signals, etc.). Ubuntu's kernel ships these (`hv_utils` and friends) built-in — nothing extra to install on modern Ubuntu Server for Gen2 Hyper-V guests. Confirm they're loaded:
```bash
lsmod | grep hv_   # lists loaded kernel modules matching "hv_" — you should see several hv_* entries
```

**Auto-start the VM when Windows boots.** Without this, if the host PC reboots (Windows updates, power blip), the VM stays off until someone manually starts it — silent downtime:
```powershell
# AutomaticStartAction Start = boot this VM automatically when the Windows host starts
# AutomaticStartDelay 30 = wait 30 seconds after host boot (lets host networking/services settle first)
Set-VM -Name "my-server" -AutomaticStartAction Start -AutomaticStartDelay 30
```

**Prevent the host from sleeping** — Windows sleep suspends every VM running on it, taking your "server" offline whenever the desk PC goes idle. On a machine hosting a server VM: Settings → System → Power → set sleep to Never (or disable via `powercfg /change standby-timeout-ac 0`, which sets the "on AC power" sleep timeout to 0/never).

### A6. Snapshots — use before risky changes, not as a backup strategy

A Hyper-V checkpoint freezes the VM's disk state at a point in time so you can instantly roll back if the next change breaks something — like a video game save point.

```powershell
# Take a checkpoint before doing something risky (an OS upgrade, a config change you're unsure about)
Checkpoint-VM -Name "my-server" -SnapshotName "before-docker-upgrade"

# ...if the change breaks something, roll the entire VM disk state back to that checkpoint:
# -Confirm:$false skips the "are you sure" prompt — useful in scripts, be sure you mean it interactively too
Restore-VMCheckpoint -Name "before-docker-upgrade" -VMName "my-server" -Confirm:$false
```
Checkpoints live on the same physical disk as the VM — if that disk dies, you lose the VM *and* every checkpoint with it. They protect against "I broke something," not "the hardware failed." For that, see [C8](#c8-backup-strategy).

### A7. Known Hyper-V gotchas

- **VM unreachable from the host — ping and SSH both time out, VM Connect console still works fine**: almost always a subnet mismatch, not a broken VM. The VM's static IP (set in A5) doesn't match the subnet the External Switch's host adapter is actually on. Confirm via `Get-VMNetworkAdapter -VMName <name> | Select SwitchName` (which switch) and `ipconfig` on the host (look at the matching `vEthernet (<switch>)` adapter's IPv4 address/gateway) — if that subnet doesn't match what's in the VM's `/etc/netplan/*.yaml`, that mismatch is the entire problem. Fastest fix: set the VM back to `dhcp4: yes` in netplan and let it pick up a correctly-scoped address automatically; pin a static one later only once you know the real subnet (or better, get a DHCP reservation from whoever manages that router, keyed to the VM's MAC address).
- **Time drift after checkpoint restore**: restoring a checkpoint can leave the VM's clock behind reality (it "wakes up" thinking it's whenever the snapshot was taken). Run `sudo timedatectl set-ntp true` (should already be on) or `sudo hwclock -s` to resync if the clock is visibly wrong after a restore.
- **External Switch never gets a DHCP lease on a corporate network**: see the callout in A2 — this is switch port security or 802.1X blocking the VM's virtual MAC, not a broken VM. Switch to Default Switch and retry.
- **Default Switch IP changes on host reboot**: if you picked Default Switch and need a stable address, switch to an External Switch (A2, if your network allows it) or reserve a DHCP lease for the VM on the host.
- **Nested virtualization silently missing** → Docker containers start but networking is flaky, or `docker run --privileged` workloads fail: re-run `Set-VMProcessor -VMName "my-server" -ExposeVirtualizationExtensions $true` (the VM must be fully stopped first, not just off-screen — `Stop-VM` before, `Start-VM` after).
- **Dynamic Memory + Postgres**: Dynamic Memory lets Hyper-V shrink/grow a VM's RAM on the fly based on host pressure. Leave it *off* for VMs running databases — the ballooning under Postgres/Redis memory pressure causes unpredictable OOM (out-of-memory) kills. Use a fixed `-MemoryStartupBytes` instead.

Continue to [Part C](#part-c--common-setup-applies-to-both-tracks) once the VM has Ubuntu installed and SSH-reachable.

---

## Part B — Physical / Bare-Metal Server Setup

Covers a dedicated machine you own (on-prem, colo, or a "real" cloud VM instance like EC2/Droplet where you don't control the hypervisor layer — from inside the OS it behaves like bare metal for setup purposes).

### B1. Hardware / firmware prep

- **BIOS/UEFI**: enable virtualization extensions (VT-x/AMD-V) even on bare metal — Docker and some tooling check for it even without nested VMs involved. Disable Secure Boot only if the installer or a required kernel module needs it (rare on modern Ubuntu).
- **RAID / disk layout**: decide before install, not after — changing this later usually means wiping and reinstalling.
  - Single disk, no redundancy needed → skip RAID, use the whole disk for LVM (a flexible disk-management layer, see B2).
  - Redundancy required (protect against a single drive failure) → configure hardware RAID1 (mirroring) or RAID10 via the disk controller's own BIOS-level utility *before* running the OS installer, then install to the resulting combined "virtual disk."
- **Network**: know which physical NIC is actually connected before install — run `ip link` after boot to confirm which interface shows link state "UP"; don't assume `eth0`/the first-listed interface is the live one on multi-NIC boards.
- **Remote hands**: if this is colo'd or otherwise not physically accessible, confirm out-of-band management (iDRAC/iLO/IPMI — a separate management interface that works even if the OS/network is broken) works *before* you need it. You cannot fix a broken netplan config over SSH if SSH is what broke.

### B2. Install Ubuntu Server

Same installer as the VM path (A4), with two differences:
- Use **LVM** (Logical Volume Manager) during partitioning — it's the installer default and lets you resize or add disk space later without a full reinstall, unlike fixed traditional partitions.
- If the machine has multiple disks, put `/var/lib/docker` (where Docker stores all image/container data) on the fastest disk (usually NVMe/SSD) — container I/O is often the first performance bottleneck under load. Either partition accordingly during install, or move Docker's data directory after the fact:
  ```bash
  sudo systemctl stop docker              # stop Docker so nothing writes to the directory mid-move
  sudo mv /var/lib/docker /mnt/fast-disk/docker   # physically relocate all Docker data to the faster disk
  sudo ln -s /mnt/fast-disk/docker /var/lib/docker # symlink the old path to the new location so Docker finds it unchanged
  sudo systemctl start docker              # restart Docker, now reading/writing from the fast disk
  ```

### B3. Networking (static, no DHCP surprises)

Production machines should never silently change IP — that breaks DNS records, firewall rules, and anything else pointing at a fixed address. Set a static config via netplan (same file format as [A5](#a5-post-install-vm-tuning), just a different filename/interface name):
```bash
sudo nano /etc/netplan/00-installer-config.yaml   # the installer's default netplan filename on bare-metal installs
```
```yaml
network:
  version: 2
  ethernets:
    enp1s0:                            # bare-metal interface names are often enpXsY rather than ethX — check `ip a`
      dhcp4: no
      addresses: [10.0.0.10/24]
      routes:
        - to: default
          via: 10.0.0.1                 # your gateway/router IP
      nameservers:
        addresses: [1.1.1.1, 8.8.8.8]
```
```bash
sudo netplan try   # applies with automatic rollback if it breaks connectivity — safer than `netplan apply`
```

If this box will be internet-facing directly (no cloud load balancer in front), also register its IP with your DNS/Cloudflare now — that hostname is needed for certs and firewall rules in Part C, so getting DNS pointed early avoids waiting on propagation later.

### B4. Remote access & recovery path

- Confirm SSH key auth works **before** disabling password auth (see [C1](#c1-initial-hardening)) — test from a second terminal without closing your current session, so you have a fallback if the key setup didn't actually work.
- If out-of-band management exists (IPMI/iDRAC/iLO/cloud provider web console), bookmark it now. It's your only way back in if a firewall rule or SSH config change locks you out and there's no one physically at the machine.
- Note the disk layout and any RAID config somewhere outside the machine itself (this doc's project, a wiki, etc.) — you will not remember it during an incident 8 months from now, and the machine itself is useless for consulting its own notes if it's the thing that's down.

### B5. Power & environmental (physical hardware only)

- UPS (Uninterruptible Power Supply — a battery backup that also signals the OS to shut down gracefully before power actually runs out): a server without one will eventually corrupt data on an unclean shutdown (a database mid-write when power cuts is a common way to lose/corrupt data). Even a small UPS with graceful-shutdown integration (`nut`/`apcupsd` — Linux daemons that talk to the UPS and trigger a clean shutdown) is worth it for anything running a database.
- If colo'd: confirm redundant power feeds exist and know who to call when a drive fails — you won't be the one physically swapping it.
- Cloud VM: this section doesn't apply — the provider owns and maintains the physical hardware; instead confirm the instance has automated backups/snapshots enabled at the provider level (a separate setting from anything in this doc).

Continue to [Part C](#part-c--common-setup-applies-to-both-tracks) once the OS is installed and SSH-reachable.

---

## Part C — Common Setup (applies to both tracks)

From here on, VM and bare-metal converge — everything below runs identically once you have SSH access to an Ubuntu box.

### C1. Initial hardening

**Step 0 — generate an SSH key pair on your client machine.** "Client" = whatever computer you're physically typing at (see the terminology callout near the top of this doc — check which topology matches you). **Working locally on the Hyper-V track**: that's your Windows PC, the same machine running Hyper-V, just outside the VM's console window — open a regular PowerShell window on that PC (not `vmconnect`). **Managing a remote Hyper-V host over RDP** (e.g. VM has a private LAN IP your personal laptop can't reach): do this step *inside the RDP session* for now — generate the key on the Windows PC you're RDP'd into, since that's what's actually on the VM's network. You can set up direct SSH from your own laptop later without RDP, see [Tunneling SSH itself](#tunneling-ssh-itself-for-remotely-managed-hosts) in C5. An SSH key pair is two files: a private key that stays secret on your machine, and a public key you hand out to servers — logging in with a key instead of a password is both more convenient (no typing) and far more secure (nothing to brute-force or phish). Skip this step if you already have one (`ls ~/.ssh/id_ed25519.pub` to check whether the file already exists).

```bash
# Run on your CLIENT (your Windows PC's own PowerShell if you're on the Hyper-V track — NOT the vmconnect console,
# and NOT an SSH session into the VM. macOS/Linux terminal works the same way if that's your client.)
# -t ed25519 picks a modern, fast, secure key algorithm (preferred over the older RSA type)
# -C is just a label/comment embedded in the key (traditionally your email) to help you identify whose key it is
ssh-keygen -t ed25519 -C "you@example.com"
# Accept the default save path (~/.ssh/id_ed25519) by pressing Enter.
# Optionally set a passphrase — an extra password required to *use* the key file itself, for defense if your laptop is stolen.
```

**Step 1 — get onto the box for the first time.** Fresh Ubuntu installs with OpenSSH enabled during setup still allow password login until you explicitly disable it later in this section, so first contact is with the username/password you set in the installer (A4/B2):

```bash
ssh <the-user-you-created-during-install>@<server-ip>
# You'll be prompted for that user's password — this is the last time you should need a password to log in.
```
(VM path: if SSH isn't reachable yet at all — e.g. you're on Default Switch and it's NAT'd — log in via the `vmconnect` console instead, and confirm networking per [A5](#a5-post-install-vm-tuning) before continuing.)

> **If you're stuck working inside the `vmconnect` console window, Ctrl+V won't paste.** Hyper-V's "Basic Session" mode — what you get with a headless Ubuntu Server VM — doesn't support clipboard sharing at all; only "Enhanced Session" does, and that requires an RDP server running inside the guest, which a normal Linux server doesn't have. Two ways around it: (1) best fix — get SSH working (even just with a password, per Step 1 above) and switch to a real terminal on your client instead, where copy-paste works completely normally; keep `vmconnect` only as an emergency fallback from here on. (2) if SSH truly isn't available yet, use **Action → Type Clipboard Text** in the Virtual Machine Connection window's menu bar — it "types" your Windows clipboard's contents into the VM as simulated keystrokes rather than a real paste. Watch for this specifically when pasting something long (an SSH key, a token) — very long strings occasionally get a stray newline injected partway through, which splits one command into two and produces a confusing error rather than an obvious one. If a command fails right after a paste with the second half showing up as its own bogus command, retype it by hand instead of pasting again.

**Step 2 — create the deploy user and copy your key over.** Running everything as your personal install-time user (or worse, root) is sloppy — a dedicated `deploy` user with sudo rights is the convention this whole doc assumes from here on:

```bash
# Create a non-root user named "deploy" and prompt for its password
sudo adduser deploy
# Add "deploy" to the "sudo" group, so it can run privileged commands via `sudo` without being logged in as root directly
sudo usermod -aG sudo deploy

# From your CLIENT machine (not the server!), push your public key into deploy's authorized_keys file on the server.
# This is what lets you log in as "deploy" using your key instead of typing deploy's password.
ssh-copy-id deploy@<server-ip>
# If ssh-copy-id isn't available (e.g. some Windows shells), do the equivalent by hand:
#   type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh deploy@<server-ip> "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"

# Test the new user logs in with the key (no password prompt should appear) — do this in a SEPARATE terminal
# window, without closing your current session, so if it fails you're not locked out.
ssh deploy@<server-ip>
```

Once confirmed working, harden SSH itself by editing its config file (`/etc/ssh/sshd_config`) and setting:
```
PermitRootLogin no          # root can no longer log in over SSH at all — force use of "deploy" + sudo instead
PasswordAuthentication no   # disables password login entirely — SSH keys become the only way in
```
```bash
sudo systemctl restart ssh   # reload the SSH daemon so the new config actually takes effect
```

Firewall — `ufw` (Uncomplicated Firewall) blocks all traffic by default once enabled; these rules punch the specific holes this server needs and nothing else:
```bash
sudo ufw allow OpenSSH     # allow SSH (port 22) — leave this OUT and enabling ufw would lock you out entirely
sudo ufw allow 80/tcp      # allow HTTP, needed for the web app / nginx / cert issuance challenges
sudo ufw allow 443/tcp     # allow HTTPS, needed for the actual encrypted web traffic
sudo ufw enable            # turn the firewall on — from this point, only the allowed ports above are reachable
sudo ufw status verbose    # confirm exactly which rules are active
```

Unattended security patches — applies OS security updates automatically so known vulnerabilities don't sit unpatched for weeks between manual `apt upgrade` runs:
```bash
sudo apt install -y unattended-upgrades
sudo dpkg-reconfigure --priority=low unattended-upgrades   # opens a config prompt to confirm auto-updates are on
```

Optional but recommended on anything internet-facing: `fail2ban` watches auth logs and temporarily bans IPs that repeatedly fail to log in — protection against automated SSH brute-force attempts.
```bash
sudo apt install -y fail2ban
```

### C2. Install Docker

```bash
# get.docker.com serves an install script that detects your OS and installs the right Docker Engine + Compose plugin
curl -fsSL https://get.docker.com | sh
# Add your current user to the "docker" group — without this, every docker command needs `sudo` in front of it,
# because talking to the Docker daemon otherwise requires root.
sudo usermod -aG docker $USER
# Re-evaluate your group memberships in the current shell without needing to log out and back in
newgrp docker
# Sanity-check both are installed and the group change took effect (should run without `sudo` now)
docker --version
docker compose version
```

### C3. Clone the repo & configure environment

**Create a GitHub Personal Access Token (PAT) first** — done in a browser on your own computer, not on the server. This is what lets `git clone`/`git fetch` authenticate to a private repo over HTTPS without an interactive login prompt (there's no browser on the server to complete an OAuth flow).

1. On github.com: **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token.**
2. **Repository access**: "Only select repositories" → pick just this one repo — don't grant access to every repo you can see.
3. **Permissions → Repository permissions**: set **Contents: Read-only** — that's all a clone/fetch needs.
4. **Expiration**: fine-grained tokens force a date (max 1 year). Note it somewhere — an expired token doesn't error loudly, it just makes the next `git fetch`/CI run fail to authenticate.
5. **Generate token** and copy it immediately — GitHub shows the value exactly once.

(If fine-grained tokens are disabled for your org, use **Tokens (classic)** → scope `repo` instead — same idea, coarser permissions.)

> **If your organization's repo doesn't show up in step 2's picker**, even though you're a member: look for a **"Resource owner"** dropdown near the top of the token-creation page (separate from the "Repository access" section below it) — it defaults to your *personal* account, and the repository picker only searches whichever account/org is selected there. Switch it to the organization first. If the org doesn't appear as an option at all, an org admin needs to enable it under **Organization Settings → Personal access tokens → Settings**. And if you go the classic-token route on an org that enforces SAML SSO, the token silently won't work until you also click **Authorize** next to the org's name on the Tokens (classic) list page — a token that "looks right" but still gets a permissions error on clone is almost always this.

> For a production box specifically, consider a dedicated machine/bot GitHub account for this token rather than your personal one — a token tied to your personal account breaks every deploy if it expires or you leave. The token also ends up stored in plaintext in `.git/config` on the server, which is exactly why the C1 hardening (SSH key-only, no root login) matters — anyone who can read that file can use the token within its scope.

```bash
sudo mkdir -p /opt/<project>              # /opt is the conventional Linux location for self-contained third-party apps
sudo chown $USER:$USER /opt/<project>     # hand ownership to your user so you don't need sudo for every file operation here
```

**Prefer an interactive prompt over embedding the token in one long command.** It's tempting to build one line with the token baked into the URL (`git clone https://<user>:<PAT>@github.com/<org>/<repo>.git`), but that's a genuinely long string — if you're pasting it via a workaround like `vmconnect`'s Type Clipboard Text (see C1), a stray injected newline can split it mid-token, git then tries to clone a truncated garbage URL, and bash tries to run the leftover second half as its own command (you'll see something like `bash: @github.com/...: No such file or directory`, plus a stray, oddly-named directory left behind from the failed attempt — safe to `rm -rf` it). Letting git prompt for credentials avoids the whole problem, since you only need to paste the token into one short prompt instead of one giant line:

```bash
git clone https://github.com/<org>/<repo>.git /opt/<project>
# Username for 'https://github.com': <your-username>
# Password for 'https://<your-username>@github.com':  <-- paste the PAT here (input is hidden, that's normal)

# Store those same credentials on the "origin" remote so future `git fetch`/`git pull` (including from CI) don't prompt —
# do this as its own separate, careful paste too, for the same reason as above.
cd /opt/<project>
git remote set-url origin https://<username>:<PAT>@github.com/<org>/<repo>.git
```

> **Rotate immediately if a token is ever visible in a screenshot, chat log, or shared screen.** Treat it as compromised the moment it's displayed anywhere outside your own terminal — revoking and regenerating costs nothing; leaving an exposed token live costs a lot more if it's misused.

Copy and fill in the environment file for whichever compose stack you're standing up — `.env` files hold secrets/config (DB passwords, API keys) that should never be committed to git, so every environment starts from a checked-in `.example` template:
```bash
cp infra/.env.staging.example infra/.env.staging   # or .env.production — duplicate the template as the real file
nano infra/.env.staging                              # fill in every CHANGE_ME / blank value
```
```bash
# Generates a random 32-byte hex string — use this output as SECRET_KEY or similar cryptographic secrets in the env file
openssl rand -hex 32
```

> **Password rule — it's not just `@`.** Any password that ends up embedded in a URL (`DATABASE_URL`, `CELERY_BROKER_URL`, etc.) can silently break if it contains a URL-reserved character: `@` (splits credentials from host), `?` (starts a query string), `#` (starts a fragment), `/`, `:`, `%`, `&`, `+`, `=`, or a space. The nasty part: **different libraries tolerate these differently** — a password with a `?` might work fine for Postgres's driver but break Celery's AMQP URL parsing, producing an error that looks nothing like a password problem (e.g. a Python `urllib` error claiming some fragment of your password "could not be cast to integer" as if it were a port number). Safest is to stick to letters, digits, and `-`/`_`/`.` only — e.g. `MyStrongPass2026`, not `MyStr0ng@Pass?26`. If a symbol is required by policy, prefer `-`/`_` specifically since those are never URL-special.

First manual deploy — do this by hand once to confirm the stack actually works before wiring up automated CI/CD on top of it (debugging a broken deploy is much easier interactively than through CI logs):
```bash
# -d runs containers detached (in the background); --build forces images to rebuild from the current Dockerfiles
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging up -d --build
# Lists every container in this stack and its status — confirm everything shows "Up" / "healthy", not "Restarting"
docker compose -f infra/docker-compose.staging.yml --env-file infra/.env.staging ps
```

> **If one service crashes on startup complaining about missing secrets, while others start fine**: services in the same Compose file do **not** automatically share each other's `environment:` block — each service only gets exactly what's listed under its own `environment:` key, even if they all import the same shared app config module. A background-worker service (Celery, a cron runner, anything that imports the same settings/config code as your main app) needs its own copy of every variable that shared config validates as required — it's easy to add a new service, give it just the 2-3 vars it seems to obviously need, and miss that its imported config module actually requires several more. Fix: compare the failing service's `environment:` list against a service that works, and copy over whatever's missing.

> **If a frontend framework's "public" env vars (Next.js's `NEXT_PUBLIC_*`, Vite's `VITE_*`, etc.) seem to permanently ignore whatever you set**, even after changing `.env` and restarting the container: these are typically compiled into the built client bundle at **build time**, not read at container runtime. Setting them only in Compose's `environment:` block (which only affects the running container, after the image was already built) has no effect on a build-time-baked value. They need to be passed as Docker build **args** — `build: args:` in the compose file, and a matching `ARG`/`ENV` pair in the Dockerfile *before* the build command runs — and changing one requires an actual image rebuild (`--build`, and possibly `--no-cache` if Docker's layer cache doesn't detect the change), not just restarting the container.

### C4. Reverse proxy (nginx)

A reverse proxy sits in front of your app containers and routes incoming requests to the right one by path/domain, and is also where TLS termination (HTTPS) typically happens. Two shapes, pick based on scope:
- **In-compose nginx** (dev/staging): one nginx container defined in the same compose file, routing to app containers by their Docker service name. Simple, no host-level config needed.
- **Single-region nginx on its own host** (production, one host per region/branch): nginx installed directly on that region's own host OS (not in a container, and not shared with any other region), routing to `127.0.0.1:<backend-port>` and `127.0.0.1:<frontend-port>` for that region alone.

> The commands below are a **worked example from the Kamilora repo** specifically (`infra/nginx/kamilora.conf.template` + `infra/scripts/bootstrap-region.sh`) — concrete file names and a real `sed` substitution, not just an abstract description, since seeing a fully-wired example beats a vague one. On a different project, the pattern is what to carry over (a checked-in nginx *template* with port/hostname placeholders, substituted per host at bootstrap time) — the actual filenames and env var names will naturally differ.

```bash
sudo apt install -y nginx   # host-level only — skip this if you're using the in-compose nginx container instead

# Generate this region's nginx config from the checked-out template, substituting its real ports/hostname
# (bootstrap-region.sh does this for you — shown here for what it actually runs under the hood)
set -a; source infra/.env.production; set +a
sed -e "s/__BACKEND_PORT__/$BACKEND_PORT/g" \
    -e "s/__FRONTEND_PORT__/$FRONTEND_PORT/g" \
    -e "s/__HOSTNAME__/$REGION.kamilora.example.com/g" \
    -e "s/__LOCAL_PORT__/8080/g" \
    infra/nginx/kamilora.conf.template | sudo tee /etc/nginx/sites-enabled/kamilora.conf > /dev/null

sudo mkdir -p /etc/nginx/snippets
# The trailing /. on the source is deliberate: `nginx-common` already creates /etc/nginx/snippets by
# default, so a plain `cp -r src dst` on an EXISTING dst nests it one level too deep (dst/src-name/...)
# instead of merging into it. `src/.` forces "copy contents into dst" regardless of whether dst exists.
sudo cp -r infra/nginx/snippets/. /etc/nginx/snippets/        # shared config fragments the generated config includes
sudo nginx -t && sudo nginx -s reload   # -t validates the config syntax first; only reload if it passes (avoids downtime from a typo)
```

> **`source infra/.env.production` requires the file to be valid bash, not just valid for `docker compose --env-file`.** Those are different parsers: Compose just splits each line on the first `=`, no shell interpretation; `source` actually executes the file as a script. A value like `EMAIL_FROM=Kenya <kenya@edtmsys.com>` — perfectly fine for Compose — makes `source` choke, because bash reads the unquoted `<` as an input-redirection operator, not a literal character, and errors with `syntax error near unexpected token`. Fix: quote any value containing `<`, `>`, `&`, `$`, backticks, `#`, or unquoted spaces — `EMAIL_FROM="Kenya <kenya@edtmsys.com>"` — which both parsers handle correctly.

> **`nginx -t` fails with `"<directive>" directive is duplicate`**: happens when a location block both `include`s a shared snippet *and* explicitly repeats one of the directives that snippet already sets (e.g. the snippet sets `proxy_http_version 1.1;`, and the location block sets it again right below the `include` line). nginx doesn't allow the same directive twice in the same context. Fix: remove the explicit duplicate and let the included snippet's version stand — check what the snippet already covers before adding a directive that seems missing.

Note there's no TLS here at all — `listen 127.0.0.1:8080` binds to loopback only, reachable exclusively by the local `cloudflared` tunnel process set up in C5 below, never directly from the network. Cloudflare terminates HTTPS at its own edge before traffic ever reaches this box.

### C5. TLS / public exposure — pick one

TLS (the "S" in HTTPS) encrypts traffic between visitors and your server, and most of these options also solve "how do people reach this server from the internet at all" at the same time.

| Option | Setup effort | Stable URL | Good for |
|---|---|---|---|
| **Cloudflare Quick Tunnel** | Lowest — one command | No, changes on every restart | Fast demos, temporary tester access |
| **Cloudflare Named Tunnel** | Low — one-time DNS + tunnel config | Yes | **Default for this repo's production model** — one tunnel per region's host, pointed at that region's local nginx from C4. Also good for staging. |
| **Cloudflare Origin Certs + host nginx** | Medium | Yes | Only relevant if you go back to a *shared* host serving multiple regions behind one nginx — not this repo's current setup, where each region has its own dedicated host and needs no certs at all |
| **Let's Encrypt (certbot)** | Medium | Yes | Production not behind Cloudflare / needs a cert Cloudflare doesn't manage |

A **Cloudflare Tunnel** works by running a small daemon (`cloudflared`) on your server that opens an *outbound* connection to Cloudflare — meaning you never need to open an inbound port or even have a public IP; Cloudflare relays public traffic to your server through that tunnel.

Quick tunnel (fastest path to a public URL, no Cloudflare account config needed):
```bash
# Download and install the cloudflared daemon as a .deb package
curl -L --output /tmp/cloudflared.deb \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
sudo dpkg -i /tmp/cloudflared.deb

# Start a tunnel pointing at your local nginx/app, running in the background (nohup survives you closing the SSH session).
# Port 80 here if you're pointing straight at an app/container; use 8080 instead if you've already set up this
# region's single-region nginx from C4 (kamilora.conf.template listens on 127.0.0.1:8080 by default).
# No sudo needed — cloudflared only makes an outbound connection, it doesn't bind a privileged port.
# Log to your home directory, not /var/log — a regular user can't write there even with sudo in front of this
# line: bash sets up the `>` redirection itself, in your own shell, BEFORE sudo elevates the command that follows it.
nohup cloudflared tunnel --url http://localhost:8080 > ~/cloudflared.log 2>&1 &
# Cloudflare assigns a random public URL each time — this grabs it from the log
cat ~/cloudflared.log | grep trycloudflare.com
```

Named tunnel (stable subdomain you control, no exposed ports at all — this is the standard production path for this repo, one per region's host). Requires the domain already in Cloudflare and `cloudflared tunnel login` already run once on this machine — see the [Prerequisite — Domain & Cloudflare account](#prerequisite--domain--cloudflare-account) section if you haven't done that yet.

**1. Create the tunnel and its DNS record:**
```bash
cloudflared tunnel create <region>                          # registers a persistent tunnel, named after the region on this host
cloudflared tunnel route dns <region> <region>.kamilora.example.com   # creates the DNS record and points it at this tunnel — no manual dashboard step
```
This also creates a credentials file at `~/.cloudflared/<tunnel-id>.json` automatically — you don't create that part by hand. Find the tunnel ID any time with `cloudflared tunnel list` if you didn't note it from the `create` output.

**2. Write the ingress config**, pointing at the region's local nginx from C4 (`~/.cloudflared/config.yml` — this is the default path `cloudflared tunnel run` reads from):
```yaml
tunnel: <tunnel-id>
credentials-file: /home/deploy/.cloudflared/<tunnel-id>.json   # absolute path — use whichever user actually ran `tunnel create`
ingress:
  - hostname: <region>.kamilora.example.com
    service: http://localhost:8080      # the region's own nginx from C4, not the containers directly
  - service: http_status:404            # catch-all; must always be the last rule
```

**3. Test in the foreground before installing anything permanent** — this is the fastest way to see connection errors immediately instead of digging through service logs:
```bash
cloudflared tunnel run <region>
# Confirm it connects with no errors, and the public hostname actually responds (through nginx, through to the app).
# Ctrl+C once satisfied.
```

**4. Install as a systemd service for real** — `cloudflared service install` does **not** automatically pick up the config file from step 2; it looks specifically at `/etc/cloudflared/config.yml`, not `~/.cloudflared/config.yml`, so copy it over first:
```bash
sudo mkdir -p /etc/cloudflared
sudo cp ~/.cloudflared/config.yml /etc/cloudflared/config.yml
# No need to also copy the credentials JSON — the config's credentials-file path is already absolute,
# and root can read it regardless of which user's home directory it lives in.

sudo cloudflared service install
sudo systemctl status cloudflared          # expect: active (running)
sudo systemctl enable --now cloudflared    # belt-and-suspenders if `service install` didn't already enable/start it
```

**5. Verify it actually survives what it needs to survive:**
```bash
sudo journalctl -u cloudflared -f   # tail logs, confirm no repeated reconnect/auth errors
sudo reboot                          # once confident — confirm the tunnel comes back up on its own after
```

**Origin certs** (only relevant if you go back to a *shared* host serving multiple regions behind one host-level nginx, with `ssl_verify_client on` for Authenticated Origin Pull — not needed for this repo's current one-host-per-region model, since Cloudflare's Tunnel already terminates TLS and nothing reaches the origin except the local tunnel process):
```bash
sudo mkdir -p /etc/ssl/cloudflare
sudo cp yourdomain.com.pem /etc/ssl/cloudflare/            # the certificate file
sudo cp yourdomain.com.key /etc/ssl/cloudflare/            # its matching private key — keep this one secret
sudo cp cloudflare-origin-pull.crt /etc/ssl/cloudflare/    # Cloudflare's own cert, used to verify traffic really came from them
```
Issue/download the actual cert files from the Cloudflare dashboard (SSL/TLS → Origin Server) — this step is manual, no CLI shortcut exists for generating them.

#### Tunneling SSH itself (for remotely-managed hosts)

If your real client machine isn't on the same LAN as the server — e.g. you manage a Hyper-V host over RDP from another country, and the VM only has a private LAN IP like `192.168.1.50` that your personal laptop can't route to — you can reuse the exact same `cloudflared` tunnel to carry SSH too. No port forwarding, no exposing port 22 to the raw internet, and no RDP hop needed for routine access afterward.

**1. On the server**, add an SSH rule alongside the existing web one in the same region's tunnel config (`~/.cloudflared/config.yml`):
```yaml
tunnel: <tunnel-id>
credentials-file: /home/deploy/.cloudflared/<tunnel-id>.json
ingress:
  - hostname: ssh-<region>.kamilora.example.com   # new — a dedicated hostname just for SSH
    service: ssh://localhost:22
  - hostname: <region>.kamilora.example.com       # existing web app rule from C5 above, → this region's nginx
    service: http://localhost:8080
  - service: http_status:404                 # catch-all; must always be the last rule
```
```bash
cloudflared tunnel route dns <region> ssh-<region>.kamilora.example.com   # point the new hostname's DNS at the same tunnel
sudo systemctl restart cloudflared                                    # reload with the updated ingress rules
```

**2. Lock that hostname down** in the Cloudflare dashboard under Zero Trust → Access → Applications — without this, anyone who guesses `ssh-<region>.kamilora.example.com` reaches your SSH port. Add a policy requiring, e.g., a one-time code sent to your email, or a Google/GitHub login. Free for small teams.

**3. On your actual client** (your personal laptop, not the RDP'd Windows PC), install `cloudflared` and point SSH at the tunnel hostname instead of the VM's raw private IP:
```bash
# One-time: generates an SSH client config that routes through Cloudflare Access for this hostname
cloudflared access ssh-config --hostname ssh-<region>.kamilora.example.com --short-lived-cert > ~/.ssh/cloudflared-ssh-config
```
Add to `~/.ssh/config`:
```
Host ssh-<region>.kamilora.example.com
  ProxyCommand cloudflared access ssh --hostname %h
```
From then on: `ssh deploy@ssh-<region>.kamilora.example.com` works from anywhere with internet access — no RDP, no VPN, no open inbound port on the router.

#### Public websites (the Website app)

A company can publish a public site from the Website app (and a school can take admission applications on it). A site answers on its own hostname, never on the app's: the app decides from the hostname alone whether a request is for the app or for a site, and on a site's hostname only published pages and the public form routes answer. Skip this section until a company wants a site.

Two kinds of address, and you can offer either or both:

| Address | Example | What it needs |
|---|---|---|
| A name under your own domain | `myschool.sites.example.com` | Once per region: a wildcard DNS record and tunnel route for `*.sites.example.com`, and `SITE_BASE_DOMAIN=sites.example.com` |
| The company's own domain | `www.hilltopschool.example` | Per domain: the domain added to your Cloudflare account (or a CNAME to the tunnel from theirs), one ingress rule, and `APP_HOSTS` set |

**1. Settings** in `infra/.env.production` (or `.env.staging`), then restart the stack (`make prod-deploy r=<region>`); no rebuild is needed:
```bash
SITE_BASE_DOMAIN=sites.example.com          # free addresses are handed out under this
APP_HOSTS=<region>.kamilora.example.com     # the app's own hostname(s); every other hostname is then a website
```
`APP_HOSTS` is what makes a company's own domain work. Without it only names under `SITE_BASE_DOMAIN` are treated as websites. If `APP_HOSTS` is set, it must list every hostname people use for the app itself, or the app stops answering on the ones left out.

**2. nginx**: the template's second `server` block ("Public websites") takes every hostname that is not the app's. A config generated before that block existed lacks it; regenerate the config as in C4, or copy the block in by hand, then `sudo nginx -t && sudo nginx -s reload`. Staging's in-compose nginx needs nothing.

**3. Tunnel**: send the site hostnames to the same local nginx. In `/etc/cloudflared/config.yml`, above the catch-all:
```yaml
ingress:
  - hostname: <region>.kamilora.example.com
    service: http://localhost:8080
  - hostname: "*.sites.example.com"          # every free address
    service: http://localhost:8080
  - hostname: www.hilltopschool.example      # one line per company domain
    service: http://localhost:8080
  - service: http_status:404
```
```bash
cloudflared tunnel route dns <region> "*.sites.example.com"   # the wildcard DNS record, once
sudo systemctl restart cloudflared
```
A wildcard hostname one level under your zone (`*.example.com`) is covered by Cloudflare's free certificate; two levels (`*.sites.example.com`) needs an Advanced Certificate or a dedicated zone for `sites.example.com`. For a company's own domain, either add that domain to your Cloudflare account and route it (`cloudflared tunnel route dns <region> www.hilltopschool.example`), or have the company create a CNAME from their name to `<tunnel-id>.cfargotunnel.com` in a Cloudflare zone they control.

**4. In the app**: Website, Settings, Addresses. The company adds its address and presses Check; the app fetches `https://<address>/api/website/public/ping` and marks the address verified when the answer is that company's own site. Then the site is switched on from the Website overview.

Things to know:
- **Visitor check**: set `TURNSTILE_SITE_KEY` and `TURNSTILE_SECRET_KEY` (Cloudflare dashboard, Turnstile, add the site hostnames or the whole zone) to put Cloudflare's check on every public form and on the admission application. Without them the forms still have a hidden trap field, a minimum fill time and per-address rate limits.
- **Rate limits count per visitor address**, read from `X-Forwarded-For` with `TRUSTED_PROXY_COUNT`. A wrong count makes every visitor look like one address and the forms refuse after a few submissions.
- **`IP_ALLOWLIST`** (where a deployment passes it to the backend) applies to the public routes too: a site on such a deployment shows its pages but its forms are refused for visitors outside the list.
- **Uploads**: an application can carry up to 12 documents of 5 MB, so nginx allows 64 MB on `/api/admissions/public/apply` only.
- **Email**: the notifications a site sends (a new enquiry, a new application, updates to the applicant) are each off until an administrator switches them on in Settings, Technical, Email Configuration.

#### Working offline (registers and scores with no connection)

Nothing to configure on the server: the service worker (`/sw.js`) and the app manifest (`/app.webmanifest`) are served by the frontend through the existing `location /` block, and the bundle routes are ordinary API routes. Three things to know:

- Browsers only run a service worker on HTTPS (or `localhost`), so a device can open the offline pages with no connection only when the app is reached over HTTPS, as it is behind the Cloudflare Tunnel.
- Don't add a long cache rule for `/sw.js` at nginx or Cloudflare; the frontend sends it with `Cache-Control: no-cache` (`frontend/next.config.ts`) so a new deployment's worker is picked up.
- Administrators switch offline use on or off, and set how many days a device may go without syncing, on Settings → Technical → Offline use. Turning it off deletes the downloaded data on each device at its next connection; changes already waiting are still sent.

#### Many schools on one server

One stack per region serves every school in that region; each school is a company in the region's one database. `REGION` is any short code you choose (`gh`, `ke`, `eu`…); it names the compose project and containers (`kamilora-<code>-*`) and is the fallback time zone (`REGION_TIMEZONE`). Each school's own time zone and country come from its company. Add another region only for another place to keep the data or another price list, never per school.

**1. The operator.** The operator runs the server and looks after every school from the operator console (launcher card "Operator"). Make the first company's administrator an operator once:

```bash
make prod-make-operator r=<code> email=you@yourcompany.example
```

The account must be a staff account of a company, normally your own. Operators sign in as themselves; they reach a school's screens only through "Open school" while that school allows support access (24 hours, read-only, every visit shown to the school).

**2. The billing company.** Schools are billed from your own company's Accounting. In Operator → Settings choose the billing company (your company, not a school), its income account and its sales journal. The billing status there lists anything missing; no invoice is issued until it is empty. The billing company can't be changed once an invoice exists, so choose it before the first school pays.

**3. Plans.** Operator → Plans: price per period, price per student, trial days and the limits (students, staff accounts, storage, apps). Operator → Settings sets the default plan and the days that decide what happens to an unpaid school: days to pay after a period ends (read-only after that), days read-only before switching off, days a closed school's data is kept, days before a period ends to send its bill. The hourly job (`celery-beat`, nothing to schedule) issues and emails the bills and moves each school through those states on its own date.

**4. Paying online.** Schools pay their bills through the billing company's own Paystack account: as the billing company, open Fees → Configuration → Online payments and enter its keys. Paystack's webhook is the same one fee payments use, `<FRONTEND_URL>/api/online_payments/public/paystack/webhook` (see `infra/.env.production.example`). Payments made another way are recorded in the billing company's Accounting against the invoice; the next hourly run, or "Check now" on the school's page, picks them up. The billing company's bank details (Settings → Payment Details) are shown to schools that pay by transfer.

**5. Opening schools.** Schools sign up themselves at `<FRONTEND_URL>/start` on a free trial, unless "Schools can sign up themselves" is off in Operator → Settings; the operator can also open one from Operator → Schools. Either way the school gets its own company, the default seeds and an administrator, who is taken through `/setup`. One email address belongs to one school.

**6. Email.** Bills, sign-up and sign-in emails always go; everything else a school sends follows its own Settings → Technical → Email Configuration, and `EMAIL_NOTIFICATIONS_DEFAULT` for kinds nobody switched.

**Closing a school.** Operator → Schools → the school → Data and closing: export (a zip of CSV files and the school's stored files, kept 7 days), close (the school is switched off and its data kept for the days set above), reopen, and after that date "Delete for good", which asks for the school's name and removes every row and file of that school and nothing else. The billing company can't be closed. Keep a backup from before a deletion for as long as you might need to restore it (see "Restoring one school from a backup" in C8).

### C6. CI/CD — self-hosted GitHub Actions runner

A self-hosted runner is a small agent process that polls GitHub for jobs from your repo's workflows and executes them locally on this machine — this is what lets a `git push` automatically trigger a deploy on this exact server.

```bash
sudo mkdir -p /opt/actions-runner
sudo chown $USER:$USER /opt/actions-runner
cd /opt/actions-runner

# Download the runner software itself (check GitHub's releases page for the current version number).
# IMPORTANT: <version> is a placeholder — replace both occurrences with a real version (e.g. 2.335.1)
# before running this. An unsubstituted `<version>` makes bash try to interpret the literal `<`/`>`
# characters as input/output redirection, producing a confusing "No such file or directory" error
# about a file called "version" — nothing to do with the actual URL at all. This applies to every
# <angle-bracket> placeholder in this guide, not just this one: always substitute before running.
curl -o actions-runner.tar.gz -L \
  https://github.com/actions/runner/releases/download/v<version>/actions-runner-linux-x64-<version>.tar.gz
tar xzf actions-runner.tar.gz

# One-time registration: tells this runner which repo to listen to, using a short-lived token, gives it a
# name (shows up in GitHub's UI) and labels (workflows target runners by label, see below)
./config.sh \
  --url https://github.com/<org>/<repo> \
  --token <REGISTRATION_TOKEN> \
  --name <runner-name> \
  --labels <env-label> \
  --unattended

# Install it as a systemd service so it runs continuously in the background and restarts on reboot
sudo ./svc.sh install
sudo ./svc.sh start
sudo ./svc.sh status   # expect: active (running)
```

Get the registration token from **GitHub → repo → Settings → Actions → Runners → New self-hosted runner**  — it's single-use and expires after a short time, so generate it right before running `config.sh`. Confirm the runner shows **Idle** with the expected labels in that same GitHub page before relying on it — a workflow whose `runs-on` label doesn't match any registered runner just queues forever with no error message.

For multiple isolated environments/regions that could ever share a runner pool, give each its own **specific** label, not just a shared generic one like `production` — e.g. `production,kenya`, not just `production`. A workflow that matches on the generic label alone can't tell two same-labeled runners apart once a second one exists, and could route a `prod/us` job onto the Kenya box (which would then just fail — its `/opt/kamilora/us/repo` doesn't exist — rather than deploy the wrong thing, but still worth avoiding). If the workflow derives the runner label from the branch name, that derivation has to happen in a job that runs *before* the deploy job — `runs-on` is resolved before any step in that same job executes, so a region computed inside the deploy job's own steps is already too late to influence which runner it lands on; split it into a small upstream job that outputs the region, and reference `needs.<job>.outputs.<name>` from the deploy job's `runs-on`.

> **A deploy step running `sudo` (e.g. reloading nginx) fails in CI with `sudo: a password is required` / `a terminal is required to read the password`**, even though the exact same command works fine when you type it over SSH. GitHub Actions runs non-interactively — there's no terminal for `sudo` to prompt on — so the runner's user needs passwordless sudo configured for that *specific* command (not blanket sudo access):
> ```bash
> sudo visudo -f /etc/sudoers.d/actions-runner-nginx
> ```
> Add one line (`visudo` validates syntax before saving, so a typo here can't lock out sudo entirely):
> ```
> <runner-user> ALL=(ALL) NOPASSWD: /usr/sbin/nginx
> ```
> Verify it actually works non-interactively before re-running the workflow: `sudo -n nginx -s reload` (the `-n` flag mimics CI's lack of a terminal — if this succeeds silently, you're good).

> **A workflow run shows green through every step, then fails at the very end with "Branch '`prod/<region>`' is not allowed to deploy to production due to environment protection rules"** — this is a **GitHub Environment setting**, not anything in the workflow YAML. If a job specifies `environment: production`, GitHub separately lets you restrict which branches are allowed to deploy to that environment at all, under **repo Settings → Environments → production → Deployment branches and tags**. If that list only contains `main` (a common leftover from before a multi-region setup existed), every `prod/<region>` push gets rejected outright, no matter what the workflow file says. Fix: add a rule there for the pattern `prod/*` (covers every region at once) instead of listing branches one at a time, then re-run the failed job — no need to push again. While you're in that settings page, also check whether **required reviewers** are configured on the same environment — if so, every deploy needs a manual approval click in GitHub before the job actually runs, which is fine to want deliberately but easy to be surprised by.
>
> Related conceptual trap: **merging into `main` does not itself trigger a production deploy**, even if a production-labeled runner exists — a workflow only runs when its `on:` trigger matches, and `on: push: branches:` here lists `prod/<region>` branches specifically, not `main`. Runner labels only decide *which machine* executes an already-triggered run; they have no bearing on *whether* a run triggers in the first place. Promoting a change to production means explicitly merging/cherry-picking `main` into the relevant `prod/<region>` branch and pushing that — see the branch-promotion notes in this repo's own README for the exact flow.

### C7. Monitoring & logs

Minimum viable observability, in order of effort:
1. `docker compose logs -f <service>` — tails a container's logs live (`-f` = "follow"). Fine for a single-operator setup.
2. `docker stats` — a live-updating table of each container's CPU/memory/network usage; quick sanity check when something feels slow.
3. Centralized logs (Loki/Grafana, or even just piping `docker compose logs` output to a file rotated by `logrotate` so it doesn't grow forever) — worth it once more than one person needs to debug production, or logs need to survive a container restart.
4. An uptime check hitting the `/health` endpoint from an *external* service (UptimeRobot, Cloudflare health checks, etc.) — cheap and catches the "server died at 2am" case that watching logs manually never will, since nobody's watching at 2am.

### C8. Backup strategy
sudo
Non-negotiable, and separate from Hyper-V checkpoints or cloud provider snapshots — those protect against "the whole VM/instance broke," not "someone ran a bad migration" or "the disk holding both the live data and the snapshot died together":

```bash
# pg_dump produces a logical (SQL-text) backup of the database — portable across Postgres versions, human-inspectable.
# -U <user> specifies the DB user; -T on `compose exec` runs it without allocating a pseudo-terminal (needed for redirecting output cleanly)
docker compose exec -T postgres pg_dump -U <user> <db> > backup-$(date +%F).sql
# $(date +%F) inserts today's date (YYYY-MM-DD) into the filename so backups don't overwrite each other

# Automate this on a schedule via cron, and ship the resulting file OFF this host (S3, another machine, etc.) —
# a backup that lives only on the machine it's backing up doesn't survive that machine's disk failing.
```

Rules of thumb:
- Backups on the same disk as the data protect against nothing but human "oops, dropped the wrong table" (and even then, only if you didn't also drop the backup along with the disk).
- Test restores periodically — an untested backup is a hope, not a backup; you don't want to discover a corrupt dump during an actual incident.
- For anything production-grade, back up the Docker named volumes too (e.g. `redis`, `rabbitmq` state), not just the Postgres database — those hold state that a SQL dump won't capture.

#### Restoring one school from a backup

Restoring a whole dump (`infra/backup/README.md`, "Restoring") turns back every school on the server. To bring back **one** school (deleted by mistake, or damaged by its own users) without touching the others, restore the dump into a scratch database beside the live one and copy that school across with `backend/scripts/copy_school.py`. The script copies the school's rows in one transaction, parents first; it is a dry run unless given `--apply`. On the region host, from `/opt/kamilora/<code>/repo`:

```bash
R=<code>
C="docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.production"
DUMP=/opt/kamilora/$R/backups/predeploy/<file>.dump     # or a nightly dump copied from the backup drive (check its .sha256)
set -a; source infra/.env.production; set +a
SCRATCH="${DATABASE_URL%/*}/restore_scratch"            # the live URL with another database name

# 1. The backup in a scratch database (the live database is untouched).
docker exec kamilora-$R-postgres sh -c 'createdb -U "$POSTGRES_USER" restore_scratch'
docker exec -i kamilora-$R-postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d restore_scratch --no-owner --no-privileges --exit-on-error' < "$DUMP"

# 2. Bring it to the running code's migrations (an older dump may be behind).
REGION=$R $C run --rm -e PYTHONPATH=/app/app -e DATABASE_URL="$SCRATCH" backend alembic upgrade head

# 3. Find the school's company id in the backup.
docker exec kamilora-$R-postgres sh -c 'psql -U "$POSTGRES_USER" -d restore_scratch -c "SELECT c.id, c.company_name, a.state FROM companies c LEFT JOIN tnt_accounts a ON a.school_id = c.id ORDER BY 2"'

# 4. A dry run: what would be copied. Keep the output; it ends with the school's stored files.
REGION=$R $C exec backend python scripts/copy_school.py --from "$SCRATCH" --company <id> | tee restore-<id>.txt

# 5. Copy it. Add --replace when the school still exists and should go back to the backup's state:
#    its current rows are deleted first, in the same transaction, so anything entered since the backup is lost.
REGION=$R $C exec backend python scripts/copy_school.py --from "$SCRATCH" --company <id> --apply

# 6. Drop the scratch database.
docker exec kamilora-$R-postgres sh -c 'dropdb -U "$POSTGRES_USER" restore_scratch'
```

Then:
- **Stored files.** The database holds only their keys, listed at the end of step 4 (`r2` or `local`, then the key). Copy those back from the storage backup: for R2, from the backup drive's `/mnt/backup/uploads/<code>/current/<key>` (or `changed/<date>/` for an older version) to the same key in the bucket, with `rclone copy` and a token that can write; for local storage, into the backend's uploads volume (`/app/app/uploads`) under the same path.
- **The school's account.** A deleted school's account (kept with its name and history) is pointed at the company again, with the state it had in the backup, and gets a "Restored from a backup" line in its history. A school that was closed when the backup was taken is still closed: reopen it from Operator → Schools, which judges it by its dates at once. The change shows within 30 seconds.
- **When it stops.** The script refuses a school that still exists unless `--replace` is given. If the live database refuses a row (most often an email address that another school has taken since), nothing is copied and the message names the row: free it, then run step 5 again.
- On a high-availability stack, run the `docker exec` steps on the database primary.

### C9. Troubleshooting

**Container stuck restarting**
```bash
docker compose -f infra/docker-compose.<env>.yml --env-file infra/.env.<env> logs <service> --tail=50
# --tail=50 shows just the last 50 lines instead of the entire log history — usually enough to see the actual crash
```
Usual suspects: wrong `DATABASE_URL`, missing env var, failed migration.

**Env vars blank on `docker compose up`**
Compose only auto-loads a file literally named `.env` in the current directory. Any other filename (`.env.staging`, `.env.production`) must be passed explicitly with `--env-file`, every time — this is the most common reason a stack starts but every setting reads as empty/default.

**`netplan apply`/`try` fails with `did not find expected '-' indicator`**
YAML indentation error, not a content error — under a `routes:` list, `via:` must sit exactly 2 spaces right of the `-` on the `to:` line above it, not under `routes:` itself and not under the `-`. This is easy to break by pasting into an editor/terminal that reflows indentation; if you hit this, retype the `routes:` block by hand instead of pasting again. See [A5](#a5-post-install-vm-tuning) for the full example.

**`@` in a password breaks `DATABASE_URL`**
The URL parser treats `@` as the separator between credentials and host (`user:pass@host`) — a literal `@` inside the password itself confuses that parsing. Regenerate the password without `@`.

**GitHub Actions deploy stuck in queue**
This means no registered runner has a label matching the workflow's `runs-on:` value. Check **Settings → Actions → Runners** and compare labels exactly (case and spelling both matter).

**`git fetch` fails with "No such device or address" in CI**
The remote URL lost its embedded credentials, or the PAT expired/was revoked. Re-embed a valid token:
```bash
git remote set-url origin https://<username>:<PAT>@github.com/<org>/<repo>.git
```

**nginx serving stale config after deploy**
nginx doesn't reload its config automatically just because a deploy happened — it needs an explicit restart/reload signal:
```bash
docker compose -f infra/docker-compose.<env>.yml --env-file infra/.env.<env> restart nginx
# or, for host-level nginx:
sudo nginx -t && sudo nginx -s reload
```

**Postgres won't start / auth errors after an env change**
Changing DB credentials in the env file doesn't retroactively change the password already baked into an existing Postgres data volume — the container starts with new credentials nothing recognizes. On staging/dev, wipe and let it re-initialize:
```bash
# WARNING: `down -v` deletes the data volumes too — this destroys all data in this stack.
# Staging/dev only. NEVER run this against a production stack unless you have a verified backup already in hand.
docker compose -f infra/docker-compose.<env>.yml --env-file infra/.env.<env> down -v
docker compose -f infra/docker-compose.<env>.yml --env-file infra/.env.<env> up -d
```

**VM-specific**: clock drift after a Hyper-V checkpoint restore → `sudo timedatectl set-ntp true` (re-enables automatic time sync) or `sudo hwclock -s` (forces an immediate resync). For "VM unreachable from the host" or "DHCP never completes," see the gotchas list in [A7](#a7-known-hyper-v-gotchas) — both are almost always a networking/switch issue, not the VM itself.

---

## Quick Reference — Full Setup Order

1. Choose track: [VM](#part-a--hyper-v-vm-setup) or [bare-metal](#part-b--physical--bare-metal-server-setup).
2. Provision the machine and install Ubuntu Server with OpenSSH enabled.
3. Set a static IP (netplan) so the machine's address stops changing on reboot.
4. [Harden](#c1-initial-hardening): non-root user, SSH key-only login, firewall (ufw), unattended-upgrades.
5. [Install Docker](#c2-install-docker) — the runtime everything else in this stack depends on.
6. [Clone the repo, configure env files, first manual deploy](#c3-clone-the-repo--configure-environment) — confirm the app actually runs before automating anything.
7. [Reverse proxy](#c4-reverse-proxy-nginx) — one entry point routing to your app containers.
8. [Expose publicly](#c5-tls--public-exposure--pick-one) — tunnel or certs, based on the decision table, so it's reachable (and encrypted) from outside.
9. [Wire up the self-hosted CI runner](#c6-cicd--self-hosted-github-actions-runner) so future pushes auto-deploy instead of requiring manual steps 6-8 every time.
10. [Monitoring](#c7-monitoring--logs) and [backups](#c8-backup-strategy) — do this before you need them, not after; by definition you can't set up a backup of data you've already lost.

Keep the *guidance* in this file generic across projects — the reasoning, the gotchas, the decision tables. Where a worked example genuinely helps (like C4/C5's concrete `kamilora.conf.template` walkthrough), it's fine to show one real project's actual files rather than staying purely abstract — just adapt the specific filenames/paths for your own project rather than copying them literally. Anything that's *only* meaningful to one project (module names, exact region list) still belongs in that project's own README, not here.
