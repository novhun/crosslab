import { Alert, Card, DatePicker, Empty, Progress, Segmented, Select, Space, Tabs } from "antd";
import dayjs from "dayjs";
import { useState } from "react";
import { Link } from "react-router-dom";
import { duration, t, timeUnit, useGet, when, type Row } from "../lib";
import { Badge, Crud, DepartmentSelect, Grid, Head, label, Stacked, useDepartments, useRole } from "../ui";

const SERIES = [
  { key: "productive", label: label("productive"), color: "var(--s1)" }, { key: "unproductive", label: label("unproductive"), color: "var(--s2)" },
  { key: "neutral", label: label("neutral"), color: "var(--s3)" }, { key: "idle", label: t("ទំនេរ", "Idle"), color: "var(--idle)" },
];

const Score = ({ v }: { v?: number | null }) => (v == null ? <>–</> : <Progress percent={v} size="small" status="normal" strokeColor="var(--s1)" style={{ width: 130, margin: 0 }} />);

function History({ enabled, machines, admin }: { enabled?: boolean; machines: Row[]; admin: boolean }) {
  const [dev, setDev] = useState<string>();
  const [day, setDay] = useState(dayjs());
  const { data, isLoading } = useGet<Row[]>(`/history?device_id=${dev}&day=${day.format("YYYY-MM-DD")}`, { enabled: !!dev, refetchInterval: false });
  return (
    <>
      {enabled === false && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("ប្រវត្តិលម្អិតត្រូវបានបិទ", "The detailed history is off")} description={admin ? <Link to="/settings?tab=monitoring">{t("បើកក្នុងការកំណត់", "Switch it on in Settings")}</Link> : t("Admin អាចបើកវាក្នុងការកំណត់។", "An admin can switch it on in Settings.")} />}
      <p>{t("ការមើលនីមួយៗត្រូវបានកត់ត្រាក្នុងសវនកម្ម។", "Every view is written to the audit log.")}</p>
      <Space wrap style={{ marginBottom: 12 }}>
        <Select showSearch optionFilterProp="label" placeholder={t("ជ្រើសម៉ាស៊ីន", "Choose a machine")} style={{ width: 260 }} value={dev} onChange={setDev} options={machines.map((d) => ({ value: d.id, label: d.user ? `${d.name} · ${d.user}` : d.name }))} />
        <DatePicker value={day} allowClear={false} format="DD/MM/YYYY" onChange={(v) => v && setDay(v)} />
      </Space>
      {!dev ? <Empty description={t("ជ្រើសម៉ាស៊ីនមួយ", "Choose a machine")} /> : <Grid loading={isLoading} dataSource={data} columns={[
        { title: t("ម៉ោង", "Time"), dataIndex: "at", render: (v) => dayjs(v).format("HH:mm:ss") }, { title: t("រយៈពេល", "Length"), dataIndex: "seconds", sorter: (a, b) => a.seconds - b.seconds, render: (s) => (s < 60 ? `${s}s` : duration(s)) },
        { title: t("អ្នកប្រើ", "User"), dataIndex: "user" }, { title: t("កម្មវិធី", "App"), dataIndex: "app" }, { title: t("ចំណងជើង Window", "Window title"), dataIndex: "title", render: (v) => v || "–" }, { title: t("វេបសាយ", "Website"), render: (_, r) => <span style={{ wordBreak: "break-all" }}>{r.url || r.domain || "–"}</span> },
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
      <Head title={t("ផលិតភាពការងារ", "Productivity")} sub={t("កត់ត្រាឈ្មោះកម្មវិធី និងវេបសាយ។ អ្វីដែលវាយមិនត្រូវបានកត់ត្រាជាដាច់ខាត", "App and website names are recorded; typing never is")} />
      <Tabs items={[
        { key: "report", label: t("របាយការណ៍", "Report"), children: (
          <>
            <Space wrap style={{ marginBottom: 16 }}>
              <DatePicker.RangePicker value={range} allowClear={false} format="DD/MM/YYYY" onChange={(v) => v?.[0] && v[1] && setRange([v[0], v[1]])} presets={[{ label: t("ថ្ងៃនេះ", "Today"), value: [dayjs(), dayjs()] }, { label: t("៧ ថ្ងៃ", "7 days"), value: [dayjs().subtract(6, "day"), dayjs()] }, { label: t("ខែនេះ", "This month"), value: [dayjs().startOf("month"), dayjs()] }, { label: t("១២ ខែ", "12 months"), value: [dayjs().subtract(11, "month").startOf("month"), dayjs()] }]} />
              <Segmented value={unit} onChange={setUnit} options={[{ value: "day", label: t("ប្រចាំថ្ងៃ", "Daily") }, { value: "month", label: t("ប្រចាំខែ", "Monthly") }]} />
              <DepartmentSelect value={dept} onChange={setDept} />
              <Select allowClear showSearch optionFilterProp="label" placeholder={t("គ្រប់ម៉ាស៊ីន", "All machines")} style={{ width: 200 }} value={dev} onChange={setDev} options={devices.map((d) => ({ value: d.id, label: d.name }))} />
            </Space>
            <Card style={{ marginBottom: 16 }} loading={isLoading}>{any ? <Stacked data={rows} x="day" series={SERIES} unit={timeUnit} format={(s) => (s >= 3600 ? `${+(s / 3600).toFixed(1)}${t(" ម៉ោង", "h")}` : `${Math.round(s / 60)}${t(" នាទី", "m")}`)} labelFormat={(v) => dayjs(v).format(unit === "day" ? "DD/MM" : "MM/YYYY")} /> : <Empty description={t("គ្មានទិន្នន័យក្នុងចន្លោះនេះ", "No data for this period")} />}</Card>
            {data?.total.score != null && <Card size="small" style={{ marginBottom: 16 }}><Space size="large"><span className="stat-label">{t("ពិន្ទុផលិតភាព", "Productivity score")}</span><Score v={data.total.score} /><span className="stat-label">{t("ភាគរយនៃពេលមានផលិតភាព ធៀបនឹងពេលគ្មានផលិតភាព (មិនរាប់អព្យាក្រឹត និងទំនេរ)", "Productive share of productive plus unproductive time; neutral and idle time are left out")}</span></Space></Card>}
            <h3>{t("តាមម៉ាស៊ីន", "By machine")}</h3>
            <Grid search={false} dataSource={data?.devices} columns={[{ title: t("ម៉ាស៊ីន", "Machine"), dataIndex: "name", render: (v, r) => (manager ? v : <Link to={`/devices/${r.id}`}>{v}</Link>) }, { title: t("អ្នកប្រើ", "User"), dataIndex: "user" }, { title: t("ផ្នែក", "Department"), dataIndex: "department" }, ...SERIES.map((s) => time(s.key, s.label)), { title: t("ពិន្ទុ", "Score"), dataIndex: "score", sorter: (a, b) => (a.score ?? -1) - (b.score ?? -1), render: (v) => <Score v={v} /> }]} />
            <h3>{t("ប្រើច្រើនជាងគេ", "Most used")}</h3>
            <Grid search={false} rowKey={(r) => r.kind + r.name + r.category} dataSource={data?.top} columns={[{ title: t("ឈ្មោះ", "Name"), dataIndex: "name" }, { title: t("ប្រភេទ", "Type"), dataIndex: "kind", render: (v) => <Badge v={v} /> }, { title: t("ក្រុម", "Category"), dataIndex: "category", render: (v) => <Badge v={v} /> }, time("seconds", t("រយៈពេល", "Time"))]} />
          </>) },
        { key: "idle", label: t("ពេលទំនេរ", "Idle time"), children: <Grid loading={idle.isLoading} dataSource={idle.data} extra={<DatePicker value={idleDay} allowClear={false} format="DD/MM/YYYY" onChange={(v) => v && setIdleDay(v)} />} columns={[{ title: t("ម៉ាស៊ីន", "Machine"), dataIndex: "device" }, { title: t("ចាប់ពី", "From"), dataIndex: "start", render: when }, time("seconds", t("រយៈពេល", "Length"))]} /> },
        ...(manager || role === "admin" ? [{ key: "history", label: t("ប្រវត្តិលម្អិត", "Detailed history"), children: <History enabled={names?.enabled} machines={names?.machines ?? []} admin={role === "admin"} /> }] : []),
        ...(manager ? [] : [{ key: "cats", label: t("ក្រុមកម្មវិធី និងវេបសាយ", "Categories"), children: <Crud path="/category-rules" title={t("ក្រុម", "Category")} columns={[{ title: t("ប្រភេទ", "Type"), dataIndex: "kind", render: (v) => <Badge v={v} /> }, { title: t("ឈ្មោះ", "Name"), dataIndex: "pattern" }, { title: t("ក្រុម", "Category"), dataIndex: "category", render: (v) => <Badge v={v} /> }, { title: t("ផ្នែក", "Department"), dataIndex: "department_id", render: departments.name }]}
          fields={[{ name: "kind", label: t("ប្រភេទ", "Type"), type: "select", options: ["app", "domain"], initial: "domain" }, { name: "pattern", label: t("ឈ្មោះ", "Name"), required: true, help: "youtube.com · excel · pycharm*" }, { name: "category", label: t("ក្រុម", "Category"), type: "select", options: ["productive", "neutral", "unproductive"], initial: "productive" }, { name: "department_id", label: t("ផ្នែក", "Department"), type: "department" }]} /> }]),
      ]} />
    </>
  );
}
