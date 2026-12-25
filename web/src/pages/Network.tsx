import { ApiOutlined, RadarChartOutlined, SafetyOutlined } from "@ant-design/icons";
import { Alert, Badge as Dot, Button, Popconfirm, Select, Space, Tag } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { speed, useAct, useGet, when, type Row } from "../lib";
import { page } from "../i18n";
import { FormModal, Grid, Head, useCan } from "../ui";

const t = page("network");

const PORTS: Record<string, string> = { 22: "SSH", 53: "DNS", 80: "HTTP", 443: "HTTPS", 445: "SMB", 554: "RTSP", 631: "IPP", 3389: "RDP", 5000: "5000", 5900: "VNC", 8009: "Cast", 8291: "Winbox", 9100: "Print", 62078: "iOS" };
const KINDS = ["computer", "phone", "printer", "router", "camera", "nas", "tv"] as const;
type Kind = (typeof KINDS)[number];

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
  const can: string[] = data?.router_can ?? [];
  const router = can.includes("block"), limit = can.includes("limit");
  const rows = hosts.filter((h) => !show || (show === "online" ? h.online : show === "unknown" ? !h.trusted : show === "blocked" ? h.blocked : show === "agentless" ? !h.device_id : h.kind === show));
  return (
    <>
      <Head title={t("devices_on_the_network")} sub={data?.last_scan ? `${t("last_scan")} ${when(data.last_scan.at)} · ${data.last_scan.networks.join(", ")}` : t("not_scanned_yet")}>
        {operator && unknown > 0 && <Popconfirm title={t("trust_all", { n: unknown })} description={t("only_do_this_when_you_recognise")} onConfirm={() => act.mutate({ path: "/hosts/trust-all" })}><Button icon={<SafetyOutlined />}>{t("trust_all_2")}</Button></Popconfirm>}
        {operator && <Button type="primary" icon={<RadarChartOutlined />} loading={scan.isPending} onClick={() => scan.mutate({ path: "/hosts/scan", ok: (r) => t("scan_finished") + (r.reconnected?.length ? ` · ${t("machines_back", { n: r.reconnected.length, names: r.reconnected.join(", ") })}` : "") })}>{t("scan_now")}</Button>}
      </Head>
      {data && !can.length && <Alert type="info" showIcon icon={<ApiOutlined />} style={{ marginBottom: 16 }} title={t("no_router_connected")} description={t("connect_a_mikrotik_router_to_block")} action={admin && <Link to="/settings?tab=network"><Button size="small">{t("settings")}</Button></Link>} />}
      {can.length > 0 && !router && <Alert type="info" showIcon icon={<ApiOutlined />} style={{ marginBottom: 16 }} title={t("router_only_reads")} description={t("router_only_reads_help")} />}
      {can.length > 0 && data?.router?.error && <Alert type="error" showIcon style={{ marginBottom: 16 }} title={t("the_router_could_not_be_updated")} description={data.router.error} />}
      {data?.last_scan?.by_ip && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("mac_hidden")} description={t("mac_hidden_help")} />}
      <Grid loading={isLoading} dataSource={rows} extra={<Select allowClear placeholder={t("all")} style={{ width: 190 }} value={show} onChange={setShow} options={[{ value: "online", label: "Online" }, { value: "unknown", label: t("unknown") }, { value: "blocked", label: t("blocked") }, { value: "agentless", label: t("without_an_agent") }, ...KINDS.map((k) => ({ value: k, label: t(`kind_${k}`) }))]} />} columns={[
        { title: t("name"), dataIndex: "name", sorter: (a, b) => a.name.localeCompare(b.name), render: (v, h) => <Space>{h.device_id ? <Link to={`/devices/${h.device_id}`}>{h.device}</Link> : v}{h.blocked && <Tag color="red">{t("blocked")}</Tag>}{!h.trusted && !h.blocked && <Tag color="gold">{t("unknown")}</Tag>}</Space> },
        { title: t("kind"), dataIndex: "kind", render: (v: Kind) => (KINDS.includes(v) ? t(`kind_${v}`) : "–") },
        { title: "OS", dataIndex: "os", render: (v) => v || "–" },
        { title: t("status"), dataIndex: "online", render: (v) => <Dot status={v ? "success" : "default"} text={v ? "Online" : "Offline"} /> },
        { title: "IP", dataIndex: "ip", sorter: (a, b) => ipKey(a.ip).localeCompare(ipKey(b.ip)) },
        { title: "MAC", dataIndex: "mac", render: (v) => (v ? <code>{v}</code> : "–") },
        { title: t("maker"), dataIndex: "vendor", render: (v, h) => (h.random_mac ? t("random_mac_usually_a_phone") : v || "–") },
        { title: t("open_services"), dataIndex: "ports", render: (v) => (v ? <Space size={4} wrap>{v.split(",").map((p: string) => <Tag key={p} style={{ margin: 0 }}>{PORTS[p] ?? p}</Tag>)}</Space> : "–") },
        { title: "Agent", dataIndex: "device_id", render: (v) => (v ? <Tag color="green">{t("yes")}</Tag> : <Tag>{t("no_2")}</Tag>) },
        ...(limit ? [{ title: t("speed"), render: (_: any, h: Row) => `${speed(h.effective_down)} / ${speed(h.effective_up)}` }] : []),
        { title: t("first_seen"), dataIndex: "first_seen", render: when, sorter: (a, b) => a.first_seen.localeCompare(b.first_seen) },
        { title: t("last_seen"), dataIndex: "last_seen", render: when },
        ...(operator ? [{ key: "actions", align: "right" as const, fixed: "right" as const, render: (_: any, h: Row) => (
          <Space>
            <Button size="small" onClick={() => setEdit(h)}>{t("edit")}</Button>
            {h.blocked ? <Button size="small" type="primary" onClick={() => act.mutate({ path: `/hosts/${h.id}/unblock`, ok: t("unblocking") })}>{t("unblock")}</Button>
              : <Button size="small" danger disabled={!router || h.protected || !h.mac} title={h.protected ? t("the_crosslab_server_or_the_router") : undefined} onClick={() => setBlock(h)}>{t("block")}</Button>}
            {!h.online && !h.blocked && <Popconfirm title={t("remove_from_the_list")} onConfirm={() => act.mutate({ path: `/hosts/${h.id}`, method: "DELETE" })}><Button size="small">{t("forget")}</Button></Popconfirm>}
          </Space>) }] : []),
      ]} />
      <FormModal title={edit?.mac || edit?.ip || ""} row={edit} onClose={() => setEdit(null)} onSave={(v) => act.mutateAsync({ path: `/hosts/${edit!.id}`, method: "PUT", body: v })} fields={[
        { name: "label", label: t("name"), initial: "" }, { name: "trusted", label: t("this_is_a_known_device"), type: "switch" },
        ...(limit ? [{ name: "limit_down", label: t("download_limit_kbps"), type: "number" as const, min: 0, initial: 0, help: t("5000_5_mbps_0_the_departments") }, { name: "limit_up", label: t("upload_limit_kbps"), type: "number" as const, min: 0, initial: 0 }] : []),
      ]} />
      <FormModal title={t("block_internet_for", { name: block?.name ?? "" })} okText={t("block")} row={block ? {} : null} onClose={() => setBlock(null)} onSave={(v) => act.mutateAsync({ path: `/hosts/${block!.id}/block`, body: v, ok: t("blocking") })} fields={[{ name: "reason", label: t("reason"), required: true, help: t("the_router_drops_all_traffic_from") }]} />
    </>
  );
}
