import dayjs from "dayjs";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App } from "antd";

export type Row = Record<string, any>;

export const lang: "km" | "en" = localStorage.getItem("lang") === "en" ? "en" : "km";
export const t = (km: string, en: string) => (lang === "km" ? km : en);

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T = any>(path: string, method = "GET", body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  const r = await fetch("/api" + path, {
    method,
    headers: { "X-CrossLab": "1", ...(body !== undefined && !form ? { "Content-Type": "application/json" } : {}) },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  });
  const data = await r.json().catch(() => null);
  if (!r.ok) {
    const d = data?.detail;
    throw new ApiError(r.status, Array.isArray(d) ? d.map((e: Row) => `${e.loc?.at(-1)}: ${e.msg}`).join("; ") : d || `HTTP ${r.status}`);
  }
  return data;
}

export const useGet = <T = any>(path: string, options: Row = {}) => useQuery<T>({ queryKey: [path], queryFn: () => api<T>(path), ...options });

/** Runs a change, refreshes what is on screen and shows the outcome. */
export function useAct() {
  const { message } = App.useApp();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (a: { path: string; method?: string; body?: unknown; ok?: string }) => api(a.path, a.method ?? "POST", a.body),
    onSuccess: (_, a) => {
      client.invalidateQueries();
      message.success(_?.detail ?? a.ok ?? t("បានរក្សាទុក", "Saved"));
    },
    onError: (e) => message.error(e.message, 6),
  });
}

export const when = (v?: string | null) => (v ? dayjs(v).format("DD/MM/YYYY HH:mm") : "–");
export const bytes = (n?: number | null) => {
  if (n == null) return "–";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < 4) {
    n /= 1024;
    i++;
  }
  return `${+n.toFixed(i > 1 && n < 100 ? 1 : 0)} ${units[i]}`;
};
export const duration = (s: number) => {
  const h = Math.floor(s / 3600);
  const m = Math.round((s % 3600) / 60);
  return h ? `${h}${t(" ម៉ោង ", "h ")}${m}${t(" នាទី", "m")}` : `${m}${t(" នាទី", "m")}`;
};
/** kbit/s as people say it: 5 Mbps. 0 means no limit. */
export const speed = (kbps?: number) => (!kbps ? "∞" : kbps >= 1000 ? `${+(kbps / 1000).toFixed(1)} Mbps` : `${kbps} kbps`);
export const RANK: Record<string, number> = { manager: 1, viewer: 1, auditor: 1, operator: 2, admin: 3 };

/** Round axis steps in the unit people read: 0, 0.5, 1.0 GB rather than 0, 668 MB, 1.3 GB. */
export function ticks(top: number, unit: number): number[] {
  const raw = Math.max(top, unit / 100) / unit / 4;
  const p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].find((m) => m * p >= raw)! * p * unit;
  return [0, 1, 2, 3, 4].map((i) => i * step).filter((v, i) => v - step < top || i < 2);
}
export const byteUnit = (top: number) => 1024 ** Math.max(1, Math.min(4, Math.floor(Math.log2(Math.max(top, 1)) / 10)));
export const timeUnit = (top: number) => (top >= 3600 ? 3600 : 60);
