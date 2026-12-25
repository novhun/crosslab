import { DeleteOutlined, DesktopOutlined, EditOutlined, GlobalOutlined, MobileOutlined, PlusOutlined, SearchOutlined } from "@ant-design/icons";
import { Button, Checkbox, Dropdown, Form, Input, InputNumber, Modal, Popconfirm, Select, Space, Switch, Table, Tag, TimePicker, type TableProps } from "antd";
import dayjs from "dayjs";
import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { LANGUAGES, lang, messages, page, setLang, type Lang } from "./i18n";
import { RANK, ticks, useAct, useGet, type Row } from "./lib";

const t = page("common");

export const UserContext = createContext<Row>({});
export const useRole = (): string => useContext(UserContext).role;
export const useCan = (role: string) => RANK[useContext(UserContext).role] >= RANK[role];

export const LanguagePicker = () => (
  <Dropdown menu={{ selectedKeys: [lang], items: Object.entries(LANGUAGES).map(([key, label]) => ({ key, label: <span lang={key}>{label}</span> })), onClick: (e) => setLang(e.key as Lang) }}><Button type="text" icon={<GlobalOutlined />}>{LANGUAGES[lang]}</Button></Dropdown>
);

export const On = ({ v }: { v: boolean }) => (v ? <Tag color="green">{t("on")}</Tag> : <Tag>{t("off")}</Tag>);

export const Head = ({ title, sub, children }: { title: string; sub?: string; children?: ReactNode }) => (
  <div className="page-head">
    <div>
      <h1>{title}</h1>
      {sub && <p>{sub}</p>}
    </div>
    <Space wrap>{children}</Space>
  </div>
);

// ---------- labels: always colour plus words ----------
const COLORS: Record<string, string> = {
  critical: "red", warning: "gold", info: "blue", open: "red", ack: "blue", resolved: "green", in_progress: "blue", closed: "green", running: "processing",
  success: "green", failed: "red", allowed: "green", allow: "green", blocked: "red", block: "red", block_failed: "volcano", added: "blue", changed: "gold",
  productive: "blue", unproductive: "orange", neutral: "cyan", high: "red", manager: "geekblue", admin: "purple", operator: "blue", auditor: "cyan",
};
const labels: Record<string, string> = messages("labels");
export const label = (v: string) => labels[v] ?? v;
export const Badge = ({ v }: { v?: string | null }) => (v ? <Tag color={COLORS[v]}>{label(v)}</Tag> : null);

// ---------- operating system icons ----------
/** Crisp brand icon matching the device operating system (Windows, macOS, Linux, Android, iOS, ChromeOS). */
export function OsIcon({ os, size = 18 }: { os?: string | null; size?: number }) {
  const s = (os ?? "").toLowerCase();
  const base = { width: size, height: size, viewBox: "0 0 24 24", className: "os-icon", "aria-hidden": true as const };
  if (s.includes("win")) {
    return (
      <svg {...base}>
        <path fill="#0078D4" d="M2 3.5 11.2 2.2v9H2v-7.7zm10.4-1.5L22 0.6v10.6h-9.6V2zM2 12.4h9.2v9L2 20.1v-7.7zm10.4 0H22v10.6l-9.6-1.4v-9.2z" />
      </svg>
    );
  }
  if (s.includes("mac") || s.includes("darwin") || s.includes("osx") || s.includes("ios") || s.includes("ipad") || s.includes("iphone")) {
    return (
      <svg {...base}>
        <path fill="currentColor" d="M16.36 12.64c-.02-2.1 1.72-3.12 1.8-3.17-.98-1.44-2.51-1.63-3.05-1.65-1.29-.13-2.53.77-3.19.77-.66 0-1.67-.75-2.75-.73-1.41.02-2.72.83-3.44 2.1-1.47 2.55-.38 6.32 1.05 8.39.7 1.01 1.53 2.14 2.63 2.1 1.06-.04 1.46-.68 2.74-.68 1.28 0 1.64.68 2.75.66 1.14-.02 1.86-1.03 2.55-2.04.81-1.18 1.14-2.32 1.16-2.38-.03-.01-2.22-.85-2.25-3.37zM14.27 6.45c.58-.7.97-1.68.86-2.66-.84.03-1.86.56-2.46 1.26-.54.62-1.01 1.62-.89 2.57.94.07 1.91-.47 2.49-1.17z" />
      </svg>
    );
  }
  if (s.includes("android")) {
    return (
      <svg {...base}>
        <path fill="#3DDC84" d="M17.523 15.34a1 1 0 1 1 0-2 1 1 0 0 1 0 2zm-11.046 0a1 1 0 1 1 0-2 1 1 0 0 1 0 2zm11.405-6.02 1.997-3.46a.416.416 0 0 0-.152-.567.416.416 0 0 0-.568.152L17.136 8.95C15.56 8.23 13.83 7.83 12 7.83s-3.56.4-5.136 1.12L4.841 5.445a.416.416 0 0 0-.568-.152.416.416 0 0 0-.152.567l1.997 3.46C2.688 11.186.343 14.658 0 18.76h24c-.343-4.102-2.688-7.574-6.118-9.44z" />
      </svg>
    );
  }
  if (s.includes("chrome")) {
    return (
      <svg {...base}>
        <circle cx="12" cy="12" r="10" fill="#4285F4" />
        <path fill="#EA4335" d="M12 2a10 10 0 0 1 8.66 5H12a5 5 0 0 0-4.33 2.5L4.34 5.75A9.97 9.97 0 0 1 12 2z" />
        <path fill="#FBBC05" d="M4.34 5.75 7.67 11.5A5 5 0 0 0 12 17l-3.33 5.75A10 10 0 0 1 4.34 5.75z" />
        <path fill="#34A853" d="M20.66 7A10 10 0 0 1 12 22l3.33-5.75A5 5 0 0 0 17 12c0-.93-.25-1.8-.69-2.5L20.66 7z" />
        <circle cx="12" cy="12" r="4.2" fill="#fff" />
        <circle cx="12" cy="12" r="3.2" fill="#4285F4" />
      </svg>
    );
  }
  if (/(linux|ubuntu|debian|fedora|rocky|rhel|centos|suse|arch|alpine|mint|raspbian|raspberry)/.test(s)) {
    return (
      <svg {...base}>
        <path fill="#1f2937" d="M12 1.8c-2.6 0-4 2.1-4 4.8 0 1.4.2 2.4-.5 3.6-1 1.7-2.6 3.7-2.6 6.1 0 2.5 1.8 4.4 4.1 4.9.5.8 1.7 1.3 3 1.3s2.5-.5 3-1.3c2.3-.5 4.1-2.4 4.1-4.9 0-2.4-1.6-4.4-2.6-6.1-.7-1.2-.5-2.2-.5-3.6 0-2.7-1.4-4.8-4-4.8z" />
        <ellipse cx="12" cy="15.3" rx="4.2" ry="4.8" fill="#ffffff" />
        <circle cx="10.4" cy="6.6" r="1.15" fill="#ffffff" />
        <circle cx="13.6" cy="6.6" r="1.15" fill="#ffffff" />
        <circle cx="10.6" cy="6.7" r="0.55" fill="#111827" />
        <circle cx="13.4" cy="6.7" r="0.55" fill="#111827" />
        <path fill="#F59E0B" d="M12 7.8c-1 0-1.9.5-1.9 1s1 .9 1.9.9 1.9-.4 1.9-.9-.9-1-1.9-1zM7.6 20.4c-1.1.2-2.2.8-2.2 1.5 0 .6 1 .9 2.3.8 1.2-.1 2.1-.6 2.1-1.2 0-.6-.9-1.2-2.2-1.1zm8.8 0c-1.3-.1-2.2.5-2.2 1.1 0 .6.9 1.1 2.1 1.2 1.3.1 2.3-.2 2.3-.8 0-.7-1.1-1.3-2.2-1.5z" />
      </svg>
    );
  }
  if (s.includes("phone") || s.includes("mobile")) {
    return <MobileOutlined style={{ fontSize: size - 2 }} className="os-icon" />;
  }
  return <DesktopOutlined style={{ fontSize: size - 2 }} className="os-icon" />;
}

export const OsLabel = ({ os, version }: { os?: string | null; version?: string | null }) => (
  <span className="os-label">
    <OsIcon os={os} size={18} />
    <span>{[os, version].filter(Boolean).join(" ") || "–"}</span>
  </span>
);

// ---------- program icons ----------
/** The program's own icon; its first letter while no machine has sent one. */
export function AppName({ name, icon }: { name: string; icon?: string | null }) {
  const [broken, setBroken] = useState(false);
  const hue = [...name].reduce((h, c) => (h * 31 + c.codePointAt(0)!) % 360, 7);
  return (
    <span className="app-name">
      {icon && !broken ? <img src={`/api/app-icons/${icon}`} width={28} height={28} alt="" loading="lazy" onError={() => setBroken(true)} /> : <i aria-hidden style={{ background: `hsl(${hue} 45% 42%)` }}>{([...name.replace(/[^\p{L}\p{N}]/gu, "")][0] ?? "?").toUpperCase()}</i>}
      <span>{name}</span>
    </span>
  );
}

// ---------- table with search ----------
export function Grid<T extends Row>({ search = true, extra, ...p }: TableProps<T> & { search?: boolean; extra?: ReactNode }) {
  const [q, setQ] = useState("");
  const rows = useMemo(() => {
    const s = q.trim().toLowerCase();
    return s ? p.dataSource?.filter((r) => JSON.stringify(r).toLowerCase().includes(s)) : p.dataSource;
  }, [q, p.dataSource]);
  return (
    <>
      {(search || extra) && (
        <Space wrap style={{ marginBottom: 12 }}>
          {search && <Input allowClear prefix={<SearchOutlined />} placeholder={t("search")} aria-label={t("search")} value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 240 }} />}
          {extra}
        </Space>
      )}
      <Table<T> rowKey="id" size="middle" scroll={{ x: "max-content" }} pagination={{ defaultPageSize: 20, hideOnSinglePage: true }} {...p} dataSource={rows} />
    </>
  );
}

// ---------- forms ----------
export type Field = { name: string; label: string; type?: "text" | "area" | "number" | "select" | "switch" | "time" | "days" | "department" | "password" | "code" | "tags"; options?: string[] | { value: any; label: string }[]; required?: boolean; help?: string; initial?: any; min?: number; max?: number };
export const DAY_NAMES = t("day_names").split(",");
export const days = (v: string) => (v.split(",").length === 7 ? t("every_day") : v.split(",").map((d) => DAY_NAMES[+d]).join(" "));
export const useDepartments = () => {
  const list = useGet<Row[]>("/departments").data ?? [];
  return { list, name: (id?: number | null) => (id ? (list.find((d) => d.id === id)?.name ?? "?") : t("everyone")) };
};

export const DepartmentSelect = (p: { value?: number | null; onChange?: (v: number | null) => void; placeholder?: string; id?: string }) => {
  const { list } = useDepartments();
  return <Select id={p.id} allowClear value={p.value ?? undefined} onChange={(v) => p.onChange?.(v ?? null)} placeholder={p.placeholder ?? t("all_departments")} options={list.map((d) => ({ value: d.id, label: d.name }))} style={{ minWidth: 180 }} />;
};

const TimeField = ({ value, onChange, id }: { value?: string | null; onChange?: (v: string | null) => void; id?: string }) => (
  <TimePicker id={id} format="HH:mm" value={value ? dayjs(value, "HH:mm") : null} onChange={(v) => onChange?.(v ? v.format("HH:mm") : null)} needConfirm={false} />
);
const DaysField = ({ value, onChange }: { value?: string; onChange?: (v: string) => void }) => (
  <Checkbox.Group value={value ? value.split(",") : []} options={DAY_NAMES.map((d, i) => ({ value: String(i), label: d }))} onChange={(v) => onChange?.([...v].sort().join(","))} />
);

export function Fields({ fields }: { fields: Field[] }) {
  return fields.map((f) => {
    const input = {
      text: <Input />, password: <Input.Password autoComplete="new-password" />, area: <Input.TextArea rows={3} />, code: <Input.TextArea rows={10} spellCheck={false} style={{ fontFamily: "ui-monospace, Consolas, monospace" }} />,
      number: <InputNumber min={f.min} max={f.max} style={{ width: 160 }} />, switch: <Switch />, time: <TimeField />, days: <DaysField />, department: <DepartmentSelect />,
      tags: <Select mode="tags" tokenSeparators={[","]} options={f.options?.map((o) => (typeof o === "string" ? { value: o, label: o } : o))} />,
      select: <Select options={f.options?.map((o) => (typeof o === "string" ? { value: o, label: label(o) } : o))} />,
    }[f.type ?? "text"];
    return (
      <Form.Item key={f.name} name={f.name} label={f.label} extra={f.help} valuePropName={f.type === "switch" ? "checked" : "value"} rules={f.required ? [{ required: true, message: t("required") }] : undefined}>
        {input}
      </Form.Item>
    );
  });
}

/** null: closed. {}: new. A row: editing it. */
export function FormModal({ title, fields, row, onClose, onSave, okText }: { title: string; fields: Field[]; row: Row | null; onClose: () => void; onSave: (v: Row) => Promise<unknown>; okText?: string }) {
  const [form] = Form.useForm();
  const [busy, setBusy] = useState(false);
  const initial = row && Object.fromEntries(fields.map((f) => [f.name, row[f.name] ?? f.initial]));
  return (
    <Modal title={title} open={!!row} onCancel={onClose} okText={okText ?? t("save")} cancelText={t("cancel")} confirmLoading={busy} destroyOnHidden width={600}
      onOk={async () => {
        const v = await form.validateFields();
        setBusy(true);
        try {
          await onSave(v);
          onClose();
        } catch {
          // Already shown; the form stays open with what was typed.
        } finally {
          setBusy(false);
        }
      }}>
      {initial && <Form form={form} layout="vertical" initialValues={initial} preserve={false}><Fields fields={fields} /></Form>}
    </Modal>
  );
}

/** A list with add, edit and delete. */
export function Crud({ path, title, fields, columns, addText, extraActions }: { path: string; title: string; fields: Field[]; columns: TableProps<Row>["columns"]; addText?: string; extraActions?: (r: Row) => ReactNode }) {
  const { data, isLoading } = useGet<Row[]>(path);
  const act = useAct();
  const admin = useCan("admin");
  const [row, setRow] = useState<Row | null>(null);
  return (
    <>
      <Grid loading={isLoading} dataSource={data} extra={admin && <Button type="primary" icon={<PlusOutlined />} onClick={() => setRow({})}>{addText ?? t("add")}</Button>}
        columns={[...(columns ?? []), ...(admin || extraActions ? [{ key: "actions", align: "right" as const, render: (_: any, r: Row) => (
          <Space>
            {extraActions?.(r)}
            {admin && <Button size="small" icon={<EditOutlined />} aria-label={t("edit")} onClick={() => setRow(r)} />}
            {admin && <Popconfirm title={t("delete_this")} okText={t("delete")} cancelText={t("no")} okButtonProps={{ danger: true }} onConfirm={() => act.mutate({ path: `${path}/${r.id}`, method: "DELETE", ok: t("deleted") })}>
              <Button size="small" danger icon={<DeleteOutlined />} aria-label={t("delete")} />
            </Popconfirm>}
          </Space>) }] : [])]} />
      <FormModal title={title} fields={fields} row={row} onClose={() => setRow(null)} onSave={(v) => act.mutateAsync({ path: row?.id ? `${path}/${row.id}` : path, method: row?.id ? "PUT" : "POST", body: v })} />
    </>
  );
}

// ---------- charts ----------
export type Series = { key: string; label: string; color: string };
const axis = { stroke: "var(--grid)", tick: { fill: "var(--muted)", fontSize: 12 }, tickLine: false };

const Tip = ({ active, payload, label: at, series, format, labelFormat }: any) =>
  active && payload?.length ? (
    <div className="tip">
      <b>{labelFormat ? labelFormat(at) : at}</b>
      {series.map((s: Series) => {
        const v = payload[0].payload[s.key];
        return v == null ? null : <div key={s.key}><span><i style={{ display: "inline-block", width: 8, height: 8, borderRadius: 2, background: s.color, marginRight: 6 }} />{s.label}</span><span>{format(v)}</span></div>;
      })}
    </div>
  ) : null;

export const Legend = ({ series }: { series: Series[] }) => (series.length > 1 ? <div className="legend">{series.map((s) => <span key={s.key}><i style={{ background: s.color }} />{s.label}</span>)}</div> : null);

type ChartProps = { data: Row[]; x: string; series: Series[]; format: (n: number) => string; labelFormat?: (v: string) => string; max?: number; height?: number; unit?: (top: number) => number };

function axisTicks(data: Row[], series: Series[], unit: (top: number) => number, stacked: boolean) {
  const top = Math.max(0, ...data.map((r) => (stacked ? series.reduce((a, s) => a + (r[s.key] ?? 0), 0) : Math.max(...series.map((s) => r[s.key] ?? 0)))));
  return ticks(top, unit(top));
}

export const Lines = ({ data, x, series, format, labelFormat, max, height = 220, unit }: ChartProps) => {
  const marks = unit && axisTicks(data, series, unit, false);
  return <>
    <Legend series={series} />
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
        <CartesianGrid stroke="var(--grid)" vertical={false} />
        <XAxis dataKey={x} {...axis} tickFormatter={labelFormat} minTickGap={50} />
        <YAxis {...axis} axisLine={false} width={64} tickFormatter={format} ticks={marks} domain={[0, marks?.at(-1) ?? max ?? "auto"]} />
        <Tooltip content={<Tip series={series} format={format} labelFormat={labelFormat} />} cursor={{ stroke: "var(--muted)" }} isAnimationActive={false} />
        {series.map((s) => <Line key={s.key} dataKey={s.key} stroke={s.color} strokeWidth={2} dot={data.length === 1 ? { r: 4 } : false} activeDot={{ r: 4, stroke: "var(--surface)", strokeWidth: 2 }} isAnimationActive={false} />)}
      </LineChart>
    </ResponsiveContainer>
  </>;
};

export const Stacked = ({ data, x, series, format, labelFormat, height = 280, unit }: ChartProps) => {
  const marks = unit && axisTicks(data, series, unit, true);
  return <>
    <Legend series={series} />
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
        <CartesianGrid stroke="var(--grid)" vertical={false} />
        <XAxis dataKey={x} {...axis} tickFormatter={labelFormat} minTickGap={16} />
        <YAxis {...axis} axisLine={false} width={64} tickFormatter={format} ticks={marks} domain={[0, marks?.at(-1) ?? "auto"]} />
        <Tooltip content={<Tip series={series} format={format} labelFormat={labelFormat} />} cursor={{ fill: "var(--grid)", opacity: 0.4 }} isAnimationActive={false} />
        {/* The stroke in the surface colour is the 2px gap between segments. */}
        {series.map((s) => <Bar key={s.key} dataKey={s.key} stackId="a" fill={s.color} maxBarSize={24} stroke="var(--surface)" strokeWidth={1} isAnimationActive={false} />)}
      </BarChart>
    </ResponsiveContainer>
  </>;
};
