# Downloads the official Ubuntu 24.04 cloud image onto the Proxmox host.
resource "proxmox_download_file" "ubuntu_2404" {
  node_name    = var.proxmox_node
  datastore_id = var.image_datastore
  content_type = "import"
  url          = "https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img"

  # The file is really qcow2 despite the .img name. Proxmox decides the
  # format from the extension, so we rename it.
  file_name = "noble-server-cloudimg-amd64.qcow2"
  # Don't re-download when Ubuntu publishes a new "current" image.
  # Update the image on purpose, not by surprise.
  overwrite = false
}

# The same image on jotaro, for crazy-diamond. Each host needs its own copy.
resource "proxmox_download_file" "ubuntu_2404_jotaro" {
  provider     = proxmox.jotaro
  node_name    = "jotaro"
  datastore_id = var.image_datastore
  content_type = "import"
  url          = "https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img"
  file_name    = "noble-server-cloudimg-amd64.qcow2"
  overwrite    = false
}

# Keep the existing Ubuntu 26.04 image on joseph for recovery.
resource "proxmox_download_file" "ubuntu_2604" {
  node_name    = var.proxmox_node
  datastore_id = var.image_datastore
  content_type = "import"
  url          = "https://cloud-images.ubuntu.com/resolute/current/resolute-server-cloudimg-amd64.img"
  file_name    = "resolute-server-cloudimg-amd64.qcow2"
  overwrite    = false
}

# Ubuntu 26.04 for hermit on jotaro.
resource "proxmox_download_file" "ubuntu_2604_jotaro" {
  provider     = proxmox.jotaro
  node_name    = "jotaro"
  datastore_id = var.image_datastore
  content_type = "import"
  url          = "https://cloud-images.ubuntu.com/resolute/current/resolute-server-cloudimg-amd64.img"
  file_name    = "resolute-server-cloudimg-amd64.qcow2"
  overwrite    = false
}
