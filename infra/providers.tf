terraform {
  required_version = ">= 1.5.0"
  required_providers {
    yandex = {
      source  = "yandex-cloud/yandex"
      version = "0.238.0"
    }
    aws = {
      source  = "hashicorp/aws"
      version = "5.100.0"
    }
  }
}

provider "yandex" {
  cloud_id  = var.cloud_id
  folder_id = var.folder_id
}

provider "aws" {
  region     = "ru-central1"
  access_key = yandex_iam_service_account_static_access_key.deploy.access_key
  secret_key = yandex_iam_service_account_static_access_key.deploy.secret_key

  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_region_validation      = true
  skip_requesting_account_id  = true

  endpoints {
    dynamodb = yandex_ydb_database_serverless.jobs.document_api_endpoint
  }
}
