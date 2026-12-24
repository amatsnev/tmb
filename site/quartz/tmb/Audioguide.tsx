import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import style from "./audioguide.scss"

// Значок аудиогида — плашкой под заголовком карточки, до текста: поле `аудиогид`
// (ссылки на экспонаты «Артефакта» — их ставит `tmb artefact` — и на файлы .WAV
// «Мобильного гида» администрации города — `tmb mobgid`). Источник виден по домену:
// у «Артефакта» подпись «Аудиогид», у «Мобильного гида» — «Мобильный гид» и код
// объекта с таблички; слаг экспоната добавляется, только когда ссылок несколько
// (у улицы их две, по сторонам), чтобы плашки различались. Нет поля — компонента нет.
const HEADPHONES = (
  <svg
    class="tmb-audioguide-icon"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="2"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path d="M4 15v-3a8 8 0 0 1 16 0v3" />
    <rect x="2" y="14" width="4" height="7" rx="1.5" />
    <rect x="18" y="14" width="4" height="7" rx="1.5" />
  </svg>
)

type Source = "artefact" | "mobgid" | "other"

const LABELS: Record<Source, string> = {
  artefact: "Аудиогид",
  mobgid: "Мобильный гид",
  other: "Аудиогид",
}

const TITLES: Record<Source, string> = {
  artefact: "Аудиогид на портале «Артефакт»",
  mobgid: "Звуковая экскурсия «Мобильного гида» администрации города Тамбова",
  other: "Аудиогид",
}

function audioguideUrls(fm: Record<string, unknown>): string[] {
  const raw = fm["аудиогид"]
  const items = Array.isArray(raw) ? raw : [raw]
  return items
    .map((v) => String(v ?? "").trim())
    .filter((u) => /^https?:\/\//.test(u))
}

function sourceOf(url: string): Source {
  let host = ""
  try {
    host = new URL(url).hostname.toLowerCase()
  } catch {
    return "other"
  }
  if (host === "ar.culture.ru" || host.endsWith(".ar.culture.ru")) return "artefact"
  if (host === "city.tambov.gov.ru" || host.endsWith(".city.tambov.gov.ru")) return "mobgid"
  return "other"
}

function slugOf(url: string): string {
  const tail = url.replace(/[?#].*$/, "").replace(/\/+$/, "").split("/").pop() ?? ""
  return tail.replace(/-/g, " ")
}

function codeOf(url: string): string {
  const m = /GID_(\d+)/i.exec(url)
  return m ? `код ${m[1]}` : ""
}

const Audioguide: QuartzComponent = ({ fileData, displayClass }: QuartzComponentProps) => {
  const fm = (fileData?.frontmatter ?? {}) as Record<string, unknown>
  const urls = audioguideUrls(fm)
  if (urls.length === 0) return null
  return (
    <div class={displayClass ? `${displayClass} tmb-audioguide` : "tmb-audioguide"}>
      {urls.map((url) => {
        const source = sourceOf(url)
        const note = source === "mobgid" ? codeOf(url) : urls.length > 1 ? slugOf(url) : ""
        return (
          <a
            class="tmb-audioguide-link"
            href={url}
            target="_blank"
            rel="noopener"
            title={TITLES[source]}
          >
            {HEADPHONES}
            <span class="tmb-audioguide-label">{LABELS[source]}</span>
            {note ? <span class="tmb-audioguide-note">{note}</span> : null}
          </a>
        )
      })}
    </div>
  )
}

Audioguide.css = style

export default (() => Audioguide) satisfies QuartzComponentConstructor
