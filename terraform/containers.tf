# Git server. Holds this repo, so never let Terraform delete it.
resource "proxmox_virtual_environment_container" "forgejo" {
  node_name     = var.proxmox_node
  start_on_boot = true
  unprivileged  = true

  console {
    enabled   = true
    tty_count = 2
    type      = "tty"
  }

  cpu {
    cores = 2
  }

  memory {
    dedicated = 1024
    swap      = 512
  }

  disk {
    datastore_id = var.vm_datastore
    size         = 20
  }

  features {
    nesting = true
  }

  device_passthrough {
    path = "/dev/net/tun"
  }

  initialization {
    hostname = "forgejo"

    dns {
      servers = [var.gateway]
    }

    ip_config {
      ipv4 {
        address = "192.168.2.14/24"
        gateway = var.gateway
      }
    }
  }

  network_interface {
    name        = "eth0"
    bridge      = "vmbr0"
    mac_address = "BC:24:11:9B:38:80"
  }

  operating_system {
    template_file_id = "local:vztmpl/debian-13-standard_13.6-1_amd64.tar.zst"
    type             = "debian"
  }

  lifecycle {
    prevent_destroy = true
    ignore_changes = [
      timeout_start,
      operating_system[0].template_file_id,
    ]
  }
}
