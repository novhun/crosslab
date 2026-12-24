import { Button, Popconfirm, Progress, Space, Tabs, Tag } from "antd";
import { Link, useSearchParams } from "react-router-dom";
import { bytes, t, useAct, useGet, when, type Row } from "../lib";
import { Badge, Crud, Grid, Head, useCan } from "../ui";

export default function Dlp() {
  const [params, setParams] = useSearchParams();
  const events = useGet<Row[]>("/usb-events");
  const files = useGet<Row[]>("/file-transfers");
  const net = useGet<Row[]>("/network");
  const act = useAct();
  const admin = useCan("admin");
  const operator = useCan("operator");
  const machine = { title: t("ម៉ាស៊ីន", "Machine"), render: (_: any, r: Row) => <Link to={`/devices/${r.device_id ?? r.id}`}>{r.device ?? r.name}</Link> };
  const at = { title: t("ពេលវេលា", "When"), dataIndex: "at", render: when };
  return (
    <>
      <Head title={t("ការពារទិន្នន័យ (DLP)", "Data protection (DLP)")} />
      <Tabs activeKey={params.get("tab") ?? "list"} onChange={(k) => setParams({ tab: k })} items={[
        { key: "list", label: t("USB ដែលបានចុះបញ្ជី", "Registered USB drives"), children: <><p>{t("USB ណាដែលមិនមានក្នុងបញ្ជីនេះត្រូវបានបិទ។ ដោតវាម្តង រួចចុច «ចុះបញ្ជី» ក្នុងផ្ទាំងបន្ទាប់។", "Any USB drive not on this list is blocked. Plug it in once, then press Register on the next tab.")}</p><Crud path="/usb-devices" title="USB" columns={[
          { title: "Serial Number", dataIndex: "serial" }, { title: t("ឈ្មោះ", "Label"), dataIndex: "label" }, { title: t("អ្នកកាន់", "Owner"), dataIndex: "owner" }, { title: t("ស្ថានភាព", "Status"), dataIndex: "approved", render: (v) => <Badge v={v ? "allowed" : "blocked"} /> }, { title: t("ចុះបញ្ជី", "Registered"), dataIndex: "created_at", render: when },
        ]} fields={[{ name: "serial", label: "Serial Number", required: true }, { name: "label", label: t("ឈ្មោះ", "Label"), initial: "" }, { name: "owner", label: t("អ្នកកាន់", "Owner"), initial: "" }, { name: "approved", label: t("អនុញ្ញាត", "Allowed"), type: "switch", initial: true }]} /></> },
        { key: "usb", label: t("ប្រវត្តិ USB", "USB history"), children: <Grid loading={events.isLoading} dataSource={events.data} columns={[at, machine, { title: "USB", dataIndex: "name" }, { title: "Serial", dataIndex: "serial", render: (v) => v || t("គ្មាន", "none") }, { dataIndex: "action", render: (v) => <Badge v={v} /> },
          { render: (_, r) => admin && r.serial && r.approved == null && <Button size="small" onClick={() => act.mutate({ path: "/usb-devices", body: { serial: r.serial, label: r.name }, ok: t("បានចុះបញ្ជី", "Registered") })}>{t("ចុះបញ្ជី", "Register")}</Button> }]} /> },
        { key: "files", label: t("ឯកសារចេញក្រៅ", "Files & clipboard"), children: <Grid loading={files.isLoading} dataSource={files.data} columns={[at, machine, { dataIndex: "channel", render: (v) => <Badge v={v} /> }, { title: t("ឯកសារ", "File"), dataIndex: "filename" }, { title: t("ទំហំ", "Size"), dataIndex: "size", render: bytes, sorter: (a, b) => a.size - b.size }, { title: t("ទៅកាន់", "To"), dataIndex: "target" }]} /> },
        { key: "network", label: t("បណ្តាញខុសប្រក្រតី", "Network anomalies"), children: <><p>{t("ប្រៀបធៀប Upload ក្នុងមួយម៉ោងចុងក្រោយជាមួយទម្លាប់ធម្មតារបស់ម៉ាស៊ីននោះ។", "Compares uploads in the last hour with what is normal for that machine.")}</p><Grid loading={net.isLoading} dataSource={net.data} columns={[machine, { title: "IP", dataIndex: "ip" },
          { title: t("Upload ម៉ោងចុងក្រោយ", "Uploaded, last hour"), dataIndex: "last_gb", sorter: (a, b) => a.last_gb - b.last_gb, render: (v, r) => <Space><Progress size="small" style={{ width: 110, margin: 0 }} percent={Math.min(100, Math.round((100 * v) / r.limit_gb))} showInfo={false} status={r.anomaly ? "exception" : "normal"} />{v.toFixed(2)} GB</Space> },
          { title: t("កម្រិតកំណត់", "Limit"), dataIndex: "limit_gb", render: (v) => `${v.toFixed(2)} GB` }, { title: t("ធម្មតា", "Usual"), dataIndex: "mean_gb", render: (v) => `${v.toFixed(2)} GB/h` },
          { title: t("វាស់", "Measured"), dataIndex: "scapy", render: (v) => (v ? t("តែ Internet", "Internet only") : t("ចរាចរណ៍ទាំងអស់", "All traffic")) },
          { title: t("ស្ថានភាព", "Status"), render: (_, r) => (r.isolated ? <Tag color="red">{t("ផ្តាច់", "Isolated")}: {r.isolate_reason}</Tag> : r.anomaly ? <Tag color="gold">{t("ខុសប្រក្រតី", "Unusual")}</Tag> : <Tag color="green">{t("ធម្មតា", "Normal")}</Tag>) },
          { render: (_, r) => operator && r.isolated && <Popconfirm title={t("ភ្ជាប់បណ្តាញវិញ?", "Reconnect it?")} onConfirm={() => act.mutate({ path: `/devices/${r.id}/release` })}><Button size="small">{t("ភ្ជាប់វិញ", "Reconnect")}</Button></Popconfirm> }]} /></> },
      ]} />
    </>
  );
}
