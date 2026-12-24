import { ApiOutlined, RadarChartOutlined, SafetyOutlined } from "@ant-design/icons";
import { Alert, Badge as Dot, Button, Popconfirm, Select, Space, Tag } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { speed, t, useAct, useGet, when, type Row } from "../lib";
import { FormModal, Grid, Head, useCan } from "../ui";

const ipKey = (ip: string) => ip.split(".").map((n) => n.padStart(3, "0")).join(".");

export default function Network() {
  const { data, isLoading } = useGet<Row>("/hosts");
  const [edit, setEdit] = useState<Row | null>(null);
  const [block, setBlock] = useState<Row | null>(null);
  const [show, setShow] = useState<string>();
  const act = useAct();
  const scan = useAct();
  const operator = useCan("operator");
  const admin = useCan("admin");
  const hosts: Row[] = data?.hosts ?? [];
  const unknown = hosts.filter((h) => !h.trusted && !h.blocked).length;
  const router = data?.router_enabled;
  const rows = hosts.filter((h) => !show || (show === "online" ? h.online : show === "unknown" ? !h.trusted : show === "blocked" ? h.blocked : !h.device_id));
  return (
    <>
      <Head title={t("ឧបករណ៍ក្នុងបណ្តាញ", "Devices on the network")} sub={data?.last_scan ? `${t("ស្កេនចុងក្រោយ", "Last scan")} ${when(data.last_scan.at)} · ${data.last_scan.networks.join(", ")}` : t("មិនទាន់បានស្កេន", "Not scanned yet")}>
        {operator && unknown > 0 && <Popconfirm title={t(`ទទួលស្គាល់ទាំង ${unknown}?`, `Trust all ${unknown}?`)} description={t("ធ្វើបែបនេះតែពេលអ្នកស្គាល់ឧបករណ៍ទាំងអស់ក្នុងបញ្ជី។", "Only do this when you recognise everything on the list.")} onConfirm={() => act.mutate({ path: "/hosts/trust-all" })}><Button icon={<SafetyOutlined />}>{t("ទទួលស្គាល់ទាំងអស់", "Trust all")}</Button></Popconfirm>}
        {operator && <Button type="primary" icon={<RadarChartOutlined />} loading={scan.isPending} onClick={() => scan.mutate({ path: "/hosts/scan", ok: t("ស្កេនរួចហើយ", "Scan finished") })}>{t("ស្កេនឥឡូវនេះ", "Scan now")}</Button>}
      </Head>
      {data && !router && <Alert type="info" showIcon icon={<ApiOutlined />} style={{ marginBottom: 16 }} title={t("មិនទាន់ភ្ជាប់ Router", "No router connected")} description={t("ភ្ជាប់ MikroTik ដើម្បីបិទអ៊ីនធឺណិត និងកំណត់ល្បឿនឧបករណ៍ដែលគ្មាន Agent។", "Connect a MikroTik router to block internet access and limit speed for devices without an agent.")} action={admin && <Link to="/settings?tab=network"><Button size="small">{t("ការកំណត់", "Settings")}</Button></Link>} />}
      {router && data?.router?.error && <Alert type="error" showIcon style={{ marginBottom: 16 }} title={t("មិនអាច Update Router", "The router could not be updated")} description={data.router.error} />}
      <Grid loading={isLoading} dataSource={rows} extra={<Select allowClear placeholder={t("ទាំងអស់", "All")} style={{ width: 190 }} value={show} onChange={setShow} options={[{ value: "online", label: "Online" }, { value: "unknown", label: t("មិនស្គាល់", "Unknown") }, { value: "blocked", label: t("បានបិទ", "Blocked") }, { value: "agentless", label: t("គ្មាន Agent", "Without an agent") }]} />} columns={[
        { title: t("ឈ្មោះ", "Name"), dataIndex: "name", sorter: (a, b) => a.name.localeCompare(b.name), render: (v, h) => <Space>{h.device_id ? <Link to={`/devices/${h.device_id}`}>{h.device}</Link> : v}{h.blocked && <Tag color="red">{t("បានបិទ", "Blocked")}</Tag>}{!h.trusted && !h.blocked && <Tag color="gold">{t("មិនស្គាល់", "Unknown")}</Tag>}</Space> },
        { title: t("ស្ថានភាព", "Status"), dataIndex: "online", render: (v) => <Dot status={v ? "success" : "default"} text={v ? "Online" : "Offline"} /> },
        { title: "IP", dataIndex: "ip", sorter: (a, b) => ipKey(a.ip).localeCompare(ipKey(b.ip)) },
        { title: "MAC", dataIndex: "mac", render: (v) => <code>{v}</code> },
        { title: t("ក្រុមហ៊ុនផលិត", "Maker"), dataIndex: "vendor", render: (v, h) => (h.random_mac ? t("MAC ចៃដន្យ (ជាទូទៅទូរសព្ទ)", "Random MAC (usually a phone)") : v || "–") },
        { title: "Agent", dataIndex: "device_id", render: (v) => (v ? <Tag color="green">{t("មាន", "Yes")}</Tag> : <Tag>{t("គ្មាន", "No")}</Tag>) },
        ...(router ? [{ title: t("ល្បឿន ↓ / ↑", "Speed ↓ / ↑"), render: (_: any, h: Row) => `${speed(h.effective_down)} / ${speed(h.effective_up)}` }] : []),
        { title: t("ឃើញដំបូង", "First seen"), dataIndex: "first_seen", render: when, sorter: (a, b) => a.first_seen.localeCompare(b.first_seen) },
        { title: t("ឃើញចុងក្រោយ", "Last seen"), dataIndex: "last_seen", render: when },
        ...(operator ? [{ key: "actions", align: "right" as const, fixed: "right" as const, render: (_: any, h: Row) => (
          <Space>
            <Button size="small" onClick={() => setEdit(h)}>{t("កែ", "Edit")}</Button>
            {h.blocked ? <Button size="small" type="primary" onClick={() => act.mutate({ path: `/hosts/${h.id}/unblock`, ok: t("កំពុងបើកវិញ", "Unblocking") })}>{t("បើកវិញ", "Unblock")}</Button>
              : <Button size="small" danger disabled={!router || h.protected} title={h.protected ? t("Server CrossLab ឬ Router", "The CrossLab server or the router") : undefined} onClick={() => setBlock(h)}>{t("បិទ", "Block")}</Button>}
            {!h.online && !h.blocked && <Popconfirm title={t("យកចេញពីបញ្ជី?", "Remove from the list?")} onConfirm={() => act.mutate({ path: `/hosts/${h.id}`, method: "DELETE" })}><Button size="small">{t("យកចេញ", "Forget")}</Button></Popconfirm>}
          </Space>) }] : []),
      ]} />
      <FormModal title={edit?.mac ?? ""} row={edit} onClose={() => setEdit(null)} onSave={(v) => act.mutateAsync({ path: `/hosts/${edit!.id}`, method: "PUT", body: v })} fields={[
        { name: "label", label: t("ឈ្មោះ", "Name"), initial: "" }, { name: "trusted", label: t("ជាឧបករណ៍ដែលស្គាល់", "This is a known device"), type: "switch" },
        ...(router ? [{ name: "limit_down", label: t("ល្បឿន Download អតិបរមា (kbps)", "Download limit (kbps)"), type: "number" as const, min: 0, initial: 0, help: t("5000 = 5 Mbps · 0 = តាមផ្នែក ឬគ្មានកម្រិត", "5000 = 5 Mbps · 0 = the department's limit, or none") }, { name: "limit_up", label: t("ល្បឿន Upload អតិបរមា (kbps)", "Upload limit (kbps)"), type: "number" as const, min: 0, initial: 0 }] : []),
      ]} />
      <FormModal title={t(`បិទអ៊ីនធឺណិត ${block?.name ?? ""}`, `Block internet for ${block?.name ?? ""}`)} okText={t("បិទ", "Block")} row={block ? {} : null} onClose={() => setBlock(null)} onSave={(v) => act.mutateAsync({ path: `/hosts/${block!.id}/block`, body: v, ok: t("កំពុងបិទ", "Blocking") })} fields={[{ name: "reason", label: t("មូលហេតុ", "Reason"), required: true, help: t("Router នឹងទម្លាក់ចរាចរណ៍ទាំងអស់ពី MAC នេះ។", "The router drops all traffic from this MAC address.") }]} />
    </>
  );
}
