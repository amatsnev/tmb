// Защита от устаревшего скрипта в давно открытой вкладке.
//
// Quartz-SPA не перезагружает postscript.js при переходах по сайту: после
// пересборки и деплоя в старой вкладке новая разметка страниц приходит из
// свежего HTML, а в памяти остаётся прежний JS — новые элементы (чейбоксы
// слоёв, фильтры) на вид есть, но их обработчики не работают.
//
// `tmb site deploy` кладёт в <head> каждой страницы
// <meta name="tmb-build" content="<хеш сборки>">. Скрипт запоминает хеш, с
// которым загрузился, и на переходе сверяет его с мета текущей страницы:
// не совпал — перезагружаем вкладку, чтобы подтянуть свежий бандл.

const loadedBuild =
  document.querySelector<HTMLMetaElement>('meta[name="tmb-build"]')?.content || ""

function checkBuild(): void {
  const current =
    document.querySelector<HTMLMetaElement>('meta[name="tmb-build"]')?.content || ""
  if (loadedBuild && current && current !== loadedBuild) {
    location.reload()
  }
}

document.addEventListener("nav", checkBuild)
