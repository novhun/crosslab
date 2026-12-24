import { DeleteOutlined, EditOutlined, PlusOutlined, SearchOutlined } from "@ant-design/icons";
import { Button, Checkbox, Form, Input, InputNumber, Modal, Popconfirm, Select, Space, Switch, Table, Tag, TimePicker, type TableProps } from "antd";
import dayjs from "dayjs";
import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { RANK, t, ticks, useAct, useGet, type Row } from "./lib";

export const UserContext = createContext<Row>({});
export const useRole = (): string => useContext(UserContext).role;
export const useCan = (role: string) => RANK[useContext(UserContext).role] >= RANK[role];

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
const LABELS: Record<string, [string, string, string]> = {
  critical: ["red", "ធ្ងន់ធ្ងរ", "Critical"], warning: ["gold", "ប្រុងប្រយ័ត្ន", "Warning"], info: ["blue", "ព័ត៌មាន", "Info"],
  open: ["red", "បើក", "Open"], ack: ["blue", "បានទទួលដឹង", "Acknowledged"], resolved: ["green", "ដោះស្រាយរួច", "Resolved"],
  in_progress: ["blue", "កំពុងដោះស្រាយ", "In progress"], closed: ["green", "បិទ", "Closed"],
  queued: ["default", "រង់ចាំ", "Queued"], running: ["processing", "កំពុងដំណើរការ", "Running"], success: ["green", "ជោគជ័យ", "Success"], failed: ["red", "បរាជ័យ", "Failed"],
  expired: ["default", "ផុតកំណត់", "Expired"], canceled: ["default", "បោះបង់", "Canceled"],
  allowed: ["green", "អនុញ្ញាត", "Allowed"], allow: ["green", "អនុញ្ញាត", "Allow"], blocked: ["red", "ហាមឃាត់", "Blocked"], block: ["red", "ហាមឃាត់", "Block"],
  block_failed: ["volcano", "បិទមិនបាន", "Could not block"], removed: ["default", "ដកចេញ", "Removed"], added: ["blue", "បន្ថែម", "Added"], changed: ["gold", "ផ្លាស់ប្តូរ", "Changed"],
  productive: ["blue", "មានផលិតភាព", "Productive"], unproductive: ["orange", "គ្មានផលិតភាព", "Unproductive"], neutral: ["cyan", "អព្យាក្រឹត", "Neutral"],
  high: ["red", "បន្ទាន់", "Urgent"], normal: ["default", "ធម្មតា", "Normal"], low: ["default", "មិនប្រញាប់", "Low"],
  app: ["default", "កម្មវិធី", "App"], domain: ["default", "វេបសាយ", "Website"], usb: ["default", "USB", "USB"], cloud: ["default", "Cloud", "Cloud"],
  clipboard: ["default", "Clipboard", "Clipboard"], manager: ["geekblue", "HR / អ្នកគ្រប់គ្រងផ្នែក", "HR / Manager"],
  admin: ["purple", "អ្នកគ្រប់គ្រង", "Admin"], operator: ["blue", "បុគ្គលិក IT", "Operator"], auditor: ["cyan", "សវនករ", "Auditor"], viewer: ["default", "អ្នកមើល", "Viewer"],
  hardware_change: ["default", "គ្រឿងបន្លាស់", "Hardware"], unauthorized_software: ["default", "កម្មវិធីក្រៅ", "Software"], disk_full: ["default", "Disk ជិតពេញ", "Disk space"],
  disk_forecast: ["default", "ព្យាករ Disk", "Disk forecast"], cpu_hot: ["default", "CPU ក្តៅ", "CPU heat"], battery_worn: ["default", "ថ្មទ្រុឌទ្រោម", "Battery"],
  network_anomaly: ["default", "បណ្តាញខុសប្រក្រតី", "Network anomaly"], usb_blocked: ["default", "USB", "USB"], agent_tamper: ["default", "រំខាន Agent", "Tampering"],
  app_blocked: ["default", "បិទកម្មវិធី", "App closed"], ticket: ["default", "សំណើជំនួយ", "Ticket"], login_lockout: ["default", "ចាក់សោគណនី", "Lockout"], offline: ["default", "Offline", "Offline"],
  rogue_device: ["default", "ឧបករណ៍មិនស្គាល់", "Unknown device"], network_attack: ["default", "ការវាយប្រហារបណ្តាញ", "Network attack"], router_error: ["default", "Router", "Router"],
  daily: ["default", "ប្រចាំថ្ងៃ", "Daily"], weekly: ["default", "ប្រចាំសប្ដាហ៍", "Weekly"], monthly: ["default", "ប្រចាំខែ", "Monthly"], custom: ["default", "តាមតម្រូវការ", "On request"],
  license_overuse: ["default", "License លើស", "License"], license_expiry: ["default", "License ផុតកំណត់", "License"], update_available: ["default", "កំណែថ្មី", "Update"],
};
export const label = (v: string) => (LABELS[v] ? t(LABELS[v][1], LABELS[v][2]) : v);
export const Badge = ({ v }: { v?: string | null }) => (v ? <Tag color={LABELS[v]?.[0]}>{label(v)}</Tag> : null);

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
          {search && <Input allowClear prefix={<SearchOutlined />} placeholder={t("ស្វែងរក", "Search")} aria-label={t("ស្វែងរក", "Search")} value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 240 }} />}
          {extra}
        </Space>
      )}
      <Table<T> rowKey="id" size="middle" scroll={{ x: "max-content" }} pagination={{ defaultPageSize: 20, hideOnSinglePage: true }} {...p} dataSource={rows} />
    </>
  );
}

// ---------- forms ----------
export type Field = { name: string; label: string; type?: "text" | "area" | "number" | "select" | "switch" | "time" | "days" | "department" | "password" | "code"; options?: string[] | { value: any; label: string }[]; required?: boolean; help?: string; initial?: any; min?: number; max?: number };
export const DAY_NAMES = lang7();
function lang7() {
  return t("ចន្ទ,អង្គារ,ពុធ,ព្រហ,សុក្រ,សៅរ៍,អាទិត្យ", "Mon,Tue,Wed,Thu,Fri,Sat,Sun").split(",");
}
export const days = (v: string) => (v.split(",").length === 7 ? t("រាល់ថ្ងៃ", "Every day") : v.split(",").map((d) => DAY_NAMES[+d]).join(" "));
export const useDepartments = () => {
  const list = useGet<Row[]>("/departments").data ?? [];
  return { list, name: (id?: number | null) => (id ? (list.find((d) => d.id === id)?.name ?? "?") : t("ទាំងអស់", "Everyone")) };
};

export const DepartmentSelect = (p: { value?: number | null; onChange?: (v: number | null) => void; placeholder?: string; id?: string }) => {
  const { list } = useDepartments();
  return <Select id={p.id} allowClear value={p.value ?? undefined} onChange={(v) => p.onChange?.(v ?? null)} placeholder={p.placeholder ?? t("គ្រប់ផ្នែក", "All departments")} options={list.map((d) => ({ value: d.id, label: d.name }))} style={{ minWidth: 180 }} />;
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
      select: <Select options={f.options?.map((o) => (typeof o === "string" ? { value: o, label: label(o) } : o))} />,
    }[f.type ?? "text"];
    return (
      <Form.Item key={f.name} name={f.name} label={f.label} extra={f.help} valuePropName={f.type === "switch" ? "checked" : "value"} rules={f.required ? [{ required: true, message: t("ត្រូវបំពេញ", "Required") }] : undefined}>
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
    <Modal title={title} open={!!row} onCancel={onClose} okText={okText ?? t("រក្សាទុក", "Save")} cancelText={t("បោះបង់", "Cancel")} confirmLoading={busy} destroyOnHidden width={600}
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
      <Grid loading={isLoading} dataSource={data} extra={admin && <Button type="primary" icon={<PlusOutlined />} onClick={() => setRow({})}>{addText ?? t("បន្ថែម", "Add")}</Button>}
        columns={[...(columns ?? []), ...(admin || extraActions ? [{ key: "actions", align: "right" as const, render: (_: any, r: Row) => (
          <Space>
            {extraActions?.(r)}
            {admin && <Button size="small" icon={<EditOutlined />} aria-label={t("កែ", "Edit")} onClick={() => setRow(r)} />}
            {admin && <Popconfirm title={t("លុបមែនទេ?", "Delete this?")} okText={t("លុប", "Delete")} cancelText={t("ទេ", "No")} okButtonProps={{ danger: true }} onConfirm={() => act.mutate({ path: `${path}/${r.id}`, method: "DELETE", ok: t("បានលុប", "Deleted") })}>
              <Button size="small" danger icon={<DeleteOutlined />} aria-label={t("លុប", "Delete")} />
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
