# Vio Games

Портал для двух Unity WebGL-игр с общим входом по email.

- [SnowZippy](http://localhost:8000/play/snowzippy) — бесконечный раннер. Управление стрелками, WASD, пробелом или свайпами.
- [Ворота Хогвартса](http://localhost:8000/play/hogwarts) — визуальная новелла с развилками. Диалог продвигается кликом, пробелом или Enter.

## Локальный запуск

Выполните команды из корня проекта при запущенном Docker.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose up -d --build
```

Откройте [портал](http://localhost:8000), запросите код на `player@example.com` и возьмите его из [Mailpit](http://localhost:8025). Для остановки используйте `docker compose down`.

## Как работает

FastAPI отдаёт интерфейс и проверяет доступ к файлам обеих игр. Код входа действует 5 минут, доступно до 5 попыток. При первом входе создаётся аккаунт. Токены хранятся в HttpOnly-cookie, сессии и коды — в PostgreSQL. Сессия обновляется автоматически и отзывается при выходе.

Сборки лежат в `games/snowzippy/` и `games/hogwarts/`. Кнопка с иконкой углов в плеере разворачивает выбранную игру. [Источники ассетов](THIRD_PARTY_NOTICES.md).

## Тесты

```powershell
docker compose --profile test run --build --rm tests
```

Для браузерного теста сначала запустите локальный портал.

```powershell
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
$env:TEST_LIVE_URL = "http://localhost:8000"
python -m pytest -q tests/test_browser.py
```

## Размещение

Render запускает `Dockerfile` через `render.yaml` и подключается к Neon через `DATABASE_URL`. Для почты используются `MAIL_FROM`, `MAIL_RELAY_URL` и `MAIL_RELAY_SECRET`.

На SprintHost разместите `deploy/sprinthost/arcade-mail.php` в `public_html/`. Создайте `arcade-mail.local.php` из `deploy/sprinthost/config.example.php` на уровень выше `public_html/` и задайте отправителя и общий ключ. Render обращается к обработчику по HTTPS.
