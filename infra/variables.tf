variable "cloud_id" {
  type        = string
  description = "Идентификатор облака Yandex Cloud."
}

variable "folder_id" {
  type        = string
  description = "Идентификатор каталога Yandex Cloud."
}

variable "prefix" {
  type        = string
  default     = "vvot21"
  description = "Общий префикс имён облачных ресурсов."

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,15}[a-z0-9]$", var.prefix))
    error_message = "Префикс должен содержать 2–17 строчных латинских букв, цифр или дефисов, начинаться с буквы и заканчиваться буквой или цифрой."
  }
}

variable "notes_model" {
  type        = string
  default     = "yandexgpt-5.1"
  description = "Имя модели текстовой генерации Yandex AI Studio."
}
