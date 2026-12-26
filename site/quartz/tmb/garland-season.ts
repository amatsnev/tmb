// Сезон новогодней гирлянды (Garland.tsx): 1 декабря — 13 января включительно.
// 14-го, на Старый Новый год, её уже нет.
//
// Одна функция на две стороны: сборка (Garland.tsx не отдаёт контейнер в HTML
// после срока) и браузер (garland.inline.ts гасит страницу, которую не успели
// пересобрать). Дата берётся по местным часам машины: на сборке это часы
// сборщика (в CI — UTC), в браузере — часы читателя.
export function inNewYearSeason(now: Date = new Date()): boolean {
  const month = now.getMonth() + 1
  const day = now.getDate()
  return (month === 12 && day >= 1) || (month === 1 && day <= 13)
}
