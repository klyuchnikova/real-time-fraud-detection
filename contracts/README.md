# JSON-контракты

Приключение, ход и сообщение очереди описаны одной схемой. Имена типов лежат в `$defs`, на них ссылается и спецификация HTTP. Например, для проверки карточки нужен тип `#/$defs/Proposal`. [Схема](domain.json) · [OpenAPI](../api/openapi.json)

| Что передаём | Типы |
|---|---|
| Авторские данные | `Adventure`, `Scene`, `Action`, `Effect`, `Chunk` |
| Аккаунт и сохранение | `Credentials`, `Account`, `Run`, `State` |
| Реплика игрока и её обработка | `Input`, `Job`, `Intent`, `Proposal`, `Turn` |
| Ответ мастера и последствия | `Answer`, `Impression`, `Outcome`, `Narrative` |

На примере калитки удобно посмотреть границы ответственности. В HTTP приходит [текст игрока](examples/Input.json), через Kafka идут [ID и тип задания](examples/Job.json). Воркер сопоставляет фразу с [действием и целью](examples/Intent.json). Игроку показывают [карточку](examples/Turn.json), а после подтверждения в журнал попадает [бросок и описание новой сцены](examples/Outcome.json).
