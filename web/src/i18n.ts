/** Texts live in langs/<language>/<page>.json. English is the reference: a text missing elsewhere shows in English.
 *  To add a language: copy langs/en, translate the values, and add one line to LANGUAGES. */
export const LANGUAGES = { en: "English", km: "ខ្មែរ", zh: "中文", vi: "Tiếng Việt", lo: "ລາວ" } as const;
export type Lang = keyof typeof LANGUAGES;

type Pages = {
  common: typeof import("./langs/en/common.json"); labels: typeof import("./langs/en/labels.json"); menu: typeof import("./langs/en/menu.json"); account: typeof import("./langs/en/account.json");
  alerts: typeof import("./langs/en/alerts.json"); audit: typeof import("./langs/en/audit.json"); device: typeof import("./langs/en/device.json"); devices: typeof import("./langs/en/devices.json");
  computer_users: typeof import("./langs/en/computer_users.json"); dlp: typeof import("./langs/en/dlp.json"); home: typeof import("./langs/en/home.json"); jobs: typeof import("./langs/en/jobs.json"); lab: typeof import("./langs/en/lab.json");
  login: typeof import("./langs/en/login.json"); network: typeof import("./langs/en/network.json"); organization: typeof import("./langs/en/organization.json"); power: typeof import("./langs/en/power.json");
  productivity: typeof import("./langs/en/productivity.json"); reports: typeof import("./langs/en/reports.json"); remote: typeof import("./langs/en/remote.json"); rules: typeof import("./langs/en/rules.json"); settings: typeof import("./langs/en/settings.json");
  software: typeof import("./langs/en/software.json"); tickets: typeof import("./langs/en/tickets.json");
};

const files = import.meta.glob<Record<string, string>>("./langs/*/*.json", { import: "default" });
const loaded: Record<string, Record<string, string>> = {};

function choose(): Lang {
  const known = (v?: string | null): v is Lang => !!v && v in LANGUAGES;
  const saved = localStorage.getItem("lang");
  if (known(saved)) return saved;
  return navigator.languages.map((l) => l.split("-")[0]).find(known) ?? "km";
}
export const lang = choose();

export function setLang(l: Lang) {
  localStorage.setItem("lang", l);
  location.reload();
}

/** Runs before any page is imported, because pages read texts while they load. */
export async function loadTexts() {
  await Promise.all(Object.entries(files).map(async ([path, load]) => {
    const [, l, name] = path.match(/langs\/(.+)\/(.+)\.json$/)!;
    if (l === "en" || l === lang) loaded[`${l}/${name}`] = await load();
  }));
}

export const messages = (name: keyof Pages): Record<string, string> => ({ ...loaded[`en/${name}`], ...loaded[`${lang}/${name}`] });

/** const t = page("home"): texts of that page, then those shared by several pages. {name} in a text is replaced by vars.name. */
export function page<P extends keyof Pages>(name: P) {
  const texts = { ...messages("common"), ...messages(name) };
  return (key: (keyof Pages[P] | keyof Pages["common"]) & string, vars?: Record<string, string | number>) =>
    texts[key].replace(/\{(\w+)\}/g, (all, v) => String(vars?.[v] ?? all));
}
