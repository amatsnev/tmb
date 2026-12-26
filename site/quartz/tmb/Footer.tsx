import { QuartzComponent, QuartzComponentConstructor, QuartzComponentProps } from "../components/types"
import { resolveRelative } from "../util/path"
import { classNames } from "../util/lang"
import style from "./footer.scss"

// Подвал сайта вместо штатного `Component.Footer` (тот выводил «Quartz v…» и чужие
// ссылки — GitHub самого Quartz и его Discord). Здесь — «версия данных» (дата
// последнего обновления карточек, поле `updated`), их число и нужные ссылки.
// Всё считается на сборке из `allFiles`, руками дат и чисел не пишем.

type Fm = Record<string, unknown>

type Row = { relativePath?: string; filePath?: string; frontmatter?: Fm }

interface Options {
  // Ссылка на исходники вики (репозиторий с данными и сборщиком).
  repo?: string
}

function str(v: unknown): string {
  return v === undefined || v === null ? "" : String(v).trim()
}

// Путь от корня `данные/`: `relativePath`, а `filePath` — только запасной вариант.
function relPath(row: Row): string {
  return str(row.relativePath) || str(row.filePath)
}

// Карточка — файл в папке класса: не `служебное/` и не `index.md` (как в Home.tsx).
function isCard(row: Row): boolean {
  const seg = relPath(row).split("/")
  return seg.length > 1 && seg[0] !== "служебное" && seg[seg.length - 1] !== "index.md"
}

// «2026-12-25» → «25.12.2026».
function fmtDate(iso: string): string {
  const m = iso.match(/^(\d{4})-(\d{2})-(\d{2})/)
  return m ? `${m[3]}.${m[2]}.${m[1]}` : iso
}

// «472 карточки», «1385 карточек»: русское склонение после числительного.
function plural(n: number, one: string, few: string, many: string): string {
  const m10 = n % 10
  const m100 = n % 100
  if (m10 === 1 && m100 !== 11) return one
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few
  return many
}

export default ((opts?: Options) => {
  const Footer: QuartzComponent = ({ fileData, allFiles, cfg, displayClass }: QuartzComponentProps) => {
    const slug = fileData.slug
    const rows = (allFiles ?? []) as Row[]
    const cards = rows.filter(isCard)

    let updated = ""
    for (const card of cards) {
      const u = str(card.frontmatter?.updated)
      if (u > updated) updated = u
    }

    const parts = [str(cfg?.pageTitle)]
    if (updated) parts.push(`данные обновлены ${fmtDate(updated)}`)
    if (cards.length) parts.push(`${cards.length} ${plural(cards.length, "карточка", "карточки", "карточек")}`)

    return (
      <footer class={classNames(displayClass, "tmb-footer")}>
        <p class="tmb-footer-line">{parts.join(" · ")}</p>
        <ul class="tmb-footer-links">
          <li>
            <a href={slug ? resolveRelative(slug, "О-проекте" as any) : "./"}>О проекте</a>
          </li>
          {opts?.repo && (
            <li>
              <a href={opts.repo}>Исходники на GitHub</a>
            </li>
          )}
          <li>
            <a href="https://quartz.jzhao.xyz/">Собрано на Quartz</a>
          </li>
        </ul>
      </footer>
    )
  }

  Footer.css = style
  return Footer
}) satisfies QuartzComponentConstructor
