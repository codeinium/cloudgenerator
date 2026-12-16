# Генератор конспектов лекций

Веб-приложение по публичной ссылке на MP4 с Яндекс Диска распознаёт речь и готовит конспект в PDF с названием лекции. Новые задачи сразу появляются в общем списке. Готовый PDF доступен из списка задач.

Решение [домашнего задания № 2](https://docs.itiscl.ru/vvot/2026-2027/hw/hw02/). Компоненты, последовательности запросов и модель сбоев описаны в [ARCHITECTURE.md](ARCHITECTURE.md).

## Развёртывание

Нужны Terraform ≥ 1.5, Python ≥ 3.10, Yandex Cloud CLI с настроенным профилем и запущенный Docker с Buildx. Для IAM-токена нужны права на создание ресурсов, назначение ролей сервисным аккаунтам и загрузку образов в учебном каталоге.

```sh
export YC_TOKEN="$(yc iam create-token)"
export TF_VAR_cloud_id="$(yc config get cloud-id)"
export TF_VAR_folder_id="$(yc config get folder-id)"
export TF_VAR_prefix=vvot21
terraform -chdir=infra init
terraform -chdir=infra validate
terraform -chdir=infra apply
terraform -chdir=infra output -raw site_url
```

Terraform использует Docker для упаковки статических Linux-бинарников FFmpeg и приложения. ZIP загружается в приватный Object Storage и разворачивается в Cloud Functions. Имя каждого ресурса начинается с `prefix-`. Для глобального имени бакета добавляется часть идентификатора каталога. Триггер очереди может начать работу через несколько минут после создания.

Для развёртывания используются API Gateway, Cloud Functions, Message Queue, Managed Service for YDB, Object Storage, IAM и Resource Manager. Обработчик обращается к SpeechKit, AI Studio и API Яндекс Диска. Ключи Terraform помечены чувствительными и остаются в локальном state. Храните state в закрытом месте.

## Проверка

Откройте выведенный HTTPS-адрес. Введите название лекции и публичную ссылку на MP4 размером до 440 МиБ с аудиодорожкой до 4 часов. На странице списка можно вручную обновлять статусы и скачать готовый конспект.

Скрипт ниже проверяет девять сценариев задания. Передайте две публичные ссылки на разные записи лекций и одну недоступную ссылку Яндекс Диска (например, со снятым общим доступом). Для первого сценария условие рекомендует запись длительностью 5–10 минут.

```sh
python3 scripts/smoke.py "$(terraform -chdir=infra output -raw site_url)" \
  '<публичная ссылка на MP4>' '<другая публичная ссылка на MP4>' '<недоступная ссылка>'
```

Для локальной проверки без доступа к облаку установите зависимости и запустите встроенные тесты Python.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=app python3 -m unittest discover -s tests -v
```

## Удаление ресурсов

После тестирования обновите `YC_TOKEN`, если срок действия истёк, и выполните `terraform -chdir=infra destroy` с теми же переменными. Terraform удалит управляемый бакет с PDF и пакетом развёртывания, таблицу задач, очередь, функции и триггеры.
