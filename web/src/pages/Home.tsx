import { CloseCircleFilled, CodeSandboxOutlined, StopFilled, UsbFilled, WarningFilled } from "@ant-design/icons";
import { Alert, Button, Card, Empty, Skeleton } from "antd";
import dayjs from "dayjs";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { bytes, byteUnit, t, useGet, when, type Row } from "../lib";
import { Badge, Grid, Head, Lines, useCan, useRole } from "../ui";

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
      <Head title={t("ទិដ្ឋភាពរួម", "Overview")}>{!manager && <Link to="/lab"><Button type="primary" icon={<CodeSandboxOutlined />}>{t("បើក Lab 3D", "Open the 3D lab")}</Button></Link>}</Head>
      {admin && o.update?.update_available && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t(`មានកំណែថ្មី ${o.update.latest}`, `Version ${o.update.latest} is available`)} action={<Link to="/settings?tab=system"><Button size="small">{t("មើល", "View")}</Button></Link>} />}
      {!o.devices && !manager && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("មិនទាន់មានម៉ាស៊ីនទេ", "No machines yet")} description={t("ដំឡើង Agent លើកុំព្យូទ័រដំបូង រួចវានឹងបង្ហាញនៅទីនេះ។", "Install the agent on a first computer and it shows up here.")} action={<Link to="/devices?add=1"><Button type="primary">{t("បន្ថែមម៉ាស៊ីន", "Add machines")}</Button></Link>} />}
      <div className="stats">
        <Stat to="/devices" name={t("ម៉ាស៊ីន Online", "Machines online")} value={`${o.online} / ${o.devices}`} note={t(`${o.devices - o.online} Offline`, `${o.devices - o.online} offline`)} />
        <Stat to="/alerts" name={t("ការជូនដំណឹងដែលបើក", "Open alerts")} value={alerts} note={crit ? <><CloseCircleFilled style={{ color: "var(--critical)" }} /> {crit} {t("ធ្ងន់ធ្ងរ", "critical")}</> : t("គ្មានធ្ងន់ធ្ងរ", "None critical")} />
        <Stat to="/dlp?tab=network" name={t("ផ្តាច់ពីបណ្តាញ", "Cut off the network")} value={o.isolated} note={o.isolated ? <><StopFilled style={{ color: "var(--critical)" }} /> {t("ត្រូវពិនិត្យ", "Needs a look")}</> : t("គ្មាន", "None")} />
        <Stat to="/network" name={t("ឧបករណ៍មិនស្គាល់", "Unknown devices")} value={o.unknown_hosts} note={o.unknown_hosts ? <><WarningFilled style={{ color: "var(--warning)" }} /> {t("ក្នុងបណ្តាញឥឡូវនេះ", "On the network now")}</> : t("គ្មាន", "None")} />
        <Stat to="/dlp?tab=usb" name={t("USB ត្រូវបានបិទ (២៤ ម៉ោង)", "USB drives blocked (24 h)")} value={o.usb_blocked_24h} note={<><UsbFilled /> {t("មិនបានចុះបញ្ជី", "Not registered")}</>} />
        <Stat to="/tickets" name={t("សំណើជំនួយ", "Open tickets")} value={o.tickets} note={o.tickets ? <><WarningFilled style={{ color: "var(--warning)" }} /> {t("រង់ចាំ", "Waiting")}</> : t("គ្មាន", "None")} />
      </div>
      <div className="grid-2">
        <Card title={t("ចរាចរណ៍បណ្តាញ ២៤ ម៉ោង", "Network traffic, last 24 hours")}>
          {o.traffic.length ? <Lines data={o.traffic} x="at" format={bytes} unit={byteUnit} labelFormat={(v) => dayjs(v).format("HH:mm")} series={[{ key: "sent", label: t("បញ្ជូនចេញ", "Sent"), color: "var(--s1)" }, { key: "recv", label: t("ទទួល", "Received"), color: "var(--s2)" }]} /> : <Empty />}
        </Card>
        <Card title={t("ការជូនដំណឹងថ្មីៗ", "Recent alerts")} extra={!manager && <Link to="/alerts">{t("ទាំងអស់", "All")}</Link>}>
          <Grid search={false} size="small" pagination={false} showHeader={false} dataSource={o.recent_alerts} columns={[{ dataIndex: "severity", render: (v) => <Badge v={v} /> }, { dataIndex: "title" }, { dataIndex: "at", render: when }]} />
        </Card>
      </div>
    </>
  );
}
