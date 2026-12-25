# Vinted Monitor

Следит за новыми объявлениями на Vinted и присылает готовые карточки
на английском в Telegram — в отдельную тему на каждый бренд.

## Установка

1. Скачайте **VintedMonitor.exe**:
   https://github.com/valentynatrukhanva-design/vinted-monitor-releases/releases/latest/download/VintedMonitor.exe
2. Запустите. Если Windows пишет «Неизвестный издатель» —
   **Подробнее → Выполнить в любом случае**.
3. Пройдите 5 шагов мастера настройки.

## Что внутри

- Только объявления не старше 48 часов, без повторов.
- Карточка: заголовок и описание без бренда, состояние, цена `€ × 1.35 × 0.67`.
- Все фото отдельными JPEG: альбомом в Telegram и в папке `Документы\Vinted Monitor`.
- Предупреждения — в теме «⚙️ System».
- Закрытие окна сворачивает программу к часам; «Выход» — в меню значка.

## Две группы: «Прогревы» и «Основы»

- **Прогревы** — первая группа (мастер настройки). Карточка без бренда, цена по формуле.
- **Основы** — вторая группа: ⚙ Настройки → «Основы» → включить, «Найти группу», свои бренды,
  категории, цена, сайты и **период поиска** (часы или дни). Карточка по своему промту
  (`prompt_osnovy.txt`): бренд и модель в тайтле, состояние X/10, замеры в дюймах, **без цены**.
- У каждой группы своя защита от дублей и свои темы по брендам; детские вещи исключены в обеих.
- Вещь, подходящая обеим группам, — два запроса к Gemini.

Настройки и журнал: `%APPDATA%\VintedMonitor\`.

## Для разработчика

Python 3.12.

```bash
python -m pip install -e ".[dev,gui]"
python -m pytest
python VintedMonitor.pyw        # окно
python -m vinted_monitor        # консольная версия (config.yaml + .env)
```

Код приложения — `vinted_monitor/`, тесты — `tests/`.

Сборка `.exe` (на Windows):

```bash
python -m pip install -e ".[dev,gui]" pyinstaller
pyinstaller --noconfirm --onefile --windowed --name VintedMonitor --collect-all customtkinter --hidden-import pystray._win32 VintedMonitor.pyw
```

Готовый файл появится в `dist/`. Такая сборка сама не обновляется: номер версии (`vinted_monitor/_version.py`)
в ней 0. Ключи и токены в репозиторий не добавлять: программа хранит их в `%APPDATA%\VintedMonitor\`.
