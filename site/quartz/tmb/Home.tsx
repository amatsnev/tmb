import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { pathToRoot, resolveRelative } from "../util/path"
import style from "./home.scss"
import script from "./home.inline"

// Главная страница («index»): обложка со старым снимком, цифры, плитки
// разделов, лента «Старый Тамбов», столбики по десятилетиям и анонс карты.
// Всё считается на сборке из frontmatter карточек (`allFiles`), руками
// ничего не вписываем: новые карточки и снимки сами меняют цифры.
// Текст под компонентом — по-прежнему `данные/index.md`.

type Fm = Record<string, unknown>

// Папки классов из tools/tmb_store.py (CLASSES): карточка — файл в одной из
// них, кроме `index.md` (страница раздела). Служебное/ и прочее не считаем.
const CARD_FOLDERS = new Set([
  "персоны",
  "здания",
  "сооружения",
  "храмы",
  "учреждения",
  "предприятия",
  "улицы",
  "территории",
  "природа",
  "события",
  "некрополи",
  "карты",
  "фотографии",
  "источники",
  "термины",
  "символика",
  "маршруты",
  "списки",
])

// Классы объектов, которые попадают на «Карту Тамбова» (tmb_buildings.py).
const MAP_TYPES = new Set(["здание", "храм", "сооружение", "учреждение", "предприятие"])
const LOSSY = new Set(["утрачено", "руинировано", "аварийное", "пострадало"])

type Row = { slug?: string; filePath?: string; relativePath?: string; frontmatter?: Fm }

// Путь карточки от корня `данные/` («фотографии/Площадь Ленина (1955).md»).
// `filePath` у Quartz абсолютный (`/opt/tmb/данные/…`), поэтому берём
// `relativePath`, а `filePath` — только как запасной вариант.
function relPath(row: Row): string {
  return str(row.relativePath) || str(row.filePath)
}

function str(v: unknown): string {
  return v === undefined || v === null ? "" : String(v).trim()
}

function hasCoords(fm: Fm): boolean {
  const c = fm["координаты"]
  return Array.isArray(c) && c.length === 2
}

function isCard(row: Row): boolean {
  const seg = relPath(row).split("/")
  return seg.length > 1 && CARD_FOLDERS.has(seg[0]) && seg[seg.length - 1] !== "index.md"
}

function yearOf(v: unknown): number | null {
  const m = str(v).match(/(\d{4})/)
  return m ? Number(m[1]) : null
}

// «472 объекта», «45 снимков»: русское склонение после числительного.
function plural(n: number, one: string, few: string, many: string): string {
  const m10 = n % 10
  const m100 = n % 100
  if (m10 === 1 && m100 !== 11) return one
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few
  return many
}

// «1910-1918» → «1910–1918»: в подписи к снимку — типографское тире.
function dashify(date: string): string {
  return date.replace(/(\d)\s*-\s*(?=\d)/g, "$1–")
}

// «Спасо-Преображенский кафедральный собор (1904)» → без года в скобках:
// год в ленте стоит отдельной строкой.
function photoTitle(title: string): string {
  return title.replace(/\s*\(\s*~?\d{4}[^)]*\)\s*$/, "").trim()
}

type Photo = {
  slug: string
  title: string
  year: number
  date: string
  src: string
}

type Decade = { decade: number; count: number }

const Home: QuartzComponent = ({ fileData, allFiles, cfg }: QuartzComponentProps) => {
  if (fileData.slug !== "index") return null
  const slug = fileData.slug!
  const root = pathToRoot(slug)
  const rows = (allFiles ?? []) as Row[]
  const fm = (fileData.frontmatter ?? {}) as Fm

  const link = (target: string) => resolveRelative(slug, target as any)
  const cards = rows.filter(isCard)

  const byType = new Map<string, number>()
  for (const card of cards) {
    const t = str((card.frontmatter ?? {})["type"])
    byType.set(t, (byType.get(t) ?? 0) + 1)
  }
  const countOf = (t: string) => byType.get(t) ?? 0

  // --- фотографии: с файлом и датой — для обложки и ленты «Старый Тамбов»
  const photos: Photo[] = []
  for (const row of rows) {
    if (str(row.frontmatter?.type) !== "фотография") continue
    const f = row.frontmatter ?? {}
    const file = str(f["файл"])
    const date = str(f["дата"])
    const year = yearOf(date)
    if (!file || year === null || !row.slug) continue
    const dir = relPath(row).split("/")[0]
    photos.push({
      slug: row.slug,
      title: str(f["title"]) || row.slug,
      year,
      date,
      src: `${root}/${dir}/${file}`,
    })
  }
  photos.sort((a, b) => a.year - b.year || a.title.localeCompare(b.title, "ru"))

  // Обложка — открытка «Гимназическая улица» (F-0027, 1600×1042); если её
  // в данных нет — просто первый снимок с датой.
  const hero =
    photos.find((p) => str((rows.find((r) => r.slug === p.slug)?.frontmatter ?? {})["id"]) === "F-0027") ??
    photos[photos.length - 1]

  const strip: Photo[] = []
  if (photos.length > 0) {
    const want = 5
    for (let i = 0; i < Math.min(want, photos.length); i++) {
      const idx = Math.floor((i * photos.length) / Math.min(want, photos.length))
      const p = photos[Math.min(idx, photos.length - 1)]
      if (p && !strip.includes(p)) strip.push(p)
    }
  }

  // --- десятилетия постройки: поле `год` у зданий («1866-1886», «1901», «~1900»)
  const decadesCount = new Map<number, number>()
  let buildingsWithYear = 0
  for (const card of cards) {
    const f = card.frontmatter ?? {}
    if (str(f["type"]) !== "здание") continue
    const y = yearOf(f["год"])
    if (y === null) continue
    buildingsWithYear++
    const d = Math.floor(y / 10) * 10
    decadesCount.set(d, (decadesCount.get(d) ?? 0) + 1)
  }
  const decades: Decade[] = []
  if (decadesCount.size > 0) {
    const list = [...decadesCount.keys()]
    const lo = Math.min(...list)
    const hi = Math.max(...list)
    for (let d = lo; d <= hi; d += 10) decades.push({ decade: d, count: decadesCount.get(d) ?? 0 })
  }
  const peakCount = Math.max(1, ...decades.map((d) => d.count))
  const top = [...decades].sort((a, b) => b.count - a.count).slice(0, 2)
  const withBars = decades.filter((d) => d.count > 0).length > 0

  // --- «Карта Тамбова»: объекты и снимки с координатами, утраты
  let mapObjects = 0
  let mapPhotos = 0
  let mapLost = 0
  for (const card of cards) {
    const f = card.frontmatter ?? {}
    if (!hasCoords(f)) continue
    const t = str(f["type"])
    if (MAP_TYPES.has(t)) mapObjects++
    if (t === "фотография") mapPhotos++
    if (LOSSY.has(str(f["статус"]))) mapLost++
  }

  // --- аудиогиды: карточки с полем `аудиогид` (ссылки на «Мобильный гид»
  // и «Артефакт»); сводная таблица — список `списки/Аудиогиды`
  let audioCards = 0
  for (const card of cards) {
    const v = card.frontmatter?.["аудиогид"]
    const items = Array.isArray(v) ? v : [v]
    if (items.some((u) => /^https?:\/\//.test(str(u)))) audioCards++
  }

  const title = cfg?.pageTitle ?? "Вики по истории Тамбова"
  const lead =
    str(fm["description"]) ||
    "Персоны, здания, храмы, улицы, учреждения, события, источники. Каждый факт — со ссылкой на источник, каждое упоминание — ссылка на карточку."

  const stats = [
    { value: cards.length, label: "карточек" },
    { value: countOf("здание"), label: "зданий" },
    { value: countOf("персона"), label: "персон" },
    { value: countOf("фотография"), label: "фотографий" },
    { value: countOf("улица"), label: "улиц" },
    { value: countOf("храм"), label: "храмов" },
  ]

  const tiles = [
    { ic: "🏛️", name: "Здания", desc: "ОКН Тамбова и не только", n: countOf("здание"), href: link("служебное/Каталог") + "#здание" },
    { ic: "👤", name: "Персоны", desc: "века, сферы, должности", n: countOf("персона"), href: link("персоны/index") },
    { ic: "📷", name: "Фотографии", desc: "старые снимки и открытки", n: countOf("фотография"), href: link("служебное/Фотографии-по-годам") },
    { ic: "🛣️", name: "Улицы", desc: "история застройки", n: countOf("улица"), href: link("служебное/Каталог") + "#улица" },
    { ic: "⛪", name: "Храмы", desc: "храмы и монастыри", n: countOf("храм"), href: link("служебное/Каталог") + "#храм" },
    { ic: "🌉", name: "Сооружения", desc: "мосты, памятники, ворота", n: countOf("сооружение"), href: link("служебное/Каталог") + "#сооружение" },
    { ic: "🏢", name: "Учреждения", desc: "гимназии, банки, конторы", n: countOf("учреждение"), href: link("служебное/Каталог") + "#учреждение" },
    { ic: "📜", name: "Источники", desc: "реестр, по которым собрано", n: countOf("источник"), href: link("служебное/Каталог") + "#источник" },
    // Список аудиогидов — сводная таблица по полю `аудиогид` (`tmb audioguides`).
    ...(audioCards > 0
      ? [
          {
            ic: "🎧",
            name: "Аудиогиды",
            desc: "звуковые экскурсии по объектам",
            n: audioCards,
            href: link("списки/Аудиогиды"),
          },
        ]
      : []),
  ]

  const mapHref = link("служебное/Карта-Тамбова")
  const photoListHref = link("служебное/Фотографии-по-годам")

  return (
    <div class="tmb-home">
      <div class="tmb-home-hero">
        {hero && <img class="tmb-home-hero-bg" src={hero.src} alt={hero.title} />}
        <div class="tmb-home-hero-veil" />
        {hero && (
          <div class="tmb-home-hero-credit">
            {photoTitle(hero.title)} · {dashify(hero.date)}
          </div>
        )}
        <div class="tmb-home-hero-inner">
          <span class="tmb-home-kicker">База знаний о городе</span>
          <h1 class="tmb-home-title">{title}</h1>
          <p class="tmb-home-lead">{lead}</p>
          {hero && (
            <div class="tmb-home-hero-credit-inline">
              {photoTitle(hero.title)} · {dashify(hero.date)}
            </div>
          )}
          <div class="tmb-home-cta">
            <a class="primary" href={mapHref}>
              Карта Тамбова
            </a>
            <a href={link("служебное/Каталог")}>Каталог</a>
            <a href={photoListHref}>Фотографии по годам</a>
            <button type="button" class="tmb-home-search">
              Поиск
            </button>
          </div>
        </div>
      </div>

      {/* Строка-манифест под обложкой: цель сайта и ссылка на страницу «О проекте»
          (данные/О проекте.md; слаг Quartz — с дефисом вместо пробела). */}
      <div class="tmb-home-manifest">
        <span>Краеведческие знания о Тамбове — в одном месте и со ссылками</span>
        <a href={link("О-проекте")}>О проекте →</a>
      </div>

      <div class="tmb-home-stats">
        {stats.map((s) => (
          <div class="tmb-home-stat">
            <b>{s.value}</b>
            <span>{s.label}</span>
          </div>
        ))}
      </div>

      <section class="tmb-home-sec">
        <div class="tmb-home-sec-head">
          <h2>Разделы</h2>
          <a class="tmb-home-more" href={link("служебное/Каталог")}>
            Каталог →
          </a>
        </div>
        <div class="tmb-home-tiles">
          {tiles.map((t) => (
            <a class="tmb-home-tile" href={t.href}>
              <div class="tmb-home-tile-ic">{t.ic}</div>
              <div class="tmb-home-tile-name">{t.name}</div>
              <div class="tmb-home-tile-cnt">{t.n}</div>
              <div class="tmb-home-tile-desc">{t.desc}</div>
            </a>
          ))}
        </div>
      </section>

      {strip.length > 0 && (
        <section class="tmb-home-sec">
          <div class="tmb-home-sec-head">
            <h2>Старый Тамбов</h2>
            <a class="tmb-home-more" href={photoListHref}>
              Все фотографии →
            </a>
          </div>
          <div class="tmb-home-shots">
            {strip.map((p) => (
              <a class="tmb-home-shot" href={resolveRelative(slug, p.slug as any)}>
                <div class="tmb-home-shot-ph">
                  <img src={p.src} alt={p.title} loading="lazy" />
                </div>
                <div class="tmb-home-shot-cap">
                  <span class="tmb-home-shot-yr">{p.year}</span>
                  <br />
                  {photoTitle(p.title)}
                </div>
              </a>
            ))}
          </div>
        </section>
      )}

      {withBars && (
        <section class="tmb-home-sec">
          <div class="tmb-home-sec-head">
            <h2>Что и когда построено</h2>
            <a class="tmb-home-more" href={link("списки/Хронология-по-годам")}>
              Хронология по годам →
            </a>
          </div>
          <div class="tmb-home-bars">
            <div class="tmb-home-plot">
              {decades.map((d) => (
                <div
                  class={d.count === peakCount ? "tmb-home-bar big" : "tmb-home-bar"}
                  style={{ height: `${Math.max(2, Math.round((d.count / peakCount) * 100))}%` }}
                  title={`${d.decade}-е — ${d.count}`}
                />
              ))}
            </div>
            <div class="tmb-home-axis">
              {decades.map((d) => (
                <span>{d.decade}</span>
              ))}
            </div>
            <div class="tmb-home-note">
              Зданий с указанным годом: {buildingsWithYear} из {countOf("здание")}.
              {top.length > 0 && (
                <>
                  {" "}
                  Пик — {top.map((d) => `${d.decade}-е (${d.count})`).join(" и ")}.
                </>
              )}
            </div>
          </div>
        </section>
      )}

      {mapObjects > 0 && (
        <section class="tmb-home-sec">
          <div class="tmb-home-sec-head">
            <h2>Карта Тамбова</h2>
            <a class="tmb-home-more" href={mapHref}>
              Открыть карту →
            </a>
          </div>
          <div class="tmb-home-mapcard">
            <div class="tmb-home-maptext">
              {mapObjects} {plural(mapObjects, "объект", "объекта", "объектов")} на карте,{" "}
              {mapPhotos} {plural(mapPhotos, "наш", "наших", "наших")} снимков с точкой съёмки,{" "}
              {mapLost} {plural(mapLost, "утраченное и повреждённое здание", "утраченных и повреждённых зданий", "утраченных и повреждённых зданий")},
              плюс слой старых снимков PastVu. Слои и фильтры по годам — на странице карты.
            </div>
            <a class="tmb-home-btn" href={mapHref}>
              Открыть карту
            </a>
          </div>
        </section>
      )}
    </div>
  )
}

Home.css = style
Home.afterDOMLoaded = script

export default (() => Home) satisfies QuartzComponentConstructor
