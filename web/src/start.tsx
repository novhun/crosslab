import "@fontsource-variable/noto-sans-khmer";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { App as AntApp, ConfigProvider, theme } from "antd";
import enUS from "antd/locale/en_US";
import kmKH from "antd/locale/km_KH";
import viVN from "antd/locale/vi_VN";
import zhCN from "antd/locale/zh_CN";
import dayjs from "dayjs";
import "dayjs/locale/km";
import "dayjs/locale/lo";
import "dayjs/locale/vi";
import "dayjs/locale/zh-cn";
import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { ApiError } from "./lib";
import { lang } from "./i18n";
import "./style.css";

dayjs.locale(lang === "zh" ? "zh-cn" : lang);
// Ant Design has no Lao; its few own words (OK, page numbers) stay English there.
const ANTD = { en: enUS, km: kmKH, zh: zhCN, vi: viVN, lo: enUS };

// System fonts for Chinese, Vietnamese and Lao: every current OS has them.
const FONTS = `${lang === "km" ? '"Noto Sans Khmer Variable", ' : ""}system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", "Lao Sangam MN", "Leelawadee UI", "Noto Sans Lao", "Noto Sans Khmer Variable", sans-serif`;

const client = new QueryClient({ defaultOptions: { queries: { staleTime: 5000, refetchInterval: 60000, retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status < 500) } } });

function Root() {
  const [dark, setDark] = useState(localStorage.getItem("theme") ? localStorage.getItem("theme") === "dark" : matchMedia("(prefers-color-scheme: dark)").matches);
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.documentElement.lang = lang === "zh" ? "zh-CN" : lang;
  }, [dark]);
  const toggle = () => {
    localStorage.setItem("theme", dark ? "light" : "dark");
    setDark(!dark);
  };
  return (
    <ConfigProvider locale={ANTD[lang]} theme={{ algorithm: dark ? theme.darkAlgorithm : theme.defaultAlgorithm, token: { fontFamily: FONTS, borderRadius: 8 }, components: { Layout: { siderBg: dark ? "#141414" : "#ffffff", headerBg: dark ? "#141414" : "#ffffff" } } }}>
      <AntApp>
        <BrowserRouter><App dark={dark} toggleTheme={toggle} /></BrowserRouter>
      </AntApp>
    </ConfigProvider>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><QueryClientProvider client={client}><Root /></QueryClientProvider></StrictMode>);
