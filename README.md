# Вики по истории Тамбова

Открытая база знаний о городе Тамбове: персоны, здания, храмы, улицы, учреждения,
события, источники. Формат — markdown + YAML frontmatter в git, совместимо с Obsidian
и со сборкой сайта.

Контракт (онтология, правила, шаблоны) — [`SCHEMA.md`](SCHEMA.md).

## Быстрый старт

```bash
python3 tools/tmb.py stats          # что уже есть
python3 tools/tmb.py validate       # проверить frontmatter и имена
python3 tools/tmb.py links          # битые ссылки (код 1, если есть)
python3 tools/tmb.py gen            # пересобрать данные/служебное/*
python3 tools/tmb.py wanted         # очередь «красных» карточек
python3 tools/tmb.py mentions       # где упоминания не стали ссылками
```

Команды доступны и без пути: `ln -s /opt/tmb/tools/tmb.py /usr/local/bin/tmb`.

## Засев из открытых баз

```bash
tmb import wikivoyage      # ОКН Тамбова из Викигида (≈506 карточек)
tmb import wikidata        # персоны и объекты из Викиданных
tmb import commons         # фото и лицензии из Wikimedia Commons
tmb import wikipedia       # обзорные статьи и внешние ключи
tmb streets                # карточки улиц из адресов + ссылки в тексте
tmb rulers                 # правители губернии и епископы из статей Википедии
tmb import wikipedia-lead  # лиды статей Википедии в карточки с полем `wikipedia`
tmb import wikidata-facts  # расширенные факты Викиданных (должности, награды, стиль…)
tmb import sobory          # описания храмов с sobory.ru (по полю sobory из Викигида)
tmb fill                   # шаблонный лид из frontmatter там, где нет лида из Википедии
tmb collect                # сводные таблицы: правители, епископы, хронология
tmb related                # секция «## Связанное» из frontmatter
```

`tmb gen` пересобирает служебное и заодно зовёт `collect` и `related`.

Импорт идемпотентен: существующие карточки не перезаписываются, дописываются только
пустые поля. Скачанное кэшируется в `raw/импорт/` (в git не попадает), поэтому
повторный запуск работает без сети. Викиданные отдают 429 (лимит «1 запрос в минуту» —
`fetch_json` это переживает, но первый прогон идёт несколько минут).

## Наполнение из книг

```bash
python3 tools/tmb.py src list                             # реестр источников
python3 tools/tmb.py src add "Тамбовская энциклопедия" --автор "…" --год 2004 --файл raw/tambov-enc/…
python3 tools/tmb.py ocr tambovskaya-entsiklopediya       # PDF (или TXT из archive.org) → raw/<слаг>/text/
python3 tools/tmb.py chunks tambovskaya-entsiklopediya --pages 40-80
python3 tools/tmb.py claim add --файл извлечения/…jsonl   # принять кандидатов в реестр
python3 tools/tmb.py claim conflicts                      # спорные места
```

Готовый текст берём и с archive.org: `advancedsearch.php?q=title:(Тамбов*)` → файл
`<id>_djvu.txt` (OCR) → `raw/<слаг>/source.txt` → `tmb ocr <слаг>` нарежет его на условные
страницы (`pages.json`: `пагинация: по объёму`, номеров страниц в djvu.txt нет).
Первый так обработанный источник — «Историко-статистическое описание Тамбовского
Вознесенского женского монастыря» (1883): 55 условных страниц, 192 692 знака, 7 утверждений.

Кандидат-утверждение (строка JSONL в `извлечения/<слаг>.jsonl`):

```json
{"subject": "Никольская церковь (Тамбов)", "predicate": "архитектор", "value": "…",
 "год": 1892, "стр": 142, "цитата": "дословно из книги", "статус": "кандидат"}
```

## Сайт

```bash
tmb site init     # скачать Quartz в /opt/quartz, поставить зависимости, sync
tmb site sync     # разложить наш слой site/quartz/ (конфиг, layout, компоненты tmb/) в /opt/quartz
tmb site build    # tmb gen + quartz build → site/public/ (≈1500 HTML-страниц)
tmb site deploy   # в /var/www/tmb + конфиг /etc/nginx/conf.d/tmb.conf (порты 80 и 8090)
```

После выкладки сайт доступен по локалке: `http://192.168.155.31/` (и `.21` — Wi-Fi),
плюс с явным портом `:8090`. Проверка:

```bash
curl -sI http://192.168.155.31/ | head -1
```

Подробности — `site/README.md`.

## Правила для редактора (человека и LLM)

1. Прочитайте `SCHEMA.md`, прежде чем создавать карточку.
2. Один факт — одно место; везде остальное — `[[ссылка]]`.
3. Факт без источника и страницы — не факт, а черновик: помечайте `(?)`.
4. Ссылки на несуществующие карточки не удаляйте — это очередь на написание.
5. Перед коммитом: `tools/tmb.py validate && tools/tmb.py links && tools/tmb.py dups`
   (то же в `.git/hooks/pre-commit`).
6. Не правьте файлы с шапкой `<!-- tmb:auto … -->` — их пересобирает `tmb gen`.
