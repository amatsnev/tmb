import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { pathToRoot } from "../util/path"
import style from "./audioguide.scss"
import script from "./audioguide.inline"

// Значок аудиогида — плашкой под заголовком карточки, до текста: поле `аудиогид`
// (ссылки на экспонаты «Артефакта» — их ставит `tmb artefact` — и на файлы .WAV
// «Мобильного гида» администрации города — `tmb mobgid`). Источник виден по домену:
// у «Артефакта» подпись «Аудиогид», у «Мобильного гида» — «Мобильный гид» и код
// объекта с таблички; слаг экспоната добавляется, только когда ссылок несколько
// (у улицы их две, по сторонам), чтобы плашки различались. Нет поля — компонента нет.
//
// «Мобильный гид» слушается прямо на сайте: WAV администрации (12–36 МБ) пережат
// в m4a 32 кбит/с (`tmb mobgid --audio`) и лежит у нас — /static/tmb/audio/gid-<код>.m4a.
// Кнопка ▶ в плашке играет его тут же; ссылка на исходный WAV остаётся (источник
// и запасной путь, если звук не открылся).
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

const PLAY_ICON = (
  <svg class="tmb-audio-play-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M8 5.5v13l11-6.5z" />
  </svg>
)

const PAUSE_ICON = (
  <svg class="tmb-audio-pause-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <rect x="7" y="5" width="3.6" height="14" rx="1.2" />
    <rect x="13.4" y="5" width="3.6" height="14" rx="1.2" />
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

// Код объекта с таблички «Мобильного гида» (GID_46_Kommunalnaja_13.WAV → 46):
// он же имя нашего файла звука.
function codeOf(url: string): string {
  const m = /GID_(\d+)/i.exec(url)
  return m ? m[1] : ""
}

// Плеер «Мобильного гида»: кнопка, подпись-ссылка на первоисточник, время,
// полоса позиции. Файл не грузится до нажатия (`preload="none"`).
function Player({ url, code, root }: { url: string; code: string; root: string }) {
  return (
    <div class="tmb-audio" data-code={code}>
      <button
        class="tmb-audio-btn"
        type="button"
        aria-label={`Слушать: Мобильный гид, код ${code}`}
      >
        {PLAY_ICON}
        {PAUSE_ICON}
      </button>
      <a
        class="tmb-audioguide-link"
        href={url}
        target="_blank"
        rel="noopener"
        title={TITLES.mobgid + " (исходный WAV на сайте администрации)"}
      >
        {HEADPHONES}
        <span class="tmb-audioguide-label">{LABELS.mobgid}</span>
        <span class="tmb-audioguide-note">код {code}</span>
      </a>
      <span class="tmb-audio-time">0:00</span>
      <input
        class="tmb-audio-seek"
        type="range"
        min="0"
        max="1000"
        step="1"
        value="0"
        aria-label="Позиция звука"
      />
      <audio class="tmb-audio-el" preload="none" src={`${root}/static/tmb/audio/gid-${code}.m4a`} />
      <a class="tmb-audio-fallback" href={url} target="_blank" rel="noopener">
        звук не открылся — послушать на сайте администрации
      </a>
    </div>
  )
}

const Audioguide: QuartzComponent = ({ fileData, displayClass }: QuartzComponentProps) => {
  const fm = (fileData?.frontmatter ?? {}) as Record<string, unknown>
  const urls = audioguideUrls(fm)
  if (urls.length === 0) return null
  const root = pathToRoot(fileData.slug!)
  return (
    <div class={displayClass ? `${displayClass} tmb-audioguide` : "tmb-audioguide"}>
      {urls.map((url) => {
        const source = sourceOf(url)
        const code = codeOf(url)
        if (source === "mobgid" && code) {
          return <Player url={url} code={code} root={root} />
        }
        const note = urls.length > 1 ? slugOf(url) : ""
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
Audioguide.afterDOMLoaded = script

export default (() => Audioguide) satisfies QuartzComponentConstructor
