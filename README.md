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
```

Команды доступны и без пути: `ln -s /opt/tmb/tools/tmb.py /usr/local/bin/tmb`.

## Засев из открытых баз

```bash
python3 tools/tmb.py import wikivoyage   # ОКН Тамбова из Викигида (≈513 карточек)
python3 tools/tmb.py import wikidata     # персоны и объекты из Викиданных
python3 tools/tmb.py import commons      # фото и лицензии из Wikimedia Commons
python3 tools/tmb.py import wikipedia    # обзорные статьи и внешние ключи
```

Импорт идемпотентен: существующие карточки не перезаписываются, дописываются только
пустые поля. Скачанное кэшируется в `raw/импорт/` (в git не попадает), поэтому
повторный запуск работает без сети.

## Наполнение из книг

```bash
python3 tools/tmb.py src list                             # реестр источников
python3 tools/tmb.py src add "Тамбовская энциклопедия" --автор "…" --год 2004 --файл raw/tambov-enc/…
python3 tools/tmb.py ocr tambovskaya-entsiklopediya       # PDF → текст по страницам raw/<слаг>/text/
python3 tools/tmb.py chunks tambovskaya-entsiklopediya --pages 40-80
python3 tools/tmb.py claim add --файл извлечения/…jsonl   # принять кандидатов в реестр
python3 tools/tmb.py claim conflicts                      # спорные места
```

Кандидат-утверждение (строка JSONL в `извлечения/<слаг>.jsonl`):

```json
{"subject": "Никольская церковь (Тамбов)", "predicate": "архитектор", "value": "…",
 "год": 1892, "стр": 142, "цитата": "дословно из книги", "статус": "кандидат"}
```

## Сайт

```bash
python3 tools/tmb.py gen && cd site && npx quartz build
```

Готовая статика — `site/public/`. Раздача — nginx (см. `site/README.md`).

## Правила для редактора (человека и LLM)

1. Прочитайте `SCHEMA.md`, прежде чем создавать карточку.
2. Один факт — одно место; везде остальное — `[[ссылка]]`.
3. Факт без источника и страницы — не факт, а черновик: помечайте `(?)`.
4. Ссылки на несуществующие карточки не удаляйте — это очередь на написание.
5. Перед коммитом: `tools/tmb.py validate && tools/tmb.py links && tools/tmb.py dups`
   (то же в `.git/hooks/pre-commit`).
6. Не правьте файлы с шапкой `<!-- tmb:auto … -->` — их пересобирает `tmb gen`.
