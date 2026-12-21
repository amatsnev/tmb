// Провайдер подложки мини-карты: "osm" (Leaflet + OpenStreetMap) или "yandex".

export type MapProvider = "osm" | "yandex"

export const MAP_PROVIDER: MapProvider = "yandex"

// Ключ JavaScript API Яндекс Карт. Он клиентский — виден в исходниках страницы,
// это нормально; в кабинете разработчика его стоит ограничить доменами вики.
// Бесплатный ключ действует по условиям Яндекс для публично доступных проектов
// (см. yandex.ru/dev/commercial/doc/ru/), лимит 500 запросов в сутки.
export const YANDEX_API_KEY = "93ceb0ba-9f7d-4aa6-bae0-86374b5eda72"

export const YANDEX_API_VERSION = "2.1"
