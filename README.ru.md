# Uptime Monitor

[English](README.md) | **Русский** | [Deutsch](README.de.md)

> Английская версия ([README.md](README.md)) — основная. Русская может немного отставать.

Асинхронный сервис мониторинга доступности веб-сайтов на **FastAPI** и **asyncio**.

Ты регистрируешь сайты через REST API. Фоновый планировщик затем конкурентно
опрашивает их все с фиксированным интервалом (через `httpx`) и сохраняет историю
каждой проверки — код ответа, время отклика и был ли сайт доступен.

> MVP, построенный вокруг настоящего асинхронного ввода-вывода: конкурентные сетевые
> проверки с ограничением параллелизма, фоновая задача внутри жизненного цикла
> приложения, слоистая архитектура и внедрение зависимостей.

---

## Стек

| Область | Выбор |
| --- | --- |
| Язык | Python 3.14 |
| Веб-фреймворк | FastAPI + Uvicorn (ASGI) |
| Документация API | Swagger UI / OpenAPI (генерируется автоматически) |
| HTTP-клиент | httpx (async) |
| База данных | SQLite через SQLAlchemy 2.0 (async) + aiosqlite |
| Валидация / настройки | Pydantic v2, pydantic-settings |
| Тесты | pytest, pytest-asyncio |
| Пакеты | uv |
| Контейнеризация | Docker |

---

## Структура проекта

```
app/
  main.py            # Приложение FastAPI + lifespan (запускает фоновый планировщик)
  config.py          # Настройки (переопределяются переменными окружения)
  database.py        # Async-движок, фабрика сессий, fail-fast проверка базы
  models.py          # Модели SQLAlchemy: Site, CheckResult
  schemas.py         # Pydantic-схемы (вход/выход API)
  crud.py            # Операции с базой (не знает про HTTP)
  installation.py    # Разовая настройка базы (создание таблиц)
  routers/
    sites.py         # Эндпоинты /sites
  monitor/
    checker.py       # check_site(): проверка ОДНОГО сайта (чистая сеть, без базы)
    scheduler.py     # run_monitor(): фоновый цикл, конкурентные проверки
tests/
  test_database.py   # тесты fail-fast проверки базы
```

Слои разделены: `checker` знает про сеть, но не про базу; `crud` знает про базу,
но не про HTTP; `scheduler` — единственное место, где они встречаются.

---

## Установка

Требуется [uv](https://docs.astral.sh/uv/). Установка зависимостей:

```bash
uv sync
```

Команда создаёт локальное виртуальное окружение (`.venv`) и ставит всё из `uv.lock`.

> **Запускай все команды из корня проекта.** Путь к базе относительный, поэтому запуск
> из другой папки заставит приложение искать базу не там — и оно откажется стартовать,
> а не создаст пустую.

---

## База данных

Приложение никогда не создаёт базу само (fail-fast: если базы нет, оно отказывается
запускаться, а не создаёт молча пустую). Создай её один раз командой установки:

```bash
uv run python -m app.installation
```

Удалить и пересоздать все таблицы (**стирает все данные**):

```bash
uv run python -m app.installation --force
```

---

## Запуск сервера

```bash
uv run uvicorn app.main:app --reload
```

Затем открой интерактивную документацию API (Swagger UI):

```
http://127.0.0.1:8000/docs
```

При старте фоновый планировщик начинает опрашивать активные сайты. Сводка по каждому
раунду пишется в консоль, например:

```
Round done: 6 checked, 4 down, took 5.02s
```

---

## Запуск в Docker

Собрать образ:

```bash
docker build -t uptime-monitor .
```

Один раз создать базу — в смонтированном томе, чтобы она переживала перезапуски:

```bash
docker run --rm -v ./data:/app/data uptime-monitor python -m app.installation
```

Запустить сервис (пробрасываем порт 8000 и том `./data`):

```bash
docker run -d -p 8000:8000 -v ./data:/app/data --restart unless-stopped --name uptime uptime-monitor
```

Открой http://127.0.0.1:8000/docs. Логи - `docker logs -f uptime`, остановка -
`docker stop uptime`. База лежит в томе `./data` (через `DATABASE_URL`), поэтому
переживает перезапуск и удаление контейнера. Named volume
(`-v uptime-db:/app/data`) работает так же; bind mount выбран, чтобы файл базы
оставался виден с хоста.

### На Windows через WSL2

Проверено на Docker Engine, установленном внутри дистрибутива WSL2, без Docker
Desktop: сборка, сервис и запись планировщика в SQLite через bind mount работают,
проброшенный порт доступен из Windows по адресу `127.0.0.1:8000`.

Одна особенность: WSL2 выключает свою виртуальную машину, когда её никто не
использует, и контейнер останавливается вместе с ней. `--restart unless-stopped`
поднимает контейнер сразу, как только снова запускаются дистрибутив и
`docker.service`, поэтому данные не теряются. Для непрерывной работы держи
открытой сессию WSL.

---

## Настройки

У всех настроек есть значения по умолчанию, их можно переопределить переменными
окружения:

| Переменная | По умолчанию | Смысл |
| --- | --- | --- |
| `CHECK_INTERVAL_SECONDS` | `30` | Пауза между раундами проверок |
| `REQUEST_TIMEOUT_SECONDS` | `5` | Таймаут httpx на один запрос (применяется по фазам) |
| `MAX_CONCURRENT_CHECKS` | `20` | Максимум одновременных проверок |
| `CHECK_DEADLINE_SECONDS` | `15` | Жёсткий дедлайн одной проверки — страховка поверх таймаута httpx |
| `ROUND_TIMEOUT_SECONDS` | `120` | Жёсткий дедлайн всего раунда; при превышении раунд прерывается, планировщик продолжает работу |
| `DATABASE_URL` | `sqlite+aiosqlite:///./monitor.db` | Строка подключения к базе |

Пример (Windows PowerShell):

```powershell
$env:CHECK_INTERVAL_SECONDS = 10
uv run uvicorn app.main:app
```

---

## API

| Метод | Путь | Описание |
| --- | --- | --- |
| `POST` | `/sites` | Добавить сайт: `{ "url": "...", "name": "..." }` |
| `GET` | `/sites` | Список всех сайтов |
| `GET` | `/sites/{id}` | Получить один сайт |
| `DELETE` | `/sites/{id}` | Удалить сайт и его историю |
| `GET` | `/sites/{id}/checks?limit=50` | История проверок, новые первыми (`limit` 1-500) |
| `GET` | `/sites/{id}/stats?hours=24` | Uptime и среднее время ответа за окно (`hours` 1-720) |

Сайт считается **доступным (up)**, если он ответил и код ответа меньше 500. Код
`4xx` тоже считается up (сервер здоров, проблема в запросе); только таймауты,
ошибки соединения и `5xx` считаются down.

`/stats` возвращает `uptime_percent`, `avg_response_time_ms`, `checks_total`,
`checks_failed` и `period_hours`. Если в окне нет ни одной проверки, оба средних
приходят как `null`, а не `0`: сайт, который ещё никто не проверял, и сайт,
который всё окно лежал, - это разные ответы.

---

## Как попробовать одну проверку

`checker.py` — это модуль-библиотека (без точки входа из командной строки). Чтобы
попробовать одну проверку интерактивно, используй Python REPL:

```bash
uv run python
```

```python
import asyncio, httpx
from app.monitor.checker import check_site

async def try_url(url):
    async with httpx.AsyncClient(timeout=5, follow_redirects=True) as client:
        return await check_site(client, url)

asyncio.run(try_url("https://example.com"))
# CheckOutcome(is_up=True, status_code=200, response_time_ms=120.4, error=None)

asyncio.run(try_url("https://httpbin.org/status/500"))
# CheckOutcome(is_up=False, status_code=500, response_time_ms=310.0, error='http_500')
```

---

## Тесты

```bash
uv run pytest
```

---

## Планы (Roadmap)

- Модульные тесты для `check_site` через `httpx.MockTransport`
- Последний известный статус каждого сайта в ответе `GET /sites`
