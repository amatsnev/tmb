// Новогодняя гирлянда: шнур с провисами и лампочки в контейнере .tmb-garland.
//
// Контейнер приходит из Garland.tsx пустым, а геометрия рисуется здесь: она
// зависит от ширины окна, и держать по сорок лампочек в HTML каждой из
// полутора тысяч страниц незачем. Сезон решает inNewYearSeason — та же
// функция на сборке решает, отдавать ли контейнер вовсе, а здесь гасит
// страницу, которую пересобрать не успели (вкладка из кэша после 13 января).

import { inNewYearSeason } from "./garland-season"

const SWAG = 180 // ширина одного провиса, px
const STEP = 60 // шаг лампочек: три на провис
const VB_H = 40 // высота viewBox шнура; провис занимает 4…24 из 40
const MAX = 2560 // шире не рисуем: 2560 + провис хватает с запасом
const MIN = 320 // уже телефона не бывает

// Четыре цвета по кругу: янтарь, приглушённый красный, тёплый белый и бирюза
// из палитры сайта (tertiary). Читаются и на светлом #faf8f8, и на тёмном #161618.
const COLORS = ["#e6a532", "#c2574f", "#efe6cf", "#6fada3"]

// Шнур: на каждом шаге SWAG провис параболой — M x,4 Q x+90,44 x+180,4, то есть
// середина провиса на y=24. Лампочки считают высоту тем же wireY() ниже.
function wirePath(width: number): string {
  const swags = Math.ceil(width / SWAG) + 1
  let d = "M0,4"
  for (let i = 0; i < swags; i++) {
    d += ` Q${i * SWAG + SWAG / 2},44 ${(i + 1) * SWAG},4`
  }
  return d
}

// Высота шнура в точке провиса (t — доля от 0 до 1), в единицах viewBox:
// квадратичная кривая из (0,4) с контролем (0.5,44) в (1,4) даёт 4 + 80·t·(1−t).
function wireY(t: number): number {
  return 4 + 80 * t * (1 - t)
}

function width(): number {
  return Math.min(Math.max(window.innerWidth, MIN), MAX) + SWAG
}

function build(host: HTMLElement): void {
  const w = width()
  host.replaceChildren()
  host.dataset.width = String(w)

  const ns = "http://www.w3.org/2000/svg"
  const svg = document.createElementNS(ns, "svg")
  svg.setAttribute("viewBox", `0 0 ${w} ${VB_H}`)
  // По вертикали шнур растягивается на высоту полосы, по горизонтали — 1:1,
  // иначе провис и лампочки разъехались бы при смене ширины окна.
  svg.setAttribute("preserveAspectRatio", "none")
  svg.setAttribute("aria-hidden", "true")
  svg.setAttribute("focusable", "false")
  svg.style.width = `${w}px`

  const path = document.createElementNS(ns, "path")
  path.setAttribute("d", wirePath(w))
  path.setAttribute("fill", "none")
  path.setAttribute("stroke", "currentColor")
  path.setAttribute("stroke-width", "1.4")
  path.setAttribute("vector-effect", "non-scaling-stroke")
  svg.appendChild(path)
  host.appendChild(svg)

  for (let i = 0; i * STEP < w; i++) {
    const x = i * STEP + STEP / 2
    const bulb = document.createElement("i")
    bulb.className = "tmb-garland-bulb"
    bulb.style.left = `${x}px`
    bulb.style.top = `${(wireY((x % SWAG) / SWAG) / VB_H) * 100}%`
    bulb.style.color = COLORS[i % COLORS.length]
    // Задержка по золотому сечению: огоньки горят вразнобой, а не волной.
    bulb.style.setProperty("--d", ((i * 0.618034) % 1).toFixed(3))
    host.appendChild(bulb)
  }
}

function setup(): void {
  const host = document.querySelector<HTMLElement>(".tmb-garland")
  if (!host) return
  if (!inNewYearSeason()) {
    // Страница из кэша после 13 января: разметка ещё с контейнером, убираем его
    // вместе с полосой — в DOM не остаётся ничего, что занимало бы место.
    host.remove()
    return
  }
  // Уже нарисовано и хватает на текущую ширину окна — не трогаем (SPA-переход
  // приносит тот же узел, а лампочки задваивать нельзя).
  if (host.dataset.width && Number(host.dataset.width) >= width()) return
  build(host)
}

setup()
document.addEventListener("nav", setup)

let resizeTimer: number | undefined
window.addEventListener("resize", () => {
  window.clearTimeout(resizeTimer)
  resizeTimer = window.setTimeout(setup, 200)
})
