# Goofish parser

Парсер для `https://www.goofish.com/`: собирает структуру каталога, категории, доступные подкатегории/фильтры поиска и характеристики товаров.

## Установка

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
```

## Первый вход

Goofish часто не отдает поиск и детали товара без активной сессии. Один раз откройте браузер и войдите в аккаунт:

```powershell
python -m goofish_parser login
```

После входа нажмите `Enter` в терминале. Сессия сохранится в `.goofish-profile/`.

## Собрать структуру каталога

```powershell
python -m goofish_parser catalog --output output/catalog.json
```

Если нужно дополнительно открыть поиск по каждой верхней категории и попытаться вытащить подкатегории/фильтры:

```powershell
python -m goofish_parser catalog --probe-search --output output/catalog.json
```

## Собрать товары и характеристики

По конкретным категориям:

```powershell
python -m goofish_parser crawl --categories 手机 数码 电脑 --pages 1 --rows 20
```

По всем категориям с главной страницы:

```powershell
python -m goofish_parser crawl --all-home-categories --pages 1 --rows 10 --max-items 100
```

Результаты сохраняются в `output/`:

- `catalog.json` - структура верхнего каталога, тематические блоки, подкатегории/фильтры из поиска, если они доступны.
- `products.json` - товары с характеристиками.
- `products.csv` - плоская таблица для Excel.
- `raw_mtop_responses.json` - сырые ответы API, если запускать с `--save-raw`.

## Расширение

Проект разделен на модули:

- `goofish_parser/browser_client.py` - запуск Playwright, сохраненная сессия, перехват MTOP-ответов.
- `goofish_parser/extractors.py` - логика извлечения каталога, товаров и характеристик.
- `goofish_parser/exporters.py` - экспорт в JSON/CSV.
- `goofish_parser/cli.py` - команды запуска.

Дальше можно добавить Excel, базу данных, прокси, мониторинг новых товаров, расписание запусков или дополнительные поля из сырых `raw_detail`.

## Важно

Это неофициальный парсер. У Goofish нет публичного API для этих данных, а структура сайта и MTOP-ответов может меняться. Используйте скрипт аккуратно: не ставьте агрессивные задержки, не перегружайте сайт и соблюдайте правила площадки.
