import { CloseCircleFilled, CodeSandboxOutlined, StopFilled, UsbFilled, WarningFilled } from "@ant-design/icons";
import { Alert, Button, Card, Empty, Skeleton } from "antd";
import dayjs from "dayjs";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { bytes, byteUnit, useGet, when, type Row } from "../lib";
import { page } from "../i18n";
import { Badge, Grid, Head, Lines, useCan, useRole } from "../ui";

const t = page("home");

function Stat({ name, value, note, to }: { name: string; value: ReactNode; note?: ReactNode; to: string }) {
  const link = useRole() !== "manager"; // that role cannot open the pages behind these numbers
  const card = <Card hoverable={link} size="small"><div className="stat-label">{name}</div><div className="stat-value">{value}</div><div className="stat-label">{note}</div></Card>;
  return link ? <Link to={to}>{card}</Link> : card;
}

export default function Home() {
  const { data: o } = useGet<Row>("/overview");
  const admin = useCan("admin");
  const manager = useRole() === "manager";
  if (!o) return <Skeleton active />;
  const crit = o.alerts.critical ?? 0;
  const alerts = Object.values(o.alerts).reduce((a: number, b) => a + (b as number), 0) as number;
  return (
    <>
      <Head title={t("overview")}>{!manager && <Link to="/lab"><Button type="primary" icon={<CodeSandboxOutlined />}>{t("open_the_3d_lab")}</Button></Link>}</Head>
      {admin && o.update?.update_available && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("version_is_available", { version: o.update.latest })} action={<Link to="/settings?tab=system"><Button size="small">{t("view")}</Button></Link>} />}
      {!o.devices && !manager && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("no_machines_yet")} description={t("install_the_agent_on_a_first")} action={<Link to="/devices?add=1"><Button type="primary">{t("add_machines")}</Button></Link>} />}
      <div className="stats">
        <Stat to="/devices" name={t("machines_online")} value={`${o.online} / ${o.devices}`} note={t("offline", { n: o.devices - o.online })} />
        <Stat to="/alerts" name={t("open_alerts")} value={alerts} note={crit ? <><CloseCircleFilled style={{ color: "var(--critical)" }} /> {crit} {t("critical")}</> : t("none_critical")} />
        <Stat to="/dlp?tab=network" name={t("cut_off_the_network")} value={o.isolated} note={o.isolated ? <><StopFilled style={{ color: "var(--critical)" }} /> {t("needs_a_look")}</> : t("none")} />
        <Stat to="/network" name={t("unknown_devices")} value={o.unknown_hosts} note={o.unknown_hosts ? <><WarningFilled style={{ color: "var(--warning)" }} /> {t("on_the_network_now")}</> : t("none")} />
        <Stat to="/dlp?tab=usb" name={t("usb_drives_blocked_24_h")} value={o.usb_blocked_24h} note={<><UsbFilled /> {t("not_registered")}</>} />
        <Stat to="/tickets" name={t("open_tickets")} value={o.tickets} note={o.tickets ? <><WarningFilled style={{ color: "var(--warning)" }} /> {t("waiting")}</> : t("none")} />
      </div>
      <div className="grid-2">
        <Card title={t("network_traffic_last_24_hours")}>
          {o.traffic.length ? <Lines data={o.traffic} x="at" format={bytes} unit={byteUnit} labelFormat={(v) => dayjs(v).format("HH:mm")} series={[{ key: "sent", label: t("sent"), color: "var(--s1)" }, { key: "recv", label: t("received"), color: "var(--s2)" }]} /> : <Empty />}
        </Card>
        <Card title={t("recent_alerts")} extra={!manager && <Link to="/alerts">{t("all")}</Link>}>
          <Grid search={false} size="small" pagination={false} showHeader={false} dataSource={o.recent_alerts} columns={[{ dataIndex: "severity", render: (v) => <Badge v={v} /> }, { dataIndex: "title" }, { dataIndex: "at", render: when }]} />
        </Card>
      </div>
    </>
  );
}
