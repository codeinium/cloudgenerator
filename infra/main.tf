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

resource "yandex_container_registry" "app" {
  name = "${local.name}-registry"
}

resource "yandex_container_registry_iam_binding" "app" {
  registry_id = yandex_container_registry.app.id
  role        = "container-registry.images.puller"
  members     = ["serviceAccount:${yandex_iam_service_account.roles["app"].id}"]
}

resource "terraform_data" "registry_cleanup" {
  input = {
    registry_id = yandex_container_registry.app.id
    script      = abspath("${path.module}/registry_cleanup.py")
  }

  provisioner "local-exec" {
    when    = destroy
    command = "python3 \"$CLEANUP_SCRIPT\" \"$REGISTRY_ID\""
    environment = {
      CLEANUP_SCRIPT = self.input.script
      REGISTRY_ID    = self.input.registry_id
    }
  }
}

locals {
  source_dir = abspath("${path.module}/..")
  image_files = concat(
    ["Dockerfile", ".dockerignore", "requirements.txt"],
    sort([for file in fileset(local.source_dir, "app/**") : file if !strcontains(file, "__pycache__/")])
  )
  tag   = substr(sha256(join("", [for file in local.image_files : filesha256("${local.source_dir}/${file}")])), 0, 20)
  image = "cr.yandex/${yandex_container_registry.app.id}/${local.name}-app:${local.tag}"
}

resource "terraform_data" "image" {
  triggers_replace = local.image
  depends_on       = [terraform_data.registry_cleanup]

  provisioner "local-exec" {
    command = "sh \"$SOURCE_DIR/infra/build_image.sh\""
    environment = {
      SOURCE_DIR = local.source_dir
      IMAGE      = local.image
    }
  }
}

resource "yandex_serverless_container" "app" {
  for_each           = { web = 15, worker = 480 }
  name               = "${local.name}-${each.key}"
  cores              = 1
  memory             = each.key == "web" ? 256 : 2048
  concurrency        = each.key == "web" ? 4 : 1
  execution_timeout  = "${each.value}s"
  service_account_id = yandex_iam_service_account.roles["app"].id

  image {
    url = local.image
    environment = {
      APP_ROLE      = each.key
      BUCKET        = yandex_storage_bucket.files.bucket
      DOCUMENT_API  = yandex_ydb_database_serverless.jobs.document_api_endpoint
      TABLE_NAME    = aws_dynamodb_table.jobs.name
      QUEUE_URL     = yandex_message_queue.jobs.id
      FOLDER_ID     = var.folder_id
      NOTES_MODEL   = var.notes_model
      S3_ACCESS_KEY = yandex_iam_service_account_static_access_key.app.access_key
      S3_SECRET_KEY = yandex_iam_service_account_static_access_key.app.secret_key
    }
  }

  depends_on = [
    terraform_data.image, yandex_container_registry_iam_binding.app,
    yandex_storage_bucket_iam_binding.app, yandex_ydb_database_iam_binding.app
  ]
}

resource "yandex_serverless_container_iam_binding" "invoke" {
  for_each     = yandex_serverless_container.app
  container_id = each.value.id
  role         = "serverless-containers.containerInvoker"
  members      = ["serviceAccount:${yandex_iam_service_account.roles["invoke"].id}"]
}

resource "yandex_function_trigger" "queue" {
  name = "${local.name}-queue-trigger"

  message_queue {
    queue_id           = yandex_message_queue.jobs.arn
    service_account_id = yandex_iam_service_account.roles["invoke"].id
    batch_size         = 1
    batch_cutoff       = "0"
  }

  container {
    id                 = yandex_serverless_container.app["worker"].id
    service_account_id = yandex_iam_service_account.roles["invoke"].id
  }

  depends_on = [yandex_serverless_container_iam_binding.invoke]
}

resource "yandex_function_trigger" "recover" {
  name = "${local.name}-recovery-trigger"

  timer {
    cron_expression = "0/5 * * * ? *"
  }

  container {
    id                 = yandex_serverless_container.app["worker"].id
    service_account_id = yandex_iam_service_account.roles["invoke"].id
    path               = "/recover"
  }

  depends_on = [yandex_serverless_container_iam_binding.invoke]
}

resource "yandex_api_gateway" "web" {
  name = "${local.name}-gateway"
  spec = templatefile("${path.module}/openapi.yaml", {
    service_account_id = yandex_iam_service_account.roles["invoke"].id
    container_id       = yandex_serverless_container.app["web"].id
  })
  depends_on = [yandex_serverless_container_iam_binding.invoke]
}
