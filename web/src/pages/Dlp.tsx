import { Button, Popconfirm, Progress, Space, Tabs, Tag } from "antd";
import { Link, useSearchParams } from "react-router-dom";
import { bytes, useAct, useGet, when, type Row } from "../lib";
import { page } from "../i18n";
import { Badge, Crud, Grid, Head, useCan } from "../ui";

const t = page("dlp");

export default function Dlp() {
  const [params, setParams] = useSearchParams();
  const events = useGet<Row[]>("/usb-events");
  const files = useGet<Row[]>("/file-transfers");
  const net = useGet<Row[]>("/network");
  const act = useAct();
  const admin = useCan("admin");
  const operator = useCan("operator");
  const machine = { title: t("machine"), render: (_: any, r: Row) => <Link to={`/devices/${r.device_id ?? r.id}`}>{r.device ?? r.name}</Link> };
  const at = { title: t("when"), dataIndex: "at", render: when };
  return (
    <>
      <Head title={t("data_protection_dlp")} />
      <Tabs activeKey={params.get("tab") ?? "list"} onChange={(k) => setParams({ tab: k })} items={[
        { key: "list", label: t("registered_usb_drives"), children: <><p>{t("any_usb_drive_not_on_this_list_is")}</p><Crud path="/usb-devices" title="USB" columns={[
          { title: "Serial Number", dataIndex: "serial" }, { title: t("label"), dataIndex: "label" }, { title: t("owner"), dataIndex: "owner" }, { title: t("status"), dataIndex: "approved", render: (v) => <Badge v={v ? "allowed" : "blocked"} /> }, { title: t("registered"), dataIndex: "created_at", render: when },
        ]} fields={[{ name: "serial", label: "Serial Number", required: true }, { name: "label", label: t("label"), initial: "" }, { name: "owner", label: t("owner"), initial: "" }, { name: "approved", label: t("allowed"), type: "switch", initial: true }]} /></> },
        { key: "usb", label: t("usb_history"), children: <Grid loading={events.isLoading} dataSource={events.data} columns={[at, machine, { title: "USB", dataIndex: "name" }, { title: "Serial", dataIndex: "serial", render: (v) => v || t("dlp_none") }, { dataIndex: "action", render: (v) => <Badge v={v} /> },
          { render: (_, r) => admin && r.serial && r.approved == null && <Button size="small" onClick={() => act.mutate({ path: "/usb-devices", body: { serial: r.serial, label: r.name }, ok: t("registered_2") })}>{t("register")}</Button> }]} /> },
        { key: "files", label: t("files_clipboard"), children: <Grid loading={files.isLoading} dataSource={files.data} columns={[at, machine, { dataIndex: "channel", render: (v) => <Badge v={v} /> }, { title: t("file"), dataIndex: "filename" }, { title: t("size"), dataIndex: "size", render: bytes, sorter: (a, b) => a.size - b.size }, { title: t("to"), dataIndex: "target" }]} /> },
        { key: "network", label: t("network_anomalies"), children: <><p>{t("compares_uploads_in_the_last_hour")}</p><Grid loading={net.isLoading} dataSource={net.data} columns={[machine, { title: "IP", dataIndex: "ip" },
          { title: t("uploaded_last_hour"), dataIndex: "last_gb", sorter: (a, b) => a.last_gb - b.last_gb, render: (v, r) => <Space><Progress size="small" style={{ width: 110, margin: 0 }} percent={Math.min(100, Math.round((100 * v) / r.limit_gb))} showInfo={false} status={r.anomaly ? "exception" : "normal"} />{v.toFixed(2)} GB</Space> },
          { title: t("limit"), dataIndex: "limit_gb", render: (v) => `${v.toFixed(2)} GB` }, { title: t("usual"), dataIndex: "mean_gb", render: (v) => `${v.toFixed(2)} GB/h` },
          { title: t("measured"), dataIndex: "scapy", render: (v) => (v ? t("internet_only") : t("all_traffic")) },
          { title: t("status"), render: (_, r) => (r.isolated ? <Tag color="red">{t("isolated")}: {r.isolate_reason}</Tag> : r.anomaly ? <Tag color="gold">{t("unusual")}</Tag> : <Tag color="green">{t("normal")}</Tag>) },
          { render: (_, r) => operator && r.isolated && <Popconfirm title={t("reconnect_it")} onConfirm={() => act.mutate({ path: `/devices/${r.id}/release` })}><Button size="small">{t("dlp_reconnect")}</Button></Popconfirm> }]} /></> },
      ]} />
    </>
  );
}
