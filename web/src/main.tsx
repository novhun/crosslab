import { loadTexts } from "./i18n";

// The texts first: start.tsx and everything below it reads them while loading.
loadTexts().then(() => import("./start"));
