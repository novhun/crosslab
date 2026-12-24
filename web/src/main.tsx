import "@fontsource-variable/noto-sans-khmer";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { App as AntApp, ConfigProvider, theme } from "antd";
import kmKH from "antd/locale/km_KH";
import enUS from "antd/locale/en_US";
import dayjs from "dayjs";
import "dayjs/locale/km";
import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { ApiError, lang } from "./lib";
import "./style.css";

dayjs.locale(lang);

const client = new QueryClient({ defaultOptions: { queries: { staleTime: 5000, refetchInterval: 60000, retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status < 500) } } });

function Root() {
  const [dark, setDark] = useState(localStorage.getItem("theme") ? localStorage.getItem("theme") === "dark" : matchMedia("(prefers-color-scheme: dark)").matches);
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.documentElement.lang = lang;
  }, [dark]);
  const toggle = () => {
    localStorage.setItem("theme", dark ? "light" : "dark");
    setDark(!dark);
  };
  return (
    <ConfigProvider locale={lang === "km" ? kmKH : enUS} theme={{ algorithm: dark ? theme.darkAlgorithm : theme.defaultAlgorithm, token: { fontFamily: '"Noto Sans Khmer Variable", system-ui, -apple-system, "Segoe UI", sans-serif', borderRadius: 8 }, components: { Layout: { siderBg: dark ? "#141414" : "#ffffff", headerBg: dark ? "#141414" : "#ffffff" } } }}>
      <AntApp>
        <BrowserRouter><App dark={dark} toggleTheme={toggle} /></BrowserRouter>
      </AntApp>
    </ConfigProvider>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><QueryClientProvider client={client}><Root /></QueryClientProvider></StrictMode>);
