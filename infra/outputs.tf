output "site_url" {
  value = "https://${yandex_api_gateway.web.domain}"
}

output "bucket_name" {
  value = yandex_storage_bucket.files.bucket
}
