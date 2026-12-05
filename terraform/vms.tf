# k3s node running staging and production. App data lives in cloud Postgres and
# the cluster's secrets in the gitops repo (SOPS), so nothing on this disk is the only copy.
# Rebuild: ansible/playbooks/hermit.yml, then the gitops repo's bootstrap/.
resource "proxmox_virtual_environment_vm" "hermit" {
  name          = "hermit"
  node_name     = var.proxmox_node
  vm_id         = 200
  scsi_hardware = "virtio-scsi-single"

  agent {
    enabled = true
  }

  cpu {
    cores = 6
    type  = "host"
  }

  memory {
    dedicated = 7168
    # Turns the balloon device on, with its floor at the full size so Proxmox never takes memory back. The device is
    # there for its reports: the UI shows the guest's own memory use (page cache counts as used) instead of the host's
    # view, and freed pages go back to joseph. Adding it to a running VM reboots the VM.
    floating = 7168
  }

  disk {
    datastore_id = var.vm_datastore
    interface    = "scsi0"
    import_from  = proxmox_download_file.ubuntu_2604.id # only used when the VM is created
    size         = 80
    discard      = "on"
    iothread     = true
    ssd          = true
  }

  network_device {
    bridge      = "vmbr0"
    mac_address = "BC:24:11:81:10:7B"
  }

  operating_system {
    type = "l26"
  }

  serial_device {}

  vga {
    type = "serial0"
  }

  initialization {
    dns {
      domain  = "tailf69bc5.ts.net"
      servers = [var.gateway]
    }

    ip_config {
      ipv4 {
        address = "dhcp"
      }
    }

    user_account {
      username = "adham"
      keys     = [trimspace(file(pathexpand(var.ssh_public_key_path)))]
    }
  }

  lifecycle {
    prevent_destroy = true
    # The running VM was installed before this line existed, and changing the
    # source image would replace the VM. So it only applies to a fresh build.
    ignore_changes = [disk[0].import_from]
  }
}

# CI runner (Forgejo Actions). Disposable: rebuilt from code, not backed up.
# Ansible installs the runner: ansible/playbooks/runner.yml
# It has jotaro to itself, so CI jobs don't compete with hermit on joseph.
resource "proxmox_virtual_environment_vm" "echoes" {
  provider      = proxmox.jotaro
  name          = "echoes"
  node_name     = "jotaro"
  vm_id         = 205
  scsi_hardware = "virtio-scsi-single"

  agent {
    enabled = true
    # The guest agent isn't in the cloud image; Ansible installs it.
    wait_for_ip {
      disabled = true
    }
  }

  cpu {
    cores = 6 # all of jotaro's (i5-8500T, no hyper-threading)
    type  = "host"
  }

  memory {
    dedicated = 9216 # leaves about 6 GB of jotaro's 15 for the host and later guests
    floating  = 9216 # the balloon device, for the guest's own memory reports; see hermit
  }

  disk {
    datastore_id = var.vm_datastore
    import_from  = proxmox_download_file.ubuntu_2404_jotaro.id
    interface    = "scsi0"
    size         = 60
    discard      = "on"
    iothread     = true
    ssd          = true
  }

  network_device {
    bridge = "vmbr0"
  }

  operating_system {
    type = "l26"
  }

  initialization {
    ip_config {
      ipv4 {
        address = "192.168.2.15/24"
        gateway = var.gateway
      }
    }

    user_account {
      username = "adham"
      keys     = [trimspace(file(pathexpand(var.ssh_public_key_path)))]
    }
  }
}

# Deploy runner (Forgejo Actions, this repo only). Runs .forgejo/workflows/deploy.yml: a plan on each pull request,
# an apply on each merge. Unlike echoes it can reach both Proxmox APIs and SSH into every host, so it runs no other
# repo's jobs. Disposable: rebuilt from code, not backed up. Ansible sets it up: ansible/playbooks/crazy-diamond.yml
resource "proxmox_virtual_environment_vm" "crazy_diamond" {
  provider      = proxmox.jotaro
  name          = "crazy-diamond"
  node_name     = "jotaro"
  vm_id         = 206
  scsi_hardware = "virtio-scsi-single"

  agent {
    enabled = true
    # The guest agent isn't in the cloud image; Ansible installs it.
    wait_for_ip {
      disabled = true
    }
  }

  cpu {
    cores = 2 # shared with echoes; one deploy job runs at a time
    type  = "host"
  }

  memory {
    dedicated = 2048
    floating  = 2048 # the balloon device, for the guest's own memory reports; see hermit
  }

  disk {
    datastore_id = var.vm_datastore
    import_from  = proxmox_download_file.ubuntu_2404_jotaro.id
    interface    = "scsi0"
    size         = 20
    discard      = "on"
    iothread     = true
    ssd          = true
  }

  network_device {
    bridge = "vmbr0"
  }

  operating_system {
    type = "l26"
  }

  initialization {
    ip_config {
      ipv4 {
        address = "192.168.2.16/24"
        gateway = var.gateway
      }
    }

    user_account {
      username = "adham"
      keys     = [trimspace(file(pathexpand(var.ssh_public_key_path)))]
    }
  }
}
