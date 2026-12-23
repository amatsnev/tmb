// Провайдер подложки мини-карты: "osm" (Leaflet + OpenStreetMap) или "yandex".

export type MapProvider = "osm" | "yandex"

export const MAP_PROVIDER: MapProvider = "yandex"

// Ключ JavaScript API Яндекс Карт. Он клиентский — виден в исходниках страницы,
// это нормально; в кабинете разработчика его стоит ограничить доменами вики.
// Бесплатный ключ действует по условиям Яндекс для публично доступных проектов
// (см. yandex.ru/dev/commercial/doc/ru/), лимит 500 запросов в сутки.
export const YANDEX_API_KEY = "93ceb0ba-9f7d-4aa6-bae0-86374b5eda72"

export const YANDEX_API_VERSION = "2.1"

// Страница общей карты города: `данные/служебное/Карта Тамбова.md`, её пишет
// `tmb gen`, рисует компонент CityMap. Slug — путь файла без расширения, как его
// делает Quartz (пробел → дефис).
export const CITY_MAP_SLUG = "служебное/Карта-Тамбова"

// Зум, с которым мини-карта карточки отправляет на общую карту: в кадре
// квартал — соседние дома видны отдельными метками и по ним можно кликать.
export const CITY_MAP_ZOOM = 17
