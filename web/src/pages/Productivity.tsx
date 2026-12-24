import { Alert, Card, DatePicker, Empty, Progress, Segmented, Select, Space, Tabs } from "antd";
import dayjs from "dayjs";
import { useState } from "react";
import { Link } from "react-router-dom";
import { duration, timeUnit, useGet, when, type Row } from "../lib";
import { page } from "../i18n";
import { Badge, Crud, DepartmentSelect, Grid, Head, label, Stacked, useDepartments, useRole } from "../ui";

const t = page("productivity");

const SERIES = [
  { key: "productive", label: label("productive"), color: "var(--s1)" }, { key: "unproductive", label: label("unproductive"), color: "var(--s2)" },
  { key: "neutral", label: label("neutral"), color: "var(--s3)" }, { key: "idle", label: t("idle"), color: "var(--idle)" },
];

const Score = ({ v }: { v?: number | null }) => (v == null ? <>–</> : <Progress percent={v} size="small" status="normal" strokeColor="var(--s1)" style={{ width: 130, margin: 0 }} />);

function History({ enabled, machines, admin }: { enabled?: boolean; machines: Row[]; admin: boolean }) {
  const [dev, setDev] = useState<string>();
  const [day, setDay] = useState(dayjs());
  const { data, isLoading } = useGet<Row[]>(`/history?device_id=${dev}&day=${day.format("YYYY-MM-DD")}`, { enabled: !!dev, refetchInterval: false });
  return (
    <>
      {enabled === false && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("the_detailed_history_is_off")} description={admin ? <Link to="/settings?tab=monitoring">{t("switch_it_on_in_settings")}</Link> : t("an_admin_can_switch_it_on_in")} />}
      <p>{t("every_view_is_written_to_the_audit")}</p>
      <Space wrap style={{ marginBottom: 12 }}>
        <Select showSearch optionFilterProp="label" placeholder={t("choose_a_machine")} style={{ width: 260 }} value={dev} onChange={setDev} options={machines.map((d) => ({ value: d.id, label: d.user ? `${d.name} · ${d.user}` : d.name }))} />
        <DatePicker value={day} allowClear={false} format="DD/MM/YYYY" onChange={(v) => v && setDay(v)} />
      </Space>
      {!dev ? <Empty description={t("choose_a_machine_2")} /> : <Grid loading={isLoading} dataSource={data} columns={[
        { title: t("time"), dataIndex: "at", render: (v) => dayjs(v).format("HH:mm:ss") }, { title: t("length"), dataIndex: "seconds", sorter: (a, b) => a.seconds - b.seconds, render: (s) => (s < 60 ? `${s}s` : duration(s)) },
        { title: t("user"), dataIndex: "user" }, { title: t("app"), dataIndex: "app" }, { title: t("window_title"), dataIndex: "title", render: (v) => v || "–" }, { title: t("website"), render: (_, r) => <span style={{ wordBreak: "break-all" }}>{r.url || r.domain || "–"}</span> },
      ]} />}
    </>
  );
}

export default function Productivity() {
  const [range, setRange] = useState<[dayjs.Dayjs, dayjs.Dayjs]>([dayjs().subtract(6, "day"), dayjs()]);
  const [unit, setUnit] = useState("day");
  const [dept, setDept] = useState<number | null>(null);
  const [dev, setDev] = useState<string>();
  const [idleDay, setIdleDay] = useState(dayjs());
  const role = useRole();
  const manager = role === "manager";
  const all = useGet<Row[]>("/devices", { enabled: !manager }).data;
  const names = useGet<Row>("/history-machines", { enabled: manager || role === "admin" }).data;
  const devices: Row[] = (manager ? names?.machines : all) ?? [];
  const departments = useDepartments();
  const f = (d: dayjs.Dayjs) => d.format("YYYY-MM-DD");
  const { data, isLoading } = useGet<Row>(`/productivity?start=${f(range[0])}&end=${f(range[1])}${dept ? `&department_id=${dept}` : ""}${dev ? `&device_id=${dev}` : ""}`);
  const idle = useGet<Row[]>(`/idle-periods?day=${f(idleDay)}`);
  const months: Record<string, Row> = {};
  for (const d of data?.days ?? []) {
    const m = (months[d.day.slice(0, 7)] ??= { day: d.day.slice(0, 7), productive: 0, unproductive: 0, neutral: 0, idle: 0 });
    for (const s of SERIES) m[s.key] += d[s.key];
  }
  const rows: Row[] = unit === "day" ? (data?.days ?? []) : Object.values(months);
  const any = rows.some((r) => SERIES.some((s) => r[s.key]));
  const time = (key: string, title: string) => ({ title, dataIndex: key, sorter: (a: Row, b: Row) => a[key] - b[key], render: duration });
  return (
    <>
      <Head title={t("productivity_productivity")} sub={t("app_and_website_names_are_recorded")} />
      <Tabs items={[
        { key: "report", label: t("report"), children: (
          <>
            <Space wrap style={{ marginBottom: 16 }}>
              <DatePicker.RangePicker value={range} allowClear={false} format="DD/MM/YYYY" onChange={(v) => v?.[0] && v[1] && setRange([v[0], v[1]])} presets={[{ label: t("today"), value: [dayjs(), dayjs()] }, { label: t("7_days"), value: [dayjs().subtract(6, "day"), dayjs()] }, { label: t("this_month"), value: [dayjs().startOf("month"), dayjs()] }, { label: t("12_months"), value: [dayjs().subtract(11, "month").startOf("month"), dayjs()] }]} />
              <Segmented value={unit} onChange={setUnit} options={[{ value: "day", label: t("daily") }, { value: "month", label: t("monthly") }]} />
              <DepartmentSelect value={dept} onChange={setDept} />
              <Select allowClear showSearch optionFilterProp="label" placeholder={t("all_machines")} style={{ width: 200 }} value={dev} onChange={setDev} options={devices.map((d) => ({ value: d.id, label: d.name }))} />
            </Space>
            <Card style={{ marginBottom: 16 }} loading={isLoading}>{any ? <Stacked data={rows} x="day" series={SERIES} unit={timeUnit} format={(s) => (s >= 3600 ? `${+(s / 3600).toFixed(1)}${t("productivity_h")}` : `${Math.round(s / 60)}${t("m")}`)} labelFormat={(v) => dayjs(v).format(unit === "day" ? "DD/MM" : "MM/YYYY")} /> : <Empty description={t("no_data_for_this_period")} />}</Card>
            {data?.total.score != null && <Card size="small" style={{ marginBottom: 16 }}><Space size="large"><span className="stat-label">{t("productivity_score")}</span><Score v={data.total.score} /><span className="stat-label">{t("productive_share_of_productive")}</span></Space></Card>}
            <h3>{t("by_machine")}</h3>
            <Grid search={false} dataSource={data?.devices} columns={[{ title: t("machine"), dataIndex: "name", render: (v, r) => (manager ? v : <Link to={`/devices/${r.id}`}>{v}</Link>) }, { title: t("user"), dataIndex: "user" }, { title: t("department"), dataIndex: "department" }, ...SERIES.map((s) => time(s.key, s.label)), { title: t("score"), dataIndex: "score", sorter: (a, b) => (a.score ?? -1) - (b.score ?? -1), render: (v) => <Score v={v} /> }]} />
            <h3>{t("most_used")}</h3>
            <Grid search={false} rowKey={(r) => r.kind + r.name + r.category} dataSource={data?.top} columns={[{ title: t("name"), dataIndex: "name" }, { title: t("type"), dataIndex: "kind", render: (v) => <Badge v={v} /> }, { title: t("category"), dataIndex: "category", render: (v) => <Badge v={v} /> }, time("seconds", t("time_2"))]} />
          </>) },
        { key: "idle", label: t("idle_time"), children: <Grid loading={idle.isLoading} dataSource={idle.data} extra={<DatePicker value={idleDay} allowClear={false} format="DD/MM/YYYY" onChange={(v) => v && setIdleDay(v)} />} columns={[{ title: t("machine"), dataIndex: "device" }, { title: t("productivity_from"), dataIndex: "start", render: when }, time("seconds", t("length"))]} /> },
        ...(manager || role === "admin" ? [{ key: "history", label: t("detailed_history"), children: <History enabled={names?.enabled} machines={names?.machines ?? []} admin={role === "admin"} /> }] : []),
        ...(manager ? [] : [{ key: "cats", label: t("categories"), children: <Crud path="/category-rules" title={t("category")} columns={[{ title: t("type"), dataIndex: "kind", render: (v) => <Badge v={v} /> }, { title: t("name"), dataIndex: "pattern" }, { title: t("category"), dataIndex: "category", render: (v) => <Badge v={v} /> }, { title: t("department"), dataIndex: "department_id", render: departments.name }]}
          fields={[{ name: "kind", label: t("type"), type: "select", options: ["app", "domain"], initial: "domain" }, { name: "pattern", label: t("name"), required: true, help: "youtube.com · excel · pycharm*" }, { name: "category", label: t("category"), type: "select", options: ["productive", "neutral", "unproductive"], initial: "productive" }, { name: "department_id", label: t("department"), type: "department" }]} /> }]),
      ]} />
    </>
  );
}
