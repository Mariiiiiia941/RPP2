# Модель состояний «Запись на приём»

## Состояния

| Код | Название | Описание | Вид |
|---|---|---|---|
| `new` | Новая | Заявка создана и ещё не взята в работу регистратурой. | начальное |
| `on_review` | На проверке | Регистратура проверяет данные заявки и возможность приёма. | промежуточное |
| `needs_info` | Требуется уточнение | Заявка возвращена пациенту на доработку, ожидается ответ. | промежуточное |
| `scheduled` | Время назначено | Назначены врач и время, готовятся медкарта и подтверждение пациента. | промежуточное |
| `ready` | Готова к приёму | Медкарта подготовлена и пациент подтвердил визит. | промежуточное |
| `completed` | Приём состоялся | Приём проведён, врач записал заключение. | конечное |
| `rejected` | Отказано | Регистратура отказала в записи. | конечное |
| `cancelled` | Отменена | Запись отменена пациентом или регистратурой. | конечное |
| `expired` | Закрыта по сроку | Пациент не ответил на запрос уточнения в срок 3 дня. | конечное |
| `no_show` | Неявка | Пациент не явился на приём. | конечное |

## Таблица переходов

| № | Текущее состояние | Действие | Роль | Условие перехода | Новое состояние |
|---|---|---|---|---|---|
| 1 | `new` | `start_review` | registry | — | `on_review` |
| 2 | `on_review` | `request_info` | registry | указан комментарий | `needs_info` |
| 3 | `needs_info` | `resubmit` | patient | изменено хотя бы одно поле заявки | `on_review` |
| 4 | `on_review` | `reject` | registry | указан комментарий с причиной | `rejected` |
| 5 | `on_review` | `schedule` | registry | заданы doctor_name и scheduled_at, scheduled_at позже текущего момента | `scheduled` |
| 6 | `scheduled` | `prepare_card` | registry | patient_confirmed = false | `scheduled` |
| 7 | `scheduled` | `prepare_card` | registry | patient_confirmed = true | `ready` |
| 8 | `scheduled` | `confirm_visit` | patient | card_ready = false | `scheduled` |
| 9 | `scheduled` | `confirm_visit` | patient | card_ready = true | `ready` |
| 10 | `ready` | `complete_visit` | doctor | задано заключение conclusion | `completed` |
| 11 | `ready` | `mark_no_show` | doctor | — | `no_show` |
| 12 | `needs_info` | `expire` | system | истёк срок ответа пациента (3 дня) | `expired` |
| 13 | `new` | `cancel` | patient, registry | — | `cancelled` |
| 14 | `on_review` | `cancel` | patient, registry | — | `cancelled` |
| 15 | `needs_info` | `cancel` | patient, registry | — | `cancelled` |
| 16 | `scheduled` | `cancel` | patient, registry | — | `cancelled` |
| 17 | `ready` | `cancel` | patient, registry | — | `cancelled` |

## Параллельные ветви

После `schedule` выполняются две независимые ветви: `prepare_card` (регистратура, поле `card_ready`) и `confirm_visit` (пациент, поле `patient_confirmed`). Статус меняется на `ready`, когда оба поля равны `true`.