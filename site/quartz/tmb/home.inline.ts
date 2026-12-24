// Кнопка «Поиск» в шапке главной открывает штатное окно поиска Quartz
// (кнопка .search-button в левой колонке): своей логики поиска не дублируем.

function initHomeSearch() {
  for (const btn of document.querySelectorAll<HTMLButtonElement>(".tmb-home-search")) {
    btn.addEventListener("click", () => {
      const search = document.querySelector<HTMLButtonElement>(".search-button")
      search?.click()
    })
  }
}

document.addEventListener("nav", initHomeSearch)
