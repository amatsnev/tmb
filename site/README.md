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
    PageTitle.tsx       шапка сайта: штатный PageTitle + иконка слева от названия
    HomeLogo.tsx        крупная иконка на главной (beforeBody, только slug index)
    logo.scss           стили обеих иконок
    CityMap.tsx         «Карта Тамбова»: объекты, наши фото, PastVu, утраченные (beforeBody)
    map-loader.ts       загрузчики Яндекс JS API 2.1 и Leaflet, общие для всех карт
    map-links.ts        ссылки на карточки по contentIndex.json и экранирование —
                        общие для карт
    build-guard.ts      перезагрузка устаревшей вкладки SPA по `<meta name="tmb-build">`
    map-config.ts       провайдер подложки и ключ Яндекс Карт
    plugins/
      references.ts     сноски-источники: клик ведёт на карточку источника (TmbReferences)
      relativeAssets.ts картинки карточек по пути от папки карточки (TmbRelativeAssets)
```

`tmb site sync` копирует `quartz.config.ts` и `quartz.layout.ts` в `/opt/quartz/`
и целиком перекладывает `tmb/` в `/opt/quartz/quartz/tmb/` (манифест —
`/opt/quartz/.tmb-sync.json`). Обновление Quartz = скачать заново → `tmb site sync`.

### Иконка сайта (favicon)

`site/static/icon.png` — 512×512 PNG с большой белой «Т» на синем `#284b63`
(`secondary` из `quartz.config.ts`). `tmb site sync` кладёт её в
`/opt/quartz/quartz/static/icon.png` (перекрывая дефолтный логотип Quartz).
Дальше всё само: `Head.tsx` подключает `static/icon.png` как `<link rel="icon">`,
а эмиттер `Favicon` ресайзит её в `favicon.ico` 48×48.

Та же картинка видна и на самих страницах — двумя компонентами из `tmb/`:

- `PageTitle.tsx` заменяет в `quartz.layout.ts` штатный `Component.PageTitle()`:
  в левой колонке слева от названия сайта стоит иконка в `1em` (на телефоне
  `.page-title` мельче, иконка сжимается вместе с ним). Правила штатного
  `.page-title` перенесены в `logo.scss` — его CSS приходит вместе с компонентом,
  а мы этот компонент заменили;
- `HomeLogo.tsx` — крупная иконка над заголовком главной: 112×112, на узком
  экране 80×80. Компонент стоит первым в `beforeBody` и рисуется только при
  `slug === "index"`.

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
   под картой — «На карте города» (страница «Карта Тамбова» с
   `?lat=..&lon=..&z=17`: карта открывается на этом объекте с зумом квартала,
   оттуда кликами по соседним домам можно идти по улице), «Открыть в Яндекс
   Картах» (внешняя ссылка) и «Панорама рядом»;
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
раскладки (`matchMedia`). Панель фильтров «Карты Тамбова» на ≤800 px — в `citymap.scss`.

### «Карта Тамбова» (beforeBody)

`CityMap()` рендерится только на страницах с `карта: true` во frontmatter
(страница — `данные/служебное/Карта Тамбова.md`, её пишет `tmb gen`). Данные — два файла:
`/static/tmb/building-map.json` (`tmb_buildings.build_map`, зовётся из `tmb gen`) —
объекты классов `здание`, `храм`, `сооружение`, `учреждение`, `предприятие` с полем
`координаты`, признак `photo` (та же логика «есть фото», что в «Здания — статистике»:
фотокарточка с файлом, поле `фото`, ссылки PastVu, картинка в теле), `thumb` (файл своей
фотокарточки, иначе поле `фото` с Викисклада), `addr`, `date`, `status`, `shots`;
и `/static/tmb/photo-map.json` (`tmb photo map`) — `photos` (наши снимки: карточки класса
`фотография` с точкой съёмки), `pastvu` (ссылки на pastvu.com), `lost` (утраченные и
повреждённые: причина и год). Ссылки на карточки клиент ищет в `/static/contentIndex.json`
по заголовку — логику `slugify` Quartz в Python не повторяем.

Панель: слои-чекбоксы «объекты», «наши фото», «PastVu», «утраченные здания»; фильтр
«Объекты» — радиокнопки «все / с фото / без фото» (маркеры по классу, утраченные и
повреждённые — серым); годы — два ползунка, действуют на снимки, PastVu и утраченные
(у объектов числового года нет); «Подложка» — радиокнопки «Яндекс» / «OSM без магазинов».
У Яндекса POI (магазины, кафе) — часть базового слоя схемы, штатной опции их скрыть в
API 2.1 нет (только `yandexMapDisablePoiInteractivity` — без кликов по POI). На OSM
(Leaflet) тайлы — Carto Positron (`basemaps.cartocdn.com/light_all`), без POI вовсе.
Переключение подложки — `buildMap()` в `citymap.inline.ts`: старую карту уничтожаем,
контейнер заменяем свежим `<div>` (Яндекс и Leaflet оставляют на нём свои классы и DOM)
и строим новую с текущим центром и зумом (`view()`), затем заново раскладываем слои.
Счётчики — `.tmb-cm-count`. Кластеризация —
`ymaps.Clusterer` с `maxZoom: 19` (на большом зуме кластеры расходятся на метки), клик по
кружку с числом приближает карту (`hasBalloon: false` — без общего балуна). Точки с
одинаковыми координатами (несколько фото одного вида, два корпуса по адресу) рисуются
одной меткой, в попапе — список всех (`.tmb-cm-popup-group`, прокрутка). Leaflet —
запасной провайдер (кружки вместо пинов, кластеризации нет, группировка по точке общая).

Вид карты — в адресе страницы: `?lat=..&lon=..&z=..` (`viewFromAddress()`). Ссылка «На
карте города» на мини-карте карточки ведёт сюда с координатами объекта и `z=17`, поэтому
карта открывается на нём, а не на всём городе, с зумом квартала — соседние дома видны
отдельными метками и по ним можно кликать, переходя по улице. Обратно вид пишется в адрес
при перетаскивании и зуме (`watchView()`, `replaceState` с задержкой 400 мс, без записи в
историю): вернувшись на карту с карточки или кнопкой «назад», застаёшь её там же, где
оставил. Адрес для записи сверяется с текущим путём — отложенный таймер не тронет уже
открытую другую страницу после SPA-перехода.

`tmb site build` теперь сам зовёт `tmb site sync` после `tmb gen`: генерируемая статика
(`site/static/tmb/photo-map.json`, `building-map.json`) иначе не попадала бы в
`/opt/quartz` и в сборку. Оба файла в `.gitignore` — они собираются заново.

### Версия ассетов и устаревшая вкладка

`tmb site deploy` (`_version_assets`) дописывает `?v=<хеш сборки>` к `index.css`,
`prescript.js`, `postscript.js` во всех HTML и кладёт в `<head>`
`<meta name="tmb-build" content="<хеш>">` (сами файлы в `site/public/` не меняются —
мета появляется только в `/var/www/tmb`). Quartz-SPA не перезагружает `postscript.js`
при переходах: в давно открытой вкладке после деплоя новая разметка страницы приходит
из свежего HTML, а в памяти остаётся прежний JS — новые чекбоксы/фильтры на вид есть,
но не работают. `build-guard.ts` (импортируется из `citymap.inline.ts`, то есть
попадает в общий `postscript.js`) запоминает хеш при
загрузке и на `nav` сверяет его с мета текущей страницы: не совпал — `location.reload()`,
вкладка сама подтягивает свежий бандл.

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

`baseUrl` — в `site/quartz/quartz.config.ts` (`192.168.155.31`); для внешнего адреса
его перекрывает переменная `TMB_BASE_URL` (см. «Публикация на GitHub Pages»). Quartz подставляет схему `https://` в `sitemap.xml` и `og:url`
жёстко, поэтому эти ссылки не совпадают с фактическим http-адресом — для локальной
раздачи это не мешает, а при выходе наружу (frpc + настоящий домен с TLS) станет верно.

Проверка:

```bash
curl -sI http://192.168.155.31/ | head -1
curl -s  http://192.168.155.31/ | grep -o '<title>[^<]*</title>' | head -1
```

Наружу сайт выводится тем же способом, что и остальные сервисы на хосте (`frpc`), —
это отдельное решение, по умолчанию сайт доступен только в локальной сети.

## Публикация на GitHub Pages

Сайт публикуется workflow `.github/workflows/pages.yml`: на каждый push в `master`
(и по кнопке `workflow_dispatch`) GitHub Actions проверяет вики, собирает сайт и
выкладывает `site/public/` на Pages.

Адрес — `https://<владелец>.github.io/<репозиторий>/` (сейчас
`https://amatsnev.github.io/tmb/`). Namespace-сайта у Pages нет: `tmb` — project site,
поэтому всё лежит под префиксом `/tmb/`. Наши ссылки на ассеты и страницы относительные
(`pathToRoot` + `document.baseURI`), так что префикс их не ломает.

Порядок шагов на раннере:

1. `check` — `tmb validate`, `tmb links`, `tmb dups --cutoff 0.95` (то же, что
   `tools/pre-commit`) и `python3 -m unittest discover -s tests`;
2. `build` — `tmb site init` (скачать Quartz в `$TMB_QUARTZ_DIR`, `npm install`, sync)
   и `tmb site build --for-pages`;
3. `deploy` — `actions/deploy-pages` кладёт артефакт `site/public/`.

Переменные окружения, на которых это держится (в `tools/tmb_site.py`):

| Переменная | Зачем |
|---|---|
| `TMB_QUARTZ_DIR` | где лежит Quartz: локально `/opt/quartz`, на раннере `$RUNNER_TEMP/quartz` (`/opt` там недоступен на запись) |
| `TMB_QUARTZ_REF` | что скачивать при `tmb site init` — ref, тег или коммит; по умолчанию `refs/heads/v4` |
| `TMB_BASE_URL` | `baseUrl` для сборки: `amatsnev.github.io/tmb`; `tmb site sync` подменяет его в разложенном `quartz.config.ts`, сам файл в репозитории остаётся с локальным адресом |

Флаг `--for-pages` у `tmb site build`:

- пишет `site/public/.nojekyll` — без него Jekyll не отдаёт пути, начинающиеся с `_`;
- прогоняет `_version_assets(PUBLIC)`: `?v=<хеш>` у `index.css`/`prescript.js`/`postscript.js`
  и `<meta name="tmb-build">` в каждой странице, чтобы давно открытая вкладка
  подхватила новый бандл (то же, что делает `tmb site deploy` для nginx).

Проверка после деплоя:

```bash
curl -sI https://amatsnev.github.io/tmb/ | head -1
curl -s  https://amatsnev.github.io/tmb/ | grep -o '<title>[^<]*</title>' | head -1
```

Если апстрим Quartz в ветке `v4` что-то сломает в нашем слое (компоненты `tmb/`
собираются против его типов), закрепите в `env` workflow конкретный коммит:
`TMB_QUARTZ_REF: refs/tags/v4.x` или sha — и сборка перестанет зависеть от чужих правок.
