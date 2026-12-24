// Свёрнутый блок «Данные» в мобильной карточке: раскрытое состояние не должно
// переезжать на следующую карточку при SPA-переходе (micromorph сохраняет
// `open` у того же узла `<details>`).
function collapseInfoboxData() {
  for (const box of document.querySelectorAll<HTMLDetailsElement>(".tmb-infobox-data")) {
    box.open = false
  }
}

document.addEventListener("nav", collapseInfoboxData)
