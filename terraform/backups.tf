# Imported from the job originally created in the web UI, hence the random ID.
resource "proxmox_backup_job" "forgejo_daily" {
  id             = "be91511d-1aba-4d7d-bee3-a678d4dce45b"
  schedule       = "03:30"    # every day at 03:30
  storage        = "backups"  # made by ansible/playbooks/proxmox-host.yml, on a volume off the root disk
  vmid           = ["203"]    # forgejo
  mode           = "snapshot" # back up while running, with no downtime
  compress       = "zstd"
  enabled        = true
  notes_template = "{{guestname}}" # label each backup with the guest's name
  prune_backups = {
    "keep-last" = "4" # also used by forgejo-backup-guard before the job
  }
}

resource "proxmox_backup_job" "hermit_weekly" {
  provider       = proxmox.jotaro
  id             = "hermit-weekly"
  schedule       = "sun 04:00" # Sundays at 04:00
  storage        = "backups"   # made by ansible/playbooks/proxmox-host.yml, on a volume off the root disk
  vmid           = ["200"]     # hermit
  mode           = "snapshot"
  compress       = "zstd"
  enabled        = true
  notes_template = "{{guestname}}"
  prune_backups = {
    "keep-last" = "1"
  }
}
