import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import style from "./audioguide.scss"

// Значок аудиогида — плашкой под заголовком карточки, до текста: поле `аудиогид`
// (ссылки на экспонаты «Артефакта», их ставит `tmb artefact`). Ссылок может быть
// несколько — у улицы их две, по сторонам, — тогда вторая часть подписи — слаг
// экспоната, чтобы плашки различались. Нет поля — компонента нет.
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

function audioguideUrls(fm: Record<string, unknown>): string[] {
  const raw = fm["аудиогид"]
  const items = Array.isArray(raw) ? raw : [raw]
  return items
    .map((v) => String(v ?? "").trim())
    .filter((u) => /^https?:\/\//.test(u))
}

function slugOf(url: string): string {
  const tail = url.replace(/[?#].*$/, "").replace(/\/+$/, "").split("/").pop() ?? ""
  return tail.replace(/-/g, " ")
}

const Audioguide: QuartzComponent = ({ fileData, displayClass }: QuartzComponentProps) => {
  const fm = (fileData?.frontmatter ?? {}) as Record<string, unknown>
  const urls = audioguideUrls(fm)
  if (urls.length === 0) return null
  return (
    <div class={displayClass ? `${displayClass} tmb-audioguide` : "tmb-audioguide"}>
      {urls.map((url, i) => (
        <a
          class="tmb-audioguide-link"
          href={url}
          target="_blank"
          rel="noopener"
          title="Аудиогид на портале «Артефакт»"
        >
          {HEADPHONES}
          <span class="tmb-audioguide-label">Аудиогид</span>
          {urls.length > 1 ? <span class="tmb-audioguide-note">{slugOf(url)}</span> : null}
        </a>
      ))}
    </div>
  )
}

Audioguide.css = style

export default (() => Audioguide) satisfies QuartzComponentConstructor
