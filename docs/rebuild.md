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
| Tailscale auth keys | Make a new one-off key each time: admin console → Settings → Keys |
| Tailscale OAuth client (for Terraform) | Bitwarden, and `terraform/terraform.tfvars` |
| Gmail app password (the hosts' notifications) | Bitwarden. Pass it to `proxmox-host.yml` once, without spaces: `-e gmail_app_password=...` |
| R2 key for the Terraform state | Bitwarden (`mediasafe/r2-terraform-state`), and `terraform/backend.credentials.hcl` |
| crazy-diamond's copies of the two files above, and its own SSH key | `/etc/deploy` on crazy-diamond. `crazy-diamond.yml` copies the files from the Mac and makes the key, so there's nothing to keep |

## 1. Proxmox hosts (manual)

joseph runs everything except the runners; jotaro runs echoes (CI) and
crazy-diamond (deploys). They are
separate hosts, not a Proxmox cluster. Do these steps on each one.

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

## 2. Forgejo: restore, don't rebuild

Forgejo is the one guest whose value is its data, so it comes back from a backup.
Do this **before** `terraform apply`, or Terraform creates an empty container
in its place:

```sh
pct restore 203 /mnt/backups/dump/vzdump-lxc-203-<newest>.tar.zst --storage local-lvm
pct start 203
```

Backups are on joseph's backup volume (`/mnt/backups`), which step 1's
`proxmox-host.yml` sets up: a thin volume in `local-lvm`, off the 48G root
disk. That's still joseph's only drive, so this only works if the drive
survived. Until there's a NAS, losing the drive means losing Forgejo.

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

This downloads the Ubuntu images and creates hermit on joseph, and echoes
and crazy-diamond on jotaro. It also sets up the backup jobs, which write to the `backups`
storage that `proxmox-host.yml` made.

## 4. Inside the guests

From `ansible/`:

```sh
ansible-playbook playbooks/runner.yml -e tailscale_authkey=tskey-...   # tag:ci key
ansible-playbook playbooks/hermit.yml -e tailscale_authkey=tskey-... -e registry_password=...
ansible-playbook playbooks/crazy-diamond.yml -e tailscale_authkey=tskey-...  # tag:deploy key; run it last
```

`crazy-diamond.yml` goes last because it reaches every other host: it lets
crazy-diamond's SSH key in and trusts their host keys. Run it from the Mac,
never from CI, and again whenever a host is rebuilt (its host key changes) or
`terraform.tfvars` changes (crazy-diamond has a copy).

The first run on a new host stops at SSH host key verification. Accept the
key once:
`ssh -o StrictHostKeyChecking=accept-new -J root@<host>.tailf69bc5.ts.net <user>@<ip>`,
where `<host>` is the guest's Proxmox host (jotaro for echoes, joseph for the rest).

After the first run, the extra `-e` values aren't needed. Re-running any
playbook should report `changed=0`.

`runner.yml` also firewalls echoes off from the home network, in both
directions, for the VM and for the job containers Docker runs on it. It can
still reach the internet, DNS on the router, and the tailnet. Two exceptions
on the home network: SSH in from jotaro (how Ansible gets there), and one UDP
port out to forgejo, which is Tailscale's direct path to git. If a rule locks
Ansible out, switch the firewall off from jotaro with
`qm guest exec 205 -- ufw disable`.

### Deploys

`.forgejo/workflows/deploy.yml` runs on crazy-diamond: a plan posted on each
pull request, an apply on each merge (see the file's header). Two settings
it relies on are made by hand in Forgejo, under the repo's Settings → Branches,
in the rule for `main`:

- **Block merge if pull request is outdated**, so the plan a merge applies is
  the one the PR showed.
- Merges through pull requests only, with no direct pushes to `main`.

When `scripts/plan-guard` refuses a plan (a destroy, a replace, or a change to
crazy-diamond or forgejo), the merge applies nothing. Read the plan and apply
it from the Mac: `scripts/deploy apply`.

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

Nothing to do: once joseph and hermit have booted, every app comes back on its
own. (Until December 2026 Vault had to be unsealed by hand here; ADR 0004 in
MediaSafe replaced it with SOPS.)
