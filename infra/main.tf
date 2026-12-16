locals {
  name = "${var.prefix}-notes"
  folder_roles = {
    deploy = ["storage.admin", "ymq.admin", "ydb.editor"]
    app    = ["ymq.writer", "ai.speechkit-stt.user", "ai.languageModels.user"]
    invoke = ["ymq.reader"]
  }
  folder_memberships = {
    for grant in flatten([
      for account, roles in local.folder_roles : [
        for role in roles : { account = account, role = role }
      ]
    ]) : "${grant.account}/${grant.role}" => grant
  }
}

resource "yandex_iam_service_account" "roles" {
  for_each = local.folder_roles
  name     = "${local.name}-${each.key}"
}

resource "yandex_resourcemanager_folder_iam_member" "roles" {
  for_each  = local.folder_memberships
  folder_id = var.folder_id
  role      = each.value.role
  member    = "serviceAccount:${yandex_iam_service_account.roles[each.value.account].id}"
}

resource "yandex_iam_service_account_static_access_key" "deploy" {
  service_account_id = yandex_iam_service_account.roles["deploy"].id
  description        = "${local.name}-deploy-key"
  depends_on         = [yandex_resourcemanager_folder_iam_member.roles]
}

resource "yandex_iam_service_account_static_access_key" "app" {
  service_account_id = yandex_iam_service_account.roles["app"].id
  description        = "${local.name}-app-key"
}

resource "yandex_storage_bucket" "files" {
  bucket        = "${local.name}-${substr(var.folder_id, -8, 8)}"
  folder_id     = var.folder_id
  access_key    = yandex_iam_service_account_static_access_key.deploy.access_key
  secret_key    = yandex_iam_service_account_static_access_key.deploy.secret_key
  force_destroy = true

  anonymous_access_flags {
    read        = false
    list        = false
    config_read = false
  }

  lifecycle_rule {
    id      = "${local.name}-temporary"
    enabled = true
    filter {
      prefix = "tmp/"
    }

    expiration {
      days = 2
    }
  }
}

resource "yandex_storage_bucket_iam_binding" "app" {
  bucket  = yandex_storage_bucket.files.id
  role    = "storage.editor"
  members = ["serviceAccount:${yandex_iam_service_account.roles["app"].id}"]
}

resource "yandex_message_queue" "jobs" {
  name                       = "${local.name}-queue"
  access_key                 = yandex_iam_service_account_static_access_key.deploy.access_key
  secret_key                 = yandex_iam_service_account_static_access_key.deploy.secret_key
  visibility_timeout_seconds = 600
  message_retention_seconds  = 4 * 24 * 60 * 60
}

resource "yandex_ydb_database_serverless" "jobs" {
  name                = "${local.name}-db"
  deletion_protection = false
}

resource "yandex_ydb_database_iam_binding" "app" {
  database_id = yandex_ydb_database_serverless.jobs.id
  role        = "ydb.editor"
  members     = ["serviceAccount:${yandex_iam_service_account.roles["app"].id}"]
}

resource "aws_dynamodb_table" "jobs" {
  name         = "${local.name}-jobs"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "id"

  attribute {
    name = "id"
    type = "S"
  }
}

locals {
  source_dir = abspath("${path.module}/..")
  package_files = concat(
    ["Dockerfile", ".dockerignore", "requirements.txt", "infra/build_package.sh"],
    sort([for file in fileset(local.source_dir, "app/**") : file if !strcontains(file, "__pycache__/")])
  )
  package_hash = sha256(join("", [for file in local.package_files : filesha256("${local.source_dir}/${file}")]))
  package_path = abspath("${path.module}/.terraform/package-${local.package_hash}.zip")
}

resource "terraform_data" "package" {
  triggers_replace = local.package_hash

  provisioner "local-exec" {
    command = "sh \"$SOURCE_DIR/infra/build_package.sh\""
    environment = {
      SOURCE_DIR   = local.source_dir
      PACKAGE_PATH = local.package_path
    }
  }
}

resource "yandex_storage_object" "package" {
  bucket       = yandex_storage_bucket.files.id
  key          = "deploy/${local.name}-${local.package_hash}.zip"
  access_key   = yandex_iam_service_account_static_access_key.deploy.access_key
  secret_key   = yandex_iam_service_account_static_access_key.deploy.secret_key
  source       = local.package_path
  source_hash  = local.package_hash
  content_type = "application/zip"
  depends_on   = [terraform_data.package]

  lifecycle {
    create_before_destroy = true
  }
}

resource "yandex_function" "app" {
  for_each           = { web = 15, worker = 480 }
  name               = "${local.name}-${each.key}"
  runtime            = "python312"
  entrypoint         = "index.${each.key}"
  memory             = each.key == "web" ? 384 : 2048
  tmpfs_size         = each.key == "web" ? null : 512
  concurrency        = each.key == "web" ? 4 : 1
  execution_timeout  = tostring(each.value)
  service_account_id = yandex_iam_service_account.roles["app"].id
  user_hash          = local.package_hash

  package {
    bucket_name = yandex_storage_bucket.files.id
    object_name = yandex_storage_object.package.key
  }

  environment = {
    BUCKET        = yandex_storage_bucket.files.bucket
    DOCUMENT_API  = yandex_ydb_database_serverless.jobs.document_api_endpoint
    TABLE_NAME    = aws_dynamodb_table.jobs.name
    QUEUE_URL     = yandex_message_queue.jobs.id
    FOLDER_ID     = var.folder_id
    NOTES_MODEL   = var.notes_model
    S3_ACCESS_KEY = yandex_iam_service_account_static_access_key.app.access_key
    S3_SECRET_KEY = yandex_iam_service_account_static_access_key.app.secret_key
  }

  depends_on = [yandex_storage_bucket_iam_binding.app, yandex_ydb_database_iam_binding.app]
}

resource "yandex_function_iam_binding" "invoke" {
  for_each    = yandex_function.app
  function_id = each.value.id
  role        = "functions.functionInvoker"
  members     = ["serviceAccount:${yandex_iam_service_account.roles["invoke"].id}"]
}

resource "yandex_function_trigger" "queue" {
  name = "${local.name}-queue-trigger"

  message_queue {
    queue_id           = yandex_message_queue.jobs.arn
    service_account_id = yandex_iam_service_account.roles["invoke"].id
    batch_size         = 1
    batch_cutoff       = "0"
  }

  function {
    id                 = yandex_function.app["worker"].id
    service_account_id = yandex_iam_service_account.roles["invoke"].id
  }

  depends_on = [yandex_function_iam_binding.invoke]
}

resource "yandex_function_trigger" "recover" {
  name = "${local.name}-recovery-trigger"

  timer {
    cron_expression = "0/5 * * * ? *"
  }

  function {
    id                 = yandex_function.app["worker"].id
    service_account_id = yandex_iam_service_account.roles["invoke"].id
  }

  depends_on = [yandex_function_iam_binding.invoke]
}

resource "yandex_api_gateway" "web" {
  name = "${local.name}-gateway"
  spec = templatefile("${path.module}/openapi.yaml", {
    service_account_id = yandex_iam_service_account.roles["invoke"].id
    function_id        = yandex_function.app["web"].id
  })
  depends_on = [yandex_function_iam_binding.invoke]
}
