# Сайт вики (Quartz 4)

Статика собирается из дерева `данные/` генератором [Quartz](https://quartz.jzhao.xyz/).
Сам Quartz живёт отдельно — в `/opt/quartz` (чтобы его `node_modules` не тащить в репозиторий),
в этом каталоге лежит только результат сборки.

## Команды

```bash
tmb site init     # скачать Quartz (если нет) + npm install + sync
tmb site sync     # разложить наш слой site/quartz/ в /opt/quartz
tmb site build    # tmb gen + quartz build → site/public/
tmb site deploy   # скопировать site/public/ в /var/www/tmb и перечитать nginx
```

## Свой слой: `site/quartz/` (плагины и компоненты)

Quartz — плагинная система, но его исходники лежат вне репозитория (`/opt/quartz`,
скачанный архив). Поэтому наши правки в Quartz **не патчатся регулярками** — они
живут в репозитории и раскладываются `tmb site sync`:

```
site/quartz/
  quartz.config.ts      наш конфиг целиком (название, локаль, baseUrl, состав плагинов)
  quartz.layout.ts      наш layout: какие компоненты и где (у Infobox — место в beforeBody)
  tmb/                  наш пакет: компоненты и (позже) плагины
    Infobox.tsx         инфобокс карточки из frontmatter (первый компонент)
    infobox.scss
    Map.tsx             мини-карта в правой колонке (Leaflet/Яндекс)
    PhotoMap.tsx        «Фотокарта»: карта снимков с фильтром по годам (beforeBody)
    map-loader.ts       загрузчики Яндекс JS API 2.1 и Leaflet, общие для обеих карт
    map-config.ts       провайдер подложки и ключ Яндекс Карт
    plugins/
      references.ts     сноски-источники: клик ведёт на карточку источника (TmbReferences)
      relativeAssets.ts картинки карточек по пути от папки карточки (TmbRelativeAssets)
```

`tmb site sync` копирует `quartz.config.ts` и `quartz.layout.ts` в `/opt/quartz/`
и целиком перекладывает `tmb/` в `/opt/quartz/quartz/tmb/` (манифест —
`/opt/quartz/.tmb-sync.json`). Обновление Quartz = скачать заново → `tmb site sync`.

### Картинки карточек (TmbRelativeAssets)

По контракту `SCHEMA.md` ссылка на снимок в карточке — путь от её папки
(`![…](файлы/F-0001.jpg)`, `файл: файлы/F-0001.jpg`), как в Obsidian. Но Quartz
считает любую относительную ссылку путём от корня хранилища: `CrawlLinks`
переписывает её в `../файлы/F-0001.jpg`, а со страницы `/фотографии/<имя>` это
`/файлы/F-0001.jpg` → 404, тогда как `Assets` кладёт файл в
`/фотографии/файлы/F-0001.jpg`. Трансформер `TmbRelativeAssets` (после
`CrawlLinks`) смотрит, есть ли такой файл в `allSlugs` рядом с карточкой
(папка карточки + относительный путь), и пересчитывает `src` на
`путь_до_корня + папка_карточки/файл`. Если рядом файла нет — `src` не трогается.

### Правая колонка

Порядок в `quartz.layout.ts` → `right`:

1. `Infobox()` — инфобокс из frontmatter (только у карточек наших классов);
2. `Map()` — миникарта для страниц с полем `координаты` (файлы Leaflet
   вендорены в `site/static/tmb/leaflet/`, `tmb site sync` кладёт их в
   `/opt/quartz/quartz/static/`, оттуда — в `/static/tmb/leaflet/` сайта);
3. оглавление, обратные ссылки;
4. `Graph()` — граф связей в самом низу колонки.

### Узкие экраны (телефон и планшет)

Ниже 1200 px правая колонка Quartz уезжает под статью и становится flex-строкой
(`& > * { flex: 1 }`): инфобокс с колонкой подписей 6.2rem и карта в такой ряд не
влезали и распирали сетку до 600+ px при экране 390 px (страницу резало по ширине).
Поэтому `Infobox()` и `Map()` в `quartz.layout.ts` стоят дважды:

- `MobileOnly(Infobox())`, `MobileOnly(Map())` в `beforeBody` — под заголовком карточки;
- `DesktopOnly(Infobox())`, `DesktopOnly(Map())` в `right` — как раньше на десктопе.

`custom.scss` переключает эти копии по брейкпоинту `$desktop` (и заодно
возвращает им `display: block`, потому что `.mobile-only`/`.desktop-only` ставят
`display: initial`, а это для `<aside>`/`<div>` — `inline`), а на ≤800 px делает
остаток правой колонки (обратные ссылки, граф) столбцом во всю ширину и уменьшает
заголовок сайта в шапке. Скрытую копию карты `map.inline.ts` не инициализирует
(у контейнера `display: none` нулевой размер) и переинициализирует карты при смене
раскладки (`matchMedia`). Панель фильтров «Фотокарты» на ≤800 px — в `photomap.scss`.

### «Фотокарта» (beforeBody)

`PhotoMap()` рендерится только на страницах с `фотокарта: true` во frontmatter
(такая страница — `данные/служебное/Фотокарта.md`, её пишет `tmb gen`). Данные —
`/static/tmb/photo-map.json` (`tmb photo map`, зовётся из `tmb gen`), ссылки на карточки
клиент ищет в `/static/contentIndex.json` по заголовку — логику `slugify` Quartz в Python
не повторяем. Слои: «наши фото» (карточки класса `фотография`, точки + попапы с миниатюрой)
и «слой PastVu» (только ссылки на pastvu.com, включается чекбоксом). Фильтр — два ползунка
годов; кластеризация — `ymaps.Clusterer`, у Leaflet её нет (лимит не нужен: точек немного).

`tmb site build` теперь сам зовёт `tmb site sync` после `tmb gen`: генерируемая статика
(`site/static/tmb/photo-map.json`) иначе не попадала бы в `/opt/quartz` и в сборку.
`photo-map.json` в `.gitignore` — он собирается заново.

### Как добавить фичу

1. **Данные** (таймлайн, срезы, GeoJSON, справочные страницы) — в `tools/tmb.py gen`,
   Python-ом; Quartz трогать не нужно вообще.
2. **Компонент** — файл `site/quartz/tmb/Имя.tsx` по образцу `Infobox.tsx`:
   `const X: QuartzComponent = (props) => …` (props: `fileData`, `allFiles`, `cfg`,
   `children`), `X.css = style` из соседнего `.scss`, `export default (() => X) satisfies
   QuartzComponentConstructor`. Подключается в `quartz.layout.ts`:
   `import X from "./quartz/tmb/X"` и `X()` в нужный список (`beforeBody`, `left`, `right`,
   `afterBody`, `head`). Важно: в layout вызывается **конструктор** (`X()`), а не сам
   компонент — иначе он получит пустые props и упадёт на сборке.
3. **Плагин** (новый артефакт/трансформер) — `site/quartz/tmb/plugins/*.ts` с типами
   `QuartzTransformerPlugin` / `QuartzEmitterPlugin` / `QuartzFilterPlugin` из
   `../plugins/types`; подключается импортом в `quartz.config.ts`
   (`import { … } from "./quartz/tmb/plugins/…"`) в `transformers`/`emitters`/`filters`.

Доступные CSS-переменные темы: `--light`, `--lightgray`, `--gray`, `--darkgray`,
`--dark`, `--secondary`, `--tertiary`, `--highlight`.

## Что даёт Quartz «из коробки»

- викиссылки `[[…]]` и алиасы (`aliases` во frontmatter → страницы-редиректы);
- обратные ссылки («упоминается в») — по ним видно, какие здания стоят на улице;
- граф связей, полнотекстовый поиск, поповер-подсказки, оглавление;
- сноски `[^1]` с переходами к карточкам источников;
- таблицы, Mermaid, LaTeX.

## Раздача

`tmb site deploy` кладёт конфиг в `/etc/nginx/conf.d/tmb.conf` и делает `nginx -s reload`.
Сервер слушает `80` (обычный адрес без порта) и `8090` (как раньше) на всех интерфейсах:

```
http://192.168.155.31/         # LAN, проводной интерфейс (enp1s0)
http://192.168.155.21/         # LAN, Wi-Fi (wlp2s0)
http://192.168.155.31:8090/    # тот же сайт с явным портом
```

`baseUrl` — в `site/quartz/quartz.config.ts` (`192.168.155.31`). Quartz подставляет схему `https://` в `sitemap.xml` и `og:url`
жёстко, поэтому эти ссылки не совпадают с фактическим http-адресом — для локальной
раздачи это не мешает, а при выходе наружу (frpc + настоящий домен с TLS) станет верно.

Проверка:

```bash
curl -sI http://192.168.155.31/ | head -1
curl -s  http://192.168.155.31/ | grep -o '<title>[^<]*</title>' | head -1
```

Наружу сайт выводится тем же способом, что и остальные сервисы на хосте (`frpc`), —
это отдельное решение, по умолчанию сайт доступен только в локальной сети.
