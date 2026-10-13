import i18n from "i18next";
import { initReactI18next } from "react-i18next";

// Every file in ./locales is registered automatically: adding hi.json is all it takes to offer Hindi.
const files = import.meta.glob("./locales/*.json", { eager: true, import: "default" }) as Record<string, object>;
const resources = Object.fromEntries(
  Object.entries(files).map(([path, json]) => [path.match(/\/(\w+)\.json$/)![1], { translation: json }]),
);

const preferred = (navigator.language || "en").slice(0, 2);
const lng = preferred in resources ? preferred : "en";

void i18n.use(initReactI18next).init({ resources, lng, fallbackLng: "en", interpolation: { escapeValue: false } });
document.documentElement.lang = lng;

export default i18n;
