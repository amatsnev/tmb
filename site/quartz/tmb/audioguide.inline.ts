// Плеер «Мобильного гида» на карточке и на странице «Мобильный гид».
//
// Звук — сам файл администрации (поле `аудиогид`, .WAV): он и стоит в <audio src>,
// ничего не копируем. Файл тянется только по нажатию (`preload="none"`). Играет
// один плеер за раз: на странице-гиде их под пятьдесят. Если файл не открылся
// (сеть, 404) — показываем подсказку (класс is-failed).

let current: HTMLAudioElement | null = null

function fmt(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return "0:00"
  const t = Math.round(sec)
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`
}

function paint(box: HTMLElement, audio: HTMLAudioElement): void {
  const time = box.querySelector<HTMLElement>(".tmb-audio-time")
  const seek = box.querySelector<HTMLInputElement>(".tmb-audio-seek")
  // пока не играет — показываем длительность, пока играет — позицию
  const known = Number.isFinite(audio.duration) && audio.duration > 0
  const shown = audio.paused && known ? audio.duration : audio.currentTime
  if (time) time.textContent = fmt(shown)
  if (seek && Number.isFinite(audio.duration) && audio.duration > 0) {
    seek.value = String(Math.round((audio.currentTime / audio.duration) * 1000))
  }
}

function setup(box: HTMLElement): void {
  const audio = box.querySelector<HTMLAudioElement>("audio")
  const btn = box.querySelector<HTMLButtonElement>(".tmb-audio-btn")
  const seek = box.querySelector<HTMLInputElement>(".tmb-audio-seek")
  if (!audio || !btn) return
  if (box.dataset.ready === "1") return
  box.dataset.ready = "1"

  btn.addEventListener("click", () => {
    if (current && current !== audio) current.pause()
    if (audio.paused) {
      current = audio
      void audio.play().catch(() => {
        box.classList.add("is-failed")
      })
    } else {
      audio.pause()
    }
  })

  audio.addEventListener("play", () => {
    box.classList.add("is-playing")
    current = audio
  })
  audio.addEventListener("pause", () => box.classList.remove("is-playing"))
  audio.addEventListener("ended", () => {
    box.classList.remove("is-playing")
    if (box.dataset.autonext === "1") {
      // «слушать подряд»: страница-гид ставит этот флаг на всех, кроме последнего
      const next = nextPlayer(box)
      next?.querySelector<HTMLButtonElement>(".tmb-audio-btn")?.click()
    }
  })
  audio.addEventListener("timeupdate", () => paint(box, audio))
  audio.addEventListener("loadedmetadata", () => paint(box, audio))
  audio.addEventListener("error", () => {
    box.classList.remove("is-playing")
    box.classList.add("is-failed")
  })

  seek?.addEventListener("input", () => {
    if (Number.isFinite(audio.duration) && audio.duration > 0) {
      audio.currentTime = (Number(seek.value) / 1000) * audio.duration
    }
  })
  // клик по полосе не должен уводить со страницы ссылке-подписи рядом
  seek?.addEventListener("click", (ev) => ev.stopPropagation())
}

function nextPlayer(box: HTMLElement): HTMLElement | null {
  let node = box.parentElement
  while (node && !node.querySelector(".tmb-audio")) node = node.parentElement
  const all = Array.from(document.querySelectorAll<HTMLElement>(".tmb-audio"))
  const at = all.indexOf(box)
  return at >= 0 && at + 1 < all.length ? all[at + 1] : null
}

function initPlayers(): void {
  for (const box of Array.from(document.querySelectorAll<HTMLElement>(".tmb-audio"))) {
    setup(box)
  }
}

// Уход со страницы (в том числе SPA-переходом) глушит звук: плеер остаётся
// в старом узле, а слушать его на другой карточке никто не просил.
function stopOnLeave(): void {
  for (const audio of Array.from(document.querySelectorAll<HTMLAudioElement>(".tmb-audio-el"))) {
    if (!audio.paused) audio.pause()
  }
  current = null
}

document.addEventListener("nav", initPlayers)
document.addEventListener("nav", stopOnLeave)
// Страница «Мобильный гид» строит список плееров сама (mobileguide.inline.ts)
// и просит оживить их этим событием.
document.addEventListener("tmb:players", initPlayers)
window.addEventListener("pagehide", stopOnLeave)
