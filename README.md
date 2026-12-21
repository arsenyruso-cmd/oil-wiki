# Oil Wiki — Локальное зеркало первоисточников по моторным и трансмиссионным маслам

Локальный Markdown-репозиторий, автоматически собранный **напрямую из реальных отраслевых первоисточников** (без пересказов «из памяти» модели) для подключения в контекст AI-агентов, RAG и проверки технических фактов при создании карточек масел.

## Источники данных (83 документа)

1. **`official/` (1 документ)** — официальная таблица категорий с [api.org](https://www.api.org/products-and-services/engine-oil/eolcs-categories-and-classifications/oil-categories) (`ILSAC`, `API S*`, `API C*`, `API FA-4`).
2. **`specifications/` (17 документов)** — полный справочник спецификаций с [oilspecifications.org/specifications](https://oilspecifications.org/specifications):
   - `ACEA` (2023 Light-Duty, 2024 Rev 1 Heavy-Duty, `A/B`, `C2–C7`, `E/F`)
   - `API` (Engine Oil, Gear Oil `GL-4/GL-5/MT-1`, Two-Cycle)
   - `ILSAC`, `JASO`, `ISO Two-Cycle`
   - OEM: `BMW`, `Fiat`, `Ford`, `General Motors`, `Mercedes-Benz`, `PSA Peugeot Citroën`, `Renault`, `Volkswagen`, `Volvo`
3. **`articles/` (65 документов)** — подробные технические разборы с [oilspecifications.org/articles](https://oilspecifications.org/articles):
   - Новые стандарты (`API SQ & ILSAC GF-7`, `ACEA C7`, `ACEA F01`, `ACEA A7/B7 & C6`, `ACEA E8/E11`, `SAE 8/12/16`, `SAE J2360`)
   - Трансмиссии (`API GL-4 vs GL-5`, `Dexron VI/HP/ULV`, `Mercon LV/ULV`, `Toyota ATF WS & CVT FE`, `Honda ATF DW-1 & HCF-2`, `Hyundai/Kia SP-III/IV/SP4-M`, `Nissan Matic S & NS-2/NS-3`, `Subaru CVTF`, `ZF LifeguardFluid 8/9`, `MB 236.14/15/17 & 235.x`, `Mopar ATF+4/CVTF+4`, `Allison TES`)
   - Мото / 2T / лодочные (`JASO MA/MA2/MB`, `JASO FB/FC/FD`, `ISO EGB/EGC/EGD`, `NMMA TC-W3 / FC-W`)
   - Глоссарий, вязкость, `LSPI`, различие шкал `SAE` для моторных и трансмиссионных масел, антифризы (`ASTM D3306 / D4985 / D6210`), тормозные жидкости (`DOT 3/4/5/5.1`).

Полный список всех 83 файлов со ссылками на оригиналы см. в [`INDEX.md`](./INDEX.md) и [`manifest.json`](./manifest.json).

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

## Обновление базы

Каждый документ содержит YAML frontmatter с точным `source_url` и датой выгрузки `fetched_at`. Чтобы обновить зеркало из интернета:

```powershell
python scripts/sync_oil_wiki.py
```
