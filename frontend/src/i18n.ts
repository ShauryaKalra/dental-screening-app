import i18n from "i18next";
import { initReactI18next } from "react-i18next";

// Every file in ./locales is registered automatically: adding hi.json is all it takes to offer Hindi.
// Policy text lives in ./content (privacy.en.json, privacy.hi.json, ...) as its own namespace, so it can be reviewed on its own.
const files = import.meta.glob("./locales/*.json", { eager: true, import: "default" }) as Record<string, object>;
const policies = import.meta.glob("./content/privacy.*.json", { eager: true, import: "default" }) as Record<string, object>;
const resources: Record<string, Record<string, object>> = {};
for (const [path, json] of Object.entries(files)) resources[path.match(/\/(\w+)\.json$/)![1]] = { translation: json };
for (const [path, json] of Object.entries(policies)) {
  const lang = path.match(/privacy\.(\w+)\.json$/)![1];
  (resources[lang] ??= {}).privacy = json;
}

const preferred = (navigator.language || "en").slice(0, 2);
const lng = preferred in resources ? preferred : "en";

void i18n.use(initReactI18next).init({ resources, lng, fallbackLng: "en", interpolation: { escapeValue: false } });
document.documentElement.lang = lng;

export default i18n;
