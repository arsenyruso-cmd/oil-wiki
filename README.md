# Oil Wiki — Локальное зеркало первоисточников по моторным и трансмиссионным маслам

Локальный Markdown-репозиторий, автоматически собранный **напрямую из реальных отраслевых первоисточников** (без пересказов «из памяти» модели) для подключения в контекст AI-агентов, RAG и проверки технических фактов при создании карточек масел.

## Источники данных (639 документов)

1. **`official/` (1 документ)** — официальная таблица категорий с [api.org](https://www.api.org/products-and-services/engine-oil/eolcs-categories-and-classifications/oil-categories).
2. **`specifications/` (17 документов)** и **`articles/` (65 документов)** — справочник стандартов и технических разборов с [oilspecifications.org](https://oilspecifications.org).
3. **`brands/mannol/` (146 документов)** — официальный каталог масел с [mannol.de/ru](https://www.mannol.de/ru/produkty) (артикулы, Specifications, Approval, Recommendation, описания, фасовки).
4. **`brands/zic/` (92 документа)** — официальный каталог с [zicoil.ru](https://zicoil.ru/products/) (преимущества, фасовки/артикулы, спецификации, таблицы ФХХ, ссылки на PDF TDS).
5. **`brands/ravenol/` (328 документов)** — официальный каталог с [ravenol.de](https://www.ravenol.de/en/products) (официальные Approvals, Recommendations, технологии и полные таблицы `Technical Product Data` с DIN/ASTM).

Полный список всех 639 файлов со ссылками на оригиналы см. в [`INDEX.md`](./INDEX.md) и [`manifest.json`](./manifest.json).

## Быстрый старт (HTML-дашборд)

Откройте [`index.html`](./index.html) двойным кликом в любом браузере (работает полностью офлайн без сервера):
- мгновенный полнотекстовый поиск по всем 83 документам (горячая клавиша `/`);
- фильтры по категориям и быстрые теги (`ACEA`, `API SP/SQ`, `GL-4/GL-5`, `ATF`, `CVT`, `JASO`, `VW`, `MB 229`, `BMW`, `HTHS`, `LSPI`);
- подсветка совпадений, авто-оглавление, тёмная/светлая тема, копирование Markdown и ссылка на оригинал.

## Структура репозитория

```text
oil-wiki/
├── index.html              # Офлайн HTML-дашборд с полнотекстовым поиском
├── data/
│   └── wiki_data.js        # Автогенерируемый бандл всех 83 документов для index.html
├── official/               # Официальные страницы стандартов (api.org)
├── specifications/         # 17 сводных справочников допусков (oilspecifications.org)
├── articles/               # 65 технических разборов (oilspecifications.org)
├── scripts/
│   └── sync_oil_wiki.py    # Воспроизводимый скрипт синхронизации (Python stdlib)
├── INDEX.md                # Автогенерируемый каталог всех документов со ссылками
├── manifest.json           # Машиночитаемый реестр (пути, URL, размеры, даты)
└── README.md
```

## CLI-поиск для AI-агентов

```powershell
python scripts/query.py --brand ZIC --q 0W-20 "API SP"
python scripts/query.py --brand MANNOL --q 5W-30 "504"
python scripts/query.py --show brands/zic/zic-top-es-0w-20.md
```

## Обновление базы

Каждый документ содержит YAML frontmatter с точным `source_url` и датой выгрузки `fetched_at`. Чтобы обновить зеркало из интернета:

```powershell
python scripts/sync_oil_wiki.py
python scripts/sync_brands.py
```

## Изменения рабочей ветки work-hub

Навык для агентской работы находится в .agents/skills/oil-wiki/SKILL.md.
Обычный CLI-поиск больше не использует опубликованный снимок остатков.
Для работы с конкретным магазином явно укажите проверенную свежую выгрузку:

    python scripts/import_ozon_inventory.py "<report.xlsx>" --output "<external-directory>/ozon_oils.json"
    python scripts/query.py --brand ZIC --sae 0W-20 --inventory "<external-directory>/ozon_oils.json" --in-stock --compare

Для импорта необходим openpyxl. Импорт в каталог репозитория отклоняется.
GitHub-репозиторий публичный: коммерческие выгрузки и данные магазинов
хранятся вне него. При доработке добавляйте на коммит только проверенные файлы,
публикуйте свои коммиты в work-hub, не в main.
