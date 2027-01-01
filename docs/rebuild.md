# Rebuilding the homelab

The order to bring everything back, and the steps that are still manual.
Each step assumes the ones above it are done.

**Two repos.** This one owns the two Proxmox hosts, joseph and jotaro, their guests and everything inside them
up to Kubernetes. The cluster's contents (Argo CD, the apps and their SOPS-encrypted secrets) live in
the gitops repo, `Joyaroin/morioh-cho-gitops` on GitHub.

**Where the secrets are:**

| Secret | Where |
|---|---|
| Proxmox API tokens (one per host) | `terraform/terraform.tfvars`, on the Mac only |
| SOPS age key (decrypts every cluster secret in the gitops repo) | Bitwarden (`homelab/sops-age-key`); the gitops repo's `bootstrap/install` reads it |
| Forgejo registry token (for hermit) | Bitwarden. k3s needs it to pull lab images, so Ansible sets it on the node rather than the cluster |
| Forgejo cleanup token | On hermit in `/etc/forgejo-retention.token` (root, 0600). Reissue a separate `write:package` token on rebuild. |
| Tailscale auth keys | Make a new one-off key each time: admin console → Settings → Keys |
| Tailscale OAuth client (for Terraform) | Bitwarden, and `terraform/terraform.tfvars` |
| Gmail app password (the hosts' notifications) | Bitwarden. Pass it to `proxmox-host.yml` once, without spaces: `-e gmail_app_password=...` |
| Cloudflare API token (for Terraform) | Bitwarden (`homelab/cloudflare-token`), and `terraform/terraform.tfvars` on the Mac only. Scopes below |
| R2 key for the `resume-agent` bucket (Litestream backups) | Made by hand, never through Terraform. Bitwarden (`homelab/r2-resume-agent`); the gitops repo's SOPS Secret uses it |
| R2 key for the Terraform state | Bitwarden (`mediasafe/r2-terraform-state`), and `terraform/backend.credentials.hcl` |
| crazy-diamond's own credentials: a read-only Proxmox token per host, a read-only Cloudflare token (`homelab/crazy-diamond-cloudflare`, scopes below), a Tailscale OAuth client, an R2 key | Bitwarden (`homelab/crazy-diamond-*`), `terraform/deploy/terraform.tfvars` and `terraform/deploy/backend.credentials.hcl` on the Mac, and `/etc/deploy` on crazy-diamond, where `crazy-diamond.yml` copies them |
| crazy-diamond's SSH key | `/etc/deploy` on crazy-diamond. `crazy-diamond.yml` makes it, so there's nothing to keep |

**Cloudflare token scopes**, all on the account or on `mediasafe.space`. `homelab/cloudflare-token` gets Edit,
`homelab/crazy-diamond-cloudflare` the same five with Read:

- Account → Workers R2 Storage
- Account → Cloudflare Tunnel
- Zone → DNS
- Zone → Zone Settings
- Zone → Cache Rules

Terraform only manages the `resume-agent` bucket so far (`terraform/cloudflare.tf`). The other scopes are for
MediaSafe's DNS, tunnel and cache ruleset, which move here next.

## 1. Proxmox hosts (manual)

joseph runs Forgejo (203) and echoes (205, CI). jotaro runs hermit (200, k3s)
and crazy-diamond (206, deploys). Each host has its own Proxmox API and a
local `backups` volume. Each also has an `incoming` volume for copies from
the other host. Do these steps on each one.

1. Install Proxmox VE. Keep the default disk layout: `local` and `local-lvm`.
2. Install Tailscale and run `tailscale up` (no extra flags).
3. Add the Mac's SSH key to `/root/.ssh/authorized_keys`.
4. Set up the host's storage, plus the Terraform role and user:

   ```sh
   cd ansible
   ansible-playbook playbooks/proxmox-host.yml -e gmail_app_password=...
   ```

5. Create the API token by hand. The playbook doesn't create it, so the
   secret never passes through Ansible:

   ```sh
   pveum user token add terraform@pve provider --privsep 0
   ```

   `--privsep 0` makes the token use the user's role. Put
   `terraform@pve!provider=<secret>` in `terraform/terraform.tfvars` (see
   `terraform.tfvars.example`): joseph's as `proxmox_api_token`, jotaro's
   as `proxmox_jotaro_api_token`.

   Then crazy-diamond's, which can only read (its role is `DeployRead`):

   ```sh
   pveum user token add deploy@pve plan --privsep 0
   ```

   It goes in `terraform/deploy/terraform.tfvars` the same way, as
   `deploy@pve!plan=<secret>`.

## 2. Forgejo: restore, don't rebuild

Forgejo is the one guest whose value is its data, so it comes back from a backup.
Do this **before** `terraform apply`, or Terraform creates an empty container
in its place:

```sh
pct restore 203 /mnt/backups/dump/vzdump-lxc-203-<newest>.tar.zst --storage local-lvm
pct start 203
```

If joseph's disk is lost, use jotaro's **incoming → Backups**. On jotaro,
run the following with the chosen archive name. Check the hash again after
copying the archive and its receipt to the rebuilt joseph's mounted
`/mnt/backups/dump` before running the restore above.

```sh
pvesm list incoming
cd /mnt/peer-backups/dump
sha256sum -c vzdump-lxc-203-<newest>.tar.zst.sha256
```

Use the same procedure in reverse for hermit's `.vma.zst` archive. Restore to
the rebuilt jotaro with `qmrestore`. Check IDs first. Joseph may still have
a stopped rollback VM at 200. Never overwrite it or boot a duplicate guest.

Joseph keeps four Forgejo archives. Before each backup, the hook checks for
66 GiB free (the 64 GiB rootfs plus overhead). If space is tight it asks
Proxmox to prune only CT 203, retaining four and respecting protection.
If the remaining space is insufficient the job fails before writing.
Review the guard threshold when growing the container. Preview on joseph
with `pvesm prune-backups backups --type lxc --vmid 203 --keep-last 4 --dry-run 1`.

### Copies between the hosts

| Host | Local backups on 200 GiB | Incoming copies | Incoming volume |
| --- | --- | --- | --- |
| joseph | Four daily Forgejo archives | One Hermit archive | 80 GiB |
| jotaro | One weekly Hermit archive | Two Forgejo archives | 200 GiB |

These are thin volumes on each machine's SSD. The limits can exceed the
physical space left. Both the previous and new archives must fit during
rotation. If the files grow too large, the copy stops and keeps the previous
one. Both hosts are in the same home, so an off-site copy is still useful.

After rebuilding a host, remove its obsolete backup reader key from the
surviving host's root authorized keys. Confirm both hosts' SSH fingerprints
and run `ansible-playbook playbooks/proxmox-host.yml` from `ansible/` with
both hosts reachable. Ansible exchanges public keys and pins host keys.
Private keys stay on the machines. Each key can only list, hash and read
the designated guest's completed archives from the other host's LAN IP.

Every 15 minutes `peer-backup.timer` checks for new archives. The service
compares the source and destination SHA-256 digests before publishing a file
in `/mnt/peer-backups/dump`. Only then can it expire older copies with receipts.
Protected copies stay. An interrupted transfer can resume from `.partial`.

Check `journalctl -u peer-backup.service` on the receiving host after an
alert. The timer retries automatically. Failures email the Proxmox admin
at most once a day during a continuous incident. These include archives
over 36 hours old for Forgejo or 8 days for Hermit, and thin pool data or
metadata at 80% or higher. Copies must leave at least 10% of the pool free.
Inspect `lvs pve/data`, `df -h /mnt/backups /mnt/peer-backups` and
`pvesm list incoming`. After a fix, run `systemctl start peer-backup.service`.

## 3. Terraform

The state is in R2, not on the Mac, so a new machine picks up where the old
one left off. Put the R2 key in `terraform/backend.credentials.hcl`:

```hcl
access_key = "<username of mediasafe/r2-terraform-state>"
secret_key = "<password of mediasafe/r2-terraform-state>"
```

```sh
cd terraform
terraform init -backend-config=backend.credentials.hcl
terraform apply
```

R2 keeps no old versions of the state. After an apply that matters, keep a
copy: `terraform state pull > ~/core-infra-tfstate-$(date +%F).json`.

This downloads the Ubuntu images and creates echoes on joseph and hermit
and crazy-diamond on jotaro. Forgejo backs up daily on joseph. Hermit backs
up weekly on jotaro. Each job writes to its own host's `backups` storage.

When moving a guest between these hosts, save the state first. Allow SSH
from the new jump host before removing the old firewall rule. Stop the VM,
disable autostart and restore its backup on the destination with the same
VM ID and MAC. Only start one copy. Enable autostart on the new copy.
Update the provider, node, image and backup job, plus the inventory and
crazy-diamond's SSH destinations. Review a Terraform refresh-only plan to
confirm the new node before saving the refreshed state. Check the full
plan for replacements. Verify any changed SSH host key through the Proxmox
guest agent and rerun `crazy-diamond.yml` to refresh deploy access.

## 4. Inside the guests

From `ansible/`:

```sh
ansible-playbook playbooks/runner.yml -e tailscale_authkey=tskey-...   # tag:ci key
ansible-playbook playbooks/hermit.yml -e tailscale_authkey=tskey-... -e registry_password=...
ansible-playbook playbooks/crazy-diamond.yml -e tailscale_authkey=tskey-...  # tag:deploy key; run it last
```

`crazy-diamond.yml` goes last because it reaches every other host: it lets
crazy-diamond's SSH key into the guests, lets it through joseph and jotaro
(and only through), and trusts their host keys. It needs crazy-diamond's own
credentials on the Mac first, in `terraform/deploy/`:

- `terraform.tfvars`: a copy of `terraform/terraform.tfvars` with crazy-diamond's
  own secrets: the two `deploy@pve!plan` tokens (step 1), a Tailscale OAuth
  client of its own (admin console → Settings → OAuth clients, Policy File and
  DNS write scopes), and a read-only Cloudflare token as `cloudflare_api_token`
  (`homelab/crazy-diamond-cloudflare`, scopes under "Where the secrets are").
- `backend.credentials.hcl`: an R2 API token of its own (Cloudflare → R2 →
  Manage API tokens, Object Read & Write, the `mediasafe-tfstate` bucket only).
  R2 can't narrow a token below a bucket, so it can also read the Cloudflare
  stack's state there.

Run it from the Mac, never from CI, and again whenever a host is rebuilt (its
host key changes) or a file in `terraform/deploy/` changes.

The first run on a new host stops at SSH host key verification. Accept the
key once:
`ssh -o StrictHostKeyChecking=accept-new -J root@<host>.tailf69bc5.ts.net <user>@<ip>`,
where `<host>` is the guest's Proxmox host (joseph for echoes, jotaro for hermit and crazy-diamond).

After the first run, the extra `-e` values aren't needed. Re-running any
playbook should report `changed=0`.

`runner.yml` also firewalls echoes off from the home network, in both
directions, for the VM and for the job containers Docker runs on it. It can
still reach the internet, DNS on the router, and the tailnet. Two exceptions
on the home network: SSH in from joseph (how Ansible gets there), and one UDP
port out to forgejo, which is Tailscale's direct path to git. If a rule locks
Ansible out, switch the firewall off from joseph with
`qm guest exec 205 -- ufw disable`.

### Registry cleanup

On a fresh hermit, create a dedicated Forgejo access token for adham with
only `write:package`. Store it as one line in `/etc/forgejo-retention.token`,
owned by root with mode 0600. Revoke the old token after a rebuild.
The token can modify packages this account can access. The script limits
deletions to commit tags on projects/lab, projects/heaven-door and
projects/resume-agent. Keep the allowlist in sync with new deployments.

At 06:00 UTC each day, hermit's `forgejo-retention.timer` keeps the five
newest builds per app, every build from the last seven days and current
workload tags and digests. It checks Argo CD and Kubernetes before deleting
and stops if the deployment information is missing, unhealthy or stale.
Older rollbacks may require rebuilding the commit. Forgejo's separate
[package cleanup job](https://forgejo.org/docs/latest/admin/config-cheat-sheet/#cron---cleanup-expired-packages-croncleanup_packages)
reclaims unreferenced data later. To preview and inspect the last run on hermit, run

```sh
sudo python3 /usr/local/sbin/registry_retention.py
sudo journalctl -u forgejo-retention.service -n 50
```

### Deploys

`.forgejo/workflows/deploy.yml` runs on crazy-diamond: a plan posted on each
pull request, an apply on each merge (see the file's header). Two settings
it relies on are made by hand in Forgejo, under the repo's Settings → Branches,
in the rule for `main`:

- **Block merge if pull request is outdated**, so the plan a merge applies is
  the one the PR showed.
- Merges through pull requests only, with no direct pushes to `main`.

A merge applies the Tailscale policy and DNS, `runner.yml` and `hermit.yml`.
crazy-diamond can't do the rest, so the Mac does, with `scripts/deploy apply`
(it shows the Terraform plan and asks first, then runs every playbook):

- any Proxmox or Cloudflare change: plan-guard refuses the plan (its tokens
  can only read), and the merge applies nothing at all, Tailscale included.
  Merge, then run `scripts/deploy apply`. An import that changes nothing isn't
  a change.
- `proxmox-host.yml` and `crazy-diamond.yml`. The merge doesn't run them; the
  weekly drift check notices if they're left unapplied.

## 5. Tailscale admin console (manual)

- **DNS:** Terraform sets it (`terraform/tailscale.tf`): MagicDNS on, no
  custom nameservers. The access rules are in `terraform/tailscale-policy.hujson`.
- **hermit's machine page → Edit IP:** set it back to `100.80.32.26`. The k3s
  certificate and the kubeconfig name that IP.
- Remove the dead machines, and rename any new one that came back with a `-1`
  suffix.

## 6. The cluster

In the gitops repo, follow "Bootstrapping a cluster" in its README:
1. Fetch the kubeconfig.
2. Unlock Bitwarden (`export BW_SESSION="$(bw unlock --raw)"`) and run
   `bootstrap/install`. It installs Argo CD with the SOPS age key, and Argo CD
   brings back everything else, secrets included. Disk or no disk, nothing
   else needs restoring.

## 7. Router (manual)

Home DNS uses the router's own resolver, so nothing should need changing.

## After any power cut

Nothing to do: once both hosts and hermit have booted, every app comes back on its
own. (Until December 2026 Vault had to be unsealed by hand here; ADR 0004 in
MediaSafe replaced it with SOPS.)
