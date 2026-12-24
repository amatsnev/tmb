import { QuartzTransformerPlugin } from "../../plugins/types"

/**
 * Счётчик «Яндекс.Метрики» (посетители сайта на GitHub Pages).
 *
 * `METRIKA_ID` — номер счётчика из кабинета metrika.yandex.ru (раздел
 * «Счётчики»), сайт в нём — `amatsnev.github.io/tmb`. Пока номер 0, сниппет
 * в страницы не попадает: пустой номер только зря грузил бы `tag.js`.
 * Номер не секрет — он виден в исходном коде любой страницы со счётчиком.
 *
 * Штатная аналитика Quartz (`analytics` в quartz.config.ts) Метрику не умеет
 * (там plausible/goatcounter/…), поэтому она выключена — `null`.
 *
 * Метрика шлёт хит при загрузке страницы (`init`), а Quartz-SPA ходит по сайту
 * без перезагрузки: на каждое событие `nav` (Quartz шлёт его после подмены
 * страницы, уже с новым адресом) отправляем ещё `hit`. Скрипт отдаём
 * JS-ресурсом `afterDOMReady` — Quartz рендерит такой в конце `<body>` с
 * `data-persist`, micromorph такую вставку при SPA-переходах не трогает:
 * скрипт выполняется один раз при загрузке страницы, а слушатель `nav` висит
 * на `document` и работает дальше.
 *
 * Вебвизор (запись сессий) не включаем — только счётчик, карта кликов и
 * ссылки. Нужна запись сессий — добавьте `webvisor: true` в `metrikaSnippet`.
 */
export const METRIKA_ID = 0

function metrikaSnippet(id: number): string {
  return `(function (m, e, t, r, i, k, a) {
  m[i] = m[i] || function () { (m[i].a = m[i].a || []).push(arguments) };
  m[i].l = 1 * new Date();
  for (var j = 0; j < document.scripts.length; j++) { if (document.scripts[j].src === r) { return; } }
  k = e.createElement(t); a = e.getElementsByTagName(t)[0]; k.async = 1; k.src = r; a.parentNode.insertBefore(k, a);
})(window, document, "script", "https://mc.yandex.ru/metrika/tag.js", "ym");

ym(${id}, "init", { clickmap: true, trackLinks: true, accurateTrackBounce: true });

document.addEventListener("nav", function () {
  ym(${id}, "hit", window.location.href);
});`
}

export const TmbMetrika: QuartzTransformerPlugin = () => {
  return {
    name: "TmbMetrika",
    externalResources() {
      if (!METRIKA_ID) return {}
      return {
        js: [
          {
            loadTime: "afterDOMReady",
            contentType: "inline",
            script: metrikaSnippet(METRIKA_ID),
            spaPreserve: true,
          },
        ],
      }
    },
  }
}
