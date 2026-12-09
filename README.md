# Погасший маяк

Одиночное текстовое приключение с ИИ-мастером для игрока, которому хочется пройти короткую партию в своём темпе. Ника Ветрова встречает на маяке шхуну, на которой возвращается её мать. Игрок может расспросить мастера о происходящем, добыть линзу или подать сигнал колоколом. Карточка перед броском показывает, как мастер понял действие.

[Одностраничное описание](docs/beacon.pdf) · [Контракт API](api/openapi.json) · [Авторский сценарий](game/beacon.v2.json)

## Запуск

Для Linux x86-64 с Docker Compose:

```bash
docker compose up --build -d
docker compose logs -f assets index
```

[Игровой стол](http://localhost:8080) и [Grafana](http://localhost:3000). При первом старте сервис assets скачивает обе части Qwen2.5-7B-Instruct Q4_K_M (4,68 ГБ), E5 в ONNX (470 МБ), токенизатор и сборку llama.cpp b13077. Файлы с проверенными SHA-256 остаются в models/. Дождитесь завершения assets и index. Зарегистрируйтесь, нажмите «Начать приключение» и попробуйте спросить «Как открыть калитку?». Затем выберите «Действие» и напишите «Вскрываю замок отмычкой».

Веса также можно скачать заранее из терминала. Нужен Python 3.11 или новее. После обрыва повторите ту же команду: скрипт продолжит каждый диапазон с последнего записанного байта и сверит SHA-256 перед запуском модели.

```bash
MODEL_DIR="$PWD/models" python3 -m tools.assets --weights-only
```

CPU используется по умолчанию. На машине с NVIDIA Container Toolkit профиль CUDA 12.8 запускается командой:

```bash
docker compose -f docker-compose.yml -f compose.cuda.yml up --build -d
```

Профиль рассчитан на полный GPU-офлоад. PostgreSQL хранит состояние в именованном томе. На существующей базе со старой схемой 001 один раз примените `docker compose exec -T db psql -v ON_ERROR_STOP=1 -U beacon -d beacon < storage/002_accounts.sql`. Новая база получает обе миграции автоматически.

## Как проходит ход

```mermaid
flowchart LR
    UI[Игровой стол] --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    DB -->|outbox| Relay
    Relay --> Kafka --> Worker
    Worker -->|пара действия и цели / ответ / рассказ| Qwen[llama.cpp · Qwen 7B]
    Worker -->|поиск доступных правил| E5[E5 · pgvector]
    Worker --> DB
    UI -->|статус и история| API
    API --> Observability[Grafana · Tempo · Loki · Prometheus]
    Worker --> Observability
```

Модель видит открытые сведения игрока. Для действия воркер строит JSON Schema из конкретных разрешённых пар. В башне без найденной линзы схема позволяет позвонить в колокол или уточнить намерение. После находки линзы появляется второй вариант. Вопрос «Что я могу сделать здесь?» читает тот же список из состояния партии. Игрок вводит действие своими словами. Сервер проверяет выбранную пару, сохраняет карточку и ждёт подтверждения. Подтверждение фиксирует бросок, новую версию мира и задачу на описание исхода одной транзакцией. Повторный клик возвращает записанный результат.

## Проверки и замеры

```bash
python3 -m pip install -r requirements-dev.txt
python3 tools/check.py
docker compose exec worker python -m unittest discover -s tests -v
python3 tools/check_auth.py
python3 tools/check_game.py
docker compose exec worker python -m tools.evaluate local --rag --history-test --output /tmp/eval
docker compose cp worker:/tmp/eval ./local-eval
```

В [корпусе](tests/cases.json) четырнадцать реплик о действиях и четыре вопроса. Проверяем точность выбора действия отдельно от валидности JSON. На одной последовательности реплик измеряем время до первого токена, полное время, обработанные и переиспользованные токены. Проверка RAG считает recall@3 и проверяет видимость скрытого факта. Путь от реплики до ответа виден в Grafana. В Explore запрос к Loki `{job="beacon"} | json | turn_id="<UUID>"` показывает события хода, поле trace_id ведёт к соответствующей трассе в Tempo.

[Результаты измерений](measurements/README.md)

## Блоки проекта

| Блок | Что внутри |
|---|---|
| [Игра](game/README.md) | Сцены, допустимые действия, проверка ловкости и финалы |
| [Контракты](contracts/README.md) | JSON Schema, примеры объектов и исхода |
| [HTTP](api/README.md) | Аккаунты, маршруты игры и идемпотентность |
| [Сайт](web/README.md) | Вопросы, действия, карточка и восстановление партии |
| [Хранение](storage/README.md) | SQL и границы транзакций |
| [Воркер](worker/README.md) | Kafka, outbox, повторы и статусы |
| [Инференс](inference/README.md) | Веса, схемы генерации и кеш |
| [Поиск](retrieval/README.md) | E5, pgvector и видимость правил |
| [Наблюдаемость](telemetry/README.md) | Метрики, логи и трассировка |
