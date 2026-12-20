# D4C's R2 bucket, for resume-agent's Litestream backups. The bucket was made by hand in the Cloudflare dashboard and
# imported here (the import block below), so Terraform only keeps it from being changed or deleted unnoticed.
# projects/resume-agent's deploy/values-staging.yaml and values-production.yaml use it, with the paths
# resume-agent/staging and resume-agent/production.
#
# Its access key (R2 → Manage R2 API Tokens, Object Read & Write, this bucket only) is also made by hand and never goes
# through Terraform: the key's secret would land in the state. It is in Bitwarden (homelab/r2-resume-agent).
#
# location, jurisdiction and storage_class are left out: the provider fills them in from what the import reads, so the
# plan shows the import and no change. If a plan ever shows one changing, set it here to the imported value.
resource "cloudflare_r2_bucket" "resume_agent" {
  account_id = var.cloudflare_account_id
  name       = "resume-agent"
}

# The ID is <account id>/<bucket name>/<jurisdiction>. A bucket made without picking a jurisdiction is "default".
import {
  to = cloudflare_r2_bucket.resume_agent
  id = "${var.cloudflare_account_id}/resume-agent/default"
}
