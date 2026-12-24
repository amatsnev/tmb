import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { resolveRelative } from "../util/path"
import { classNames } from "../util/lang"
import style from "./infobox.scss"
import script from "./infobox.inline"

type Fm = Record<string, unknown>

const TYPE_LABEL: Record<string, string> = {
  "здание": "Здание",
  "храм": "Храм",
  "сооружение": "Сооружение",
  "некрополь": "Некрополь",
  "персона": "Персона",
  "улица": "Улица",
  "территория": "Территория",
  "природа": "Объект природы",
  "учреждение": "Учреждение",
  "предприятие": "Предприятие",
  "событие": "Событие",
  "карта": "Карта",
  "фотография": "Фотография",
  "источник": "Источник",
  "термин": "Термин",
  "символика": "Символика",
  "маршрут": "Маршрут",
  "список": "Список",
}

const LABELS: Record<string, string> = {
  адрес: "Адрес",
  год: "Год",
  датировка_текстом: "Датировка",
  архитектор: "Архитектор",
  автор_проекта: "Автор проекта",
  автор_текстом: "Автор (по реестру)",
  автор: "Автор",
  стиль: "Стиль",
  статус: "Статус",
  окн: "№ ОКН",
  категория_охраны: "Категория охраны",
  координаты: "Координаты",
  wikidata: "Викиданные",
  wikipedia: "Википедия",
  commons: "Викисклад",
  аудиогид: "Аудиогид",
  даты_жизни: "Годы жизни",
  деятельность: "Деятельность",
  должность: "Должность",
  годы_в_должности: "Годы в должности",
  жил_в: "Жил в",
  похоронен_на: "Похоронен на",
  похороненные: "Похороненные",
  погребение_текстом: "Погребение",
  вид: "Вид",
  описание: "Описание (Викиданные)",
  улицы: "Улицы",
  лицензия: "Лицензия фото",
  автор_фото: "Автор фото",
  дата_съёмки: "Дата съёмки",
  основано: "Основано",
  закрыто: "Закрыто",
  место: "Место",
  дата: "Дата",
  библиография: "Библиография",
  ссылка: "Ссылка",
  правовой_статус: "Правовой статус",
  статус_обработки: "Статус обработки",
  обработано_страниц: "Обработано страниц",
  тема: "Тема",
  конфессия: "Конфессия",
  приделы: "Приделы",
  причт: "Причт",
  посвящён: "Посвящён",
  материал: "Материал",
  отрасль: "Отрасль",
  владельцы: "Владельцы",
  продукция: "Продукция",
  участники: "Участники",
  итоги: "Итоги",
  масштаб: "Масштаб",
  что_видно: "Что видно",
  изображает: "Изображает",
  определение: "Определение",
  дата_утверждения: "Дата утверждения",
  объекты: "Объекты",
  входила_в: "Входила в",
  сейчас: "Сейчас",
  где_находится: "Где находится",
  даты_существования: "Годы существования",
  прежние_названия: "Прежние названия",
  проходит_по: "Проходит по",
  располагалось_в: "Располагалось в",
  причина_утраты: "Причина утраты",
  утрачено_год: "Год утраты",
}

// Статусы сохранности: серый/красный значок вместо обычной строки.
const STATUS_CLASS: Record<string, string> = {
  "утрачено": "tmb-status tmb-status-gone",
  "руинировано": "tmb-status tmb-status-damaged",
  "аварийное": "tmb-status tmb-status-damaged",
  "пострадало": "tmb-status tmb-status-damaged",
  "перестроено": "tmb-status tmb-status-rebuilt",
}

// Служебное и то, что уже показано в теле карточки (фото, источник-карточка).
const HIDDEN = new Set([
  "type", "id", "aliases", "created", "updated", "tags", "title", "permalink", "draft",
  "publish", "date", "modified", "published", "description", "socialImage", "cssclasses",
  "lang", "enableToc", "фото", "фото_файл", "источник", "источник_фото", "документ",
  "слаг", "aliases", "фотокарта", "карта_зданий",
  // показаны одной строкой внутри «Статус»
  "причина_утраты", "утрачено_год",
])

// Служебные данные карточки: реестровый номер и категория охраны, ссылки на
// смежные базы и атрибуция снимка. На телефоне инфобокс стоит под заголовком
// во всю ширину, и эти строки занимают пол-экрана над текстом, поэтому в
// мобильной копии они сворачиваются под «Данные (N)» (см. infobox.inline.ts).
const MOBILE_FOLD = new Set([
  "окн",
  "категория_охраны",
  "охрана_текстом",
  "улицы",
  "координаты",
  "wikidata",
  "wikipedia",
  "commons",
  "аудиогид",
  "лицензия",
  "автор_фото",
  "дата_съёмки",
])

const ORDER: Record<string, string[]> = {
  "здание": ["адрес", "год", "датировка_текстом", "автор_проекта", "автор_текстом", "стиль", "статус", "окн", "категория_охраны", "улицы", "координаты", "wikidata", "wikipedia", "commons", "аудиогид", "лицензия", "автор_фото", "дата_съёмки"],
  "храм": ["адрес", "год", "датировка_текстом", "автор_проекта", "автор_текстом", "стиль", "конфессия", "статус", "окн", "категория_охраны", "улицы", "координаты", "wikidata", "wikipedia", "commons", "аудиогид", "лицензия", "автор_фото", "дата_съёмки"],
  "сооружение": ["вид", "адрес", "год", "датировка_текстом", "автор_проекта", "автор_текстом", "посвящён", "статус", "окн", "категория_охраны", "улицы", "координаты", "wikidata", "wikipedia", "commons", "лицензия", "автор_фото", "дата_съёмки"],
  "некрополь": ["вид", "адрес", "статус", "окн", "категория_охраны", "улицы", "координаты", "похороненные", "wikidata", "wikipedia", "commons"],
  "персона": ["даты_жизни", "деятельность", "должность", "годы_в_должности", "жил_в", "похоронен_на", "погребение_текстом", "wikidata", "wikipedia"],
  "улица": ["вид", "координаты", "wikidata", "wikipedia", "commons", "аудиогид", "лицензия", "автор_фото", "дата_съёмки"],
  "территория": ["вид", "даты_существования", "входила_в", "сейчас", "wikidata", "wikipedia"],
  "природа": ["вид", "где_находится", "координаты", "wikidata", "wikipedia"],
  "учреждение": ["вид", "основано", "адрес", "располагалось_в", "закрыто", "статус", "координаты", "wikidata", "wikipedia"],
  "предприятие": ["отрасль", "основано", "владельцы", "продукция", "статус", "координаты", "wikidata", "wikipedia"],
  "событие": ["дата", "место", "участники", "итоги", "wikidata", "wikipedia"],
  "карта": ["год", "масштаб", "автор", "что_видно"],
  "фотография": ["дата", "автор", "изображает", "лицензия", "файл"],
  "источник": ["вид", "автор", "год", "библиография", "ссылка", "правовой_статус", "статус_обработки", "обработано_страниц"],
  "термин": ["определение"],
  "символика": ["дата_утверждения"],
  "маршрут": ["объекты"],
  "список": ["тема", "wikipedia"],
}

const WIKILINK_SRC = "\\[\\[([^\\]|]+)(?:\\|([^\\]]+))?\\]\\]"

function hasValue(v: unknown): boolean {
  if (v === undefined || v === null) return false
  if (typeof v === "string") return v.trim() !== ""
  if (typeof v === "number" || typeof v === "boolean") return true
  if (Array.isArray(v)) return v.length > 0
  return true
}

// Подпись ссылки поля `аудиогид`: слаг экспоната «Артефакта» или код «Мобильного гида».
function audioguideLabel(url: string): string {
  let host = ""
  try {
    host = new URL(url).hostname.toLowerCase()
  } catch {
    return url.replace(/^https?:\/\//, "")
  }
  if (host === "ar.culture.ru" || host.endsWith(".ar.culture.ru")) {
    return url.replace(/^https?:\/\/(www\.)?ar\.culture\.ru\/ru\/subject\//, "")
  }
  if (host === "city.tambov.gov.ru" || host.endsWith(".city.tambov.gov.ru")) {
    const code = /GID_(\d+)/i.exec(url)
    return code ? `Мобильный гид, код ${code[1]}` : "Мобильный гид (.WAV)"
  }
  return url.replace(/^https?:\/\//, "")
}

function renderInline(text: string, slug: string, lookup: Map<string, string>): any[] {
  const out: any[] = []
  let last = 0
  const re = new RegExp(WIKILINK_SRC, "g")
  let m: RegExpExecArray | null
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const target = m[1].trim()
    const label = (m[2] ?? target).trim()
    const key = target.replace(/\s+/g, "-").toLowerCase()
    const targetSlug = lookup.get(key)
    if (targetSlug) {
      out.push(
        <a class="internal" href={resolveRelative(slug as any, targetSlug as any)}>
          {label}
        </a>,
      )
    } else {
      out.push(label)
    }
    last = m.index + m[0].length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

function renderField(
  key: string,
  value: unknown,
  slug: string,
  lookup: Map<string, string>,
  fm: Fm = {},
): any {
  if (key === "статус" && typeof value === "string") {
    // «утрачено (снос, 2020)» — одной строкой: причина и год утраты отдельными
    // полями в инфобокс не выводятся, они уже внутри этой строки.
    const extra: string[] = []
    if (typeof fm["причина_утраты"] === "string" && fm["причина_утраты"]) {
      extra.push(String(fm["причина_утраты"]))
    }
    if (hasValue(fm["утрачено_год"])) extra.push(String(fm["утрачено_год"]))
    const text = extra.length > 0 ? `${value} (${extra.join(", ")})` : value
    const cls = STATUS_CLASS[value]
    return cls ? <span class={cls}>{text}</span> : <span>{text}</span>
  }
  if (key === "координаты" && Array.isArray(value) && value.length === 2) {
    const lat = Number(value[0])
    const lon = Number(value[1])
    return (
      <span>
        {lat}, {lon} ·{" "}
        <a
          class="external"
          href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=18/${lat}/${lon}`}
          target="_blank"
          rel="noopener"
        >
          на карте
        </a>
      </span>
    )
  }
  if (key === "wikidata" && typeof value === "string") {
    return (
      <a class="external" href={`https://www.wikidata.org/wiki/${value}`} target="_blank" rel="noopener">
        {value}
      </a>
    )
  }
  if (key === "wikipedia" && typeof value === "string") {
    return (
      <a
        class="external"
        href={`https://ru.wikipedia.org/wiki/${encodeURIComponent(value.replace(/ /g, "_"))}`}
        target="_blank"
        rel="noopener"
      >
        {value}
      </a>
    )
  }
  if (key === "commons" && typeof value === "string") {
    return (
      <a
        class="external"
        href={`https://commons.wikimedia.org/wiki/Category:${encodeURIComponent(value.replace(/ /g, "_"))}`}
        target="_blank"
        rel="noopener"
      >
        {value}
      </a>
    )
  }
  if (key === "ссылка" && typeof value === "string" && /^https?:\/\//.test(value)) {
    return (
      <a class="external" href={value} target="_blank" rel="noopener">
        {value.replace(/^https?:\/\//, "").slice(0, 64)}
      </a>
    )
  }
  // `аудиогид` — ссылки на экспонаты «Артефакта» (подпись — слаг экспоната) и на
  // файлы .WAV «Мобильного гида» администрации города (подпись — «Мобильный гид,
  // код N», код — из имени файла и с таблички на здании).
  if (key === "аудиогид") {
    const urls = (Array.isArray(value) ? value : [value]).map(String).filter((u) => /^https?:\/\//.test(u))
    return (
      <span>
        {urls.map((u, i) => (
          <span key={i}>
            {i > 0 ? " · " : null}
            <a class="external" href={u} target="_blank" rel="noopener">
              {audioguideLabel(u)}
            </a>
          </span>
        ))}
      </span>
    )
  }
  const items = Array.isArray(value) ? value : [value]
  return (
    <span>
      {items.map((item, i) => (
        <span key={i}>
          {i > 0 ? ", " : null}
          {renderInline(String(item), slug, lookup)}
        </span>
      ))}
    </span>
  )
}

const Infobox: QuartzComponent = (props: QuartzComponentProps) => {
  if (!props) return null
  const { fileData, allFiles, displayClass } = props
  const fm = (fileData?.frontmatter ?? {}) as Fm
  const ctype = typeof fm.type === "string" ? (fm.type as string) : ""
  const order = ORDER[ctype]
  if (!order) return null

  const slug = String(fileData.slug ?? "")
  const lookup = new Map<string, string>()
  for (const f of allFiles) {
    const s = String(f.slug ?? "")
    const base = s.split("/").pop() ?? ""
    if (base) lookup.set(base.toLowerCase(), s)
    const t = (f.frontmatter as Fm | undefined)?.title
    if (typeof t === "string" && t) lookup.set(t.replace(/\s+/g, "-").toLowerCase(), s)
  }

  const keys: string[] = []
  for (const k of order) if (hasValue(fm[k])) keys.push(k)
  for (const k of Object.keys(fm)) {
    if (!HIDDEN.has(k) && !keys.includes(k) && hasValue(fm[k])) keys.push(k)
  }
  if (keys.length === 0) return null

  const row = (k: string) => (
    <div class="tmb-infobox-row" key={k}>
      <div class="tmb-infobox-label">{LABELS[k] ?? k.replace(/_/g, " ")}</div>
      <div class="tmb-infobox-value">{renderField(k, fm[k], slug, lookup, fm)}</div>
    </div>
  )

  // Мобильная копия (MobileOnly) сворачивает служебные строки; одна строка
  // отдельной кнопки не стоит — показываем её как обычно.
  const folded = displayClass === "mobile-only" ? keys.filter((k) => MOBILE_FOLD.has(k)) : []
  const fold = folded.length >= 2
  const shownKeys = fold ? keys.filter((k) => !MOBILE_FOLD.has(k)) : keys

  return (
    <aside class={classNames(displayClass, "tmb-infobox")} aria-label="Карточка">
      <div class="tmb-infobox-type">{TYPE_LABEL[ctype] ?? ctype}</div>
      {shownKeys.map((k) => row(k))}
      {fold && (
        <details class="tmb-infobox-data">
          <summary class="tmb-infobox-summary">
            Данные <span class="tmb-infobox-count">{folded.length}</span>
          </summary>
          {folded.map((k) => row(k))}
        </details>
      )}
    </aside>
  )
}

Infobox.css = style
Infobox.afterDOMLoaded = script

export { Infobox }
export default (() => Infobox) satisfies QuartzComponentConstructor
