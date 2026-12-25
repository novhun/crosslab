import { CameraOutlined, DisconnectOutlined, EditOutlined, LinkOutlined, ThunderboltOutlined, UserOutlined } from "@ant-design/icons";
import { Alert, App, Button, Card, Descriptions, Dropdown, Image, Segmented, Skeleton, Space, Tabs, Tag } from "antd";
import dayjs from "dayjs";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { bytes, byteUnit, duration, useAct, useGet, when, type Row } from "../lib";
import { AppName, Badge, FormModal, Grid, Head, Lines, OsLabel, useCan } from "../ui";
import { Online } from "./Devices";
import { RemoteButtons } from "./RemoteStart";
import { page } from "../i18n";
import { JobModal, Output } from "./Jobs";
import { People, SeatingModal } from "./Seating";

const t = page("device");

export function Shot({ id }: { id: number }) {
  // Loaded on click only: every view is written to the audit log.
  const [src, setSrc] = useState<string>();
  const { message } = App.useApp();
  useEffect(() => () => { if (src) URL.revokeObjectURL(src); }, [src]);
  return src ? <Image src={src} width={220} alt={t("device_screenshot")} /> : (
    <Button size="small" onClick={async () => {
      const r = await fetch(`/api/screenshots/${id}`);
      if (r.ok) setSrc(URL.createObjectURL(await r.blob()));
      else message.error((await r.json().catch(() => null))?.detail ?? `HTTP ${r.status}`);
    }}>{t("view")}</Button>
  );
}

export default function Device() {
  const { id } = useParams();
  const go = useNavigate();
  const act = useAct();
  const { modal } = App.useApp();
  const { data: d, error } = useGet<Row>(`/devices/${id}`);
    const [hours, setHours] = useState(24);
  const { data: metrics } = useGet<Row[]>(`/devices/${id}/metrics?hours=${hours}`);
  const [edit, setEdit] = useState(false);
  const [reason, setReason] = useState<"isolate" | "screenshot" | null>(null);
  const [job, setJob] = useState(false);
  const [seating, setSeating] = useState(false);
  const phone = d?.kind === "mobile";
  const operator = useCan("operator") && !phone;
  const admin = useCan("admin");
  if (error) return <Alert type="error" title={error.message} />;
  if (!d) return <Skeleton active />;
  const hw = d.hardware ?? {};
  const m = d.metrics ?? {};
  const tick = (v: string) => dayjs(v).format(hours > 48 ? "DD/MM" : "HH:mm");
  const ask = (title: string, content: string, fn: () => void) => modal.confirm({ title, content, okText: t("continue"), cancelText: t("cancel"), okButtonProps: { danger: true }, onOk: fn });
  return (
    <>
      <Head title={d.name} sub={undefined}>
        <OsLabel os={d.os} version={d.os_version} />
        <Tag>{d.ip}</Tag>
        {d.department && <Tag>{d.department}</Tag>}
        <Online d={d} />
        {operator && (d.isolated
          ? <Button type="primary" icon={<LinkOutlined />} onClick={() => act.mutate({ path: `/devices/${id}/release`, ok: t("reconnecting") })}>{t("reconnect")}</Button>
          : <Button danger icon={<DisconnectOutlined />} onClick={() => setReason("isolate")}>{t("cut_off_network")}</Button>)}
        <RemoteButtons device={d} />
        {operator && <Button icon={<CameraOutlined />} onClick={() => setReason("screenshot")}>{t("screenshot")}</Button>}
        {operator && <Button icon={<ThunderboltOutlined />} onClick={() => setJob(true)}>{t("run")}</Button>}
        {admin && !phone && <Button icon={<UserOutlined />} onClick={() => setSeating(true)}>{t("users_and_sign_in")}</Button>}
        {admin && <Dropdown.Button icon={undefined} onClick={() => setEdit(true)} menu={{ items: [
          { key: "revoke", danger: true, disabled: d.revoked, label: t("revoke_access"), onClick: () => ask(t("revoke_this_machine"), t("its_agent_can_no_longer_connect"), () => act.mutate({ path: `/devices/${id}/revoke` })) },
          { key: "delete", danger: true, label: t("delete_with_all_its_data"), onClick: () => ask(t("device_delete", { name: d.name }), t("all_its_history_and_screenshots"), () => act.mutate({ path: `/devices/${id}`, method: "DELETE" }, { onSuccess: () => go("/devices") })) },
        ] }}><EditOutlined /> {t("edit")}</Dropdown.Button>}
      </Head>
      {d.isolated && <Alert type="error" showIcon style={{ marginBottom: 16 }} title={t("this_machine_is_cut_off_the")} description={d.isolate_reason} />}
      {phone && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("this_is_a_phone_it_only_sends")} />}
      {!phone && !d.enforcing && <Alert type="warning" showIcon style={{ marginBottom: 16 }} title={t("this_agent_only_observes_it_does")} />}
      <Tabs items={[
        { key: "health", label: t("health"), children: (
          <>
            <Descriptions bordered size="small" column={{ xs: 1, md: 2, xl: 3 }} style={{ marginBottom: 16 }} items={[
              { label: "CPU", children: `${Math.round(m.cpu ?? 0)}%` }, { label: "RAM", children: `${Math.round(m.mem ?? 0)}%` },
              { label: t("cpu_temperature"), children: m.temp != null ? `${Math.round(m.temp)}°C` : t("not_readable") },
              { label: t("battery_health"), children: m.battery_health != null ? `${m.battery_health}% (${t("charge")} ${m.battery_pct}%)` : t("no_battery") },
              { label: t("uptime"), children: m.uptime ? duration(m.uptime) : "–" },
              { label: t("disk_full_in"), children: d.disk_days_left != null ? `${d.disk_days_left} ${t("days_forecast")}` : t("no_forecast_yet") },
              ...(m.disks ?? []).map((x: Row) => ({ label: `Disk ${x.mount}`, children: `${x.percent}% · ${t("free")} ${bytes(x.free)}` })),
            ]} />
            <Segmented value={hours} onChange={setHours} options={[{ value: 24, label: t("24_hours") }, { value: 168, label: t("7_days") }, { value: 720, label: t("30_days") }]} style={{ marginBottom: 16 }} />
            <div className="grid-2">
              <Card size="small" title={t("usage")}><Lines data={metrics ?? []} x="at" max={100} format={(v) => `${Math.round(v)}%`} labelFormat={tick} series={[{ key: "cpu", label: "CPU", color: "var(--s1)" }, { key: "mem", label: "RAM", color: "var(--s2)" }, { key: "disk", label: "Disk", color: "var(--s3)" }]} /></Card>
              <Card size="small" title={t("network")}><Lines data={metrics ?? []} x="at" format={bytes} unit={byteUnit} labelFormat={tick} series={[{ key: "sent", label: t("sent"), color: "var(--s1)" }, { key: "recv", label: t("received"), color: "var(--s2)" }]} /></Card>
            </div>
          </>) },
        { key: "hardware", label: t("hardware"), children: (
          <>
            <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} style={{ marginBottom: 16 }} items={[
              { label: t("model"), children: hw.model ?? "–" }, { label: "Serial Number", children: hw.serial ?? "–" }, { label: "CPU", children: `${hw.cpu ?? "–"} (${hw.cores ?? "?"} cores)` }, { label: "RAM", children: bytes(hw.ram_total) },
              { label: t("mainboard"), children: hw.board ?? "–" }, { label: "MAC", children: d.mac || "–" }, { label: "Agent", children: d.agent_version }, { label: t("enrolled"), children: when(d.enrolled_at) },
              { label: t("location"), children: d.location || "–" }, { label: t("user"), children: <People d={d} /> }, { label: t("notes"), children: d.notes || "–" },
            ]} />
            <Grid search={false} rowKey={(r) => `${r.kind}${r.serial}${r.slot}`} dataSource={[...(hw.disks ?? []).map((x: Row) => ({ ...x, kind: "Disk" })), ...(hw.ram_modules ?? []).map((x: Row) => ({ ...x, kind: `RAM ${x.slot ?? ""}` }))]} columns={[{ title: t("part"), dataIndex: "kind" }, { title: t("model"), dataIndex: "model" }, { title: t("size"), dataIndex: "size", render: bytes }, { title: "Serial", dataIndex: "serial", render: (v) => v ?? "–" }]} />
            <h3>{t("changes")}</h3>
            <Grid search={false} dataSource={d.hardware_changes} columns={[{ title: t("when"), dataIndex: "at", render: when }, { title: t("part"), dataIndex: "component" }, { dataIndex: "change", render: (v) => <Badge v={v} /> }, { title: t("before"), dataIndex: "old" }, { title: t("after"), dataIndex: "new" }]} />
          </>) },
        { key: "software", label: `${t("software")} (${d.software.length})`, children: <Grid dataSource={d.software} columns={[{ title: t("name"), dataIndex: "name", render: (v, r) => <Space><AppName name={v} icon={r.icon} />{r.unauthorized && <Tag color="red">{t("unauthorized")}: {r.unauthorized}</Tag>}</Space> }, { title: t("version"), dataIndex: "version" }, { title: t("publisher"), dataIndex: "publisher" }, { title: t("first_seen"), dataIndex: "first_seen", render: when }]} /> },
        { key: "dlp", label: t("usb_files"), children: (
          <>
            <Grid search={false} dataSource={d.usb_events} columns={[{ title: t("when"), dataIndex: "at", render: when }, { title: "USB", dataIndex: "name" }, { title: "Serial", dataIndex: "serial" }, { dataIndex: "action", render: (v) => <Badge v={v} /> }]} />
            <h3>{t("files_copied_out")}</h3>
            <Grid search={false} dataSource={d.file_transfers} columns={[{ title: t("when"), dataIndex: "at", render: when }, { dataIndex: "channel", render: (v) => <Badge v={v} /> }, { title: t("file"), dataIndex: "filename" }, { title: t("size"), dataIndex: "size", render: bytes }, { title: t("to"), dataIndex: "target" }]} />
          </>) },
        { key: "commands", label: t("commands"), children: <Grid search={false} dataSource={d.commands} expandable={{ expandedRowRender: (c) => <Output c={c} /> }} columns={[{ title: t("when"), dataIndex: "created_at", render: when }, { title: t("type"), dataIndex: "type" }, { dataIndex: "status", render: (v) => <Badge v={v} /> }, { title: t("by"), dataIndex: "created_by" }]} /> },
        { key: "shots", label: t("screenshots"), children: <><p>{t("every_view_is_written_to_the_audit")}</p><Grid search={false} dataSource={d.screenshots} columns={[{ title: t("when"), dataIndex: "at", render: when }, { title: t("requested_by"), dataIndex: "requested_by" }, { title: t("reason"), dataIndex: "reason" }, { render: (_, r) => operator && <Shot id={r.id} /> }]} /></> },
      ]} />
      <FormModal title={t("edit_machine")} row={edit ? d : null} onClose={() => setEdit(false)} onSave={(v) => act.mutateAsync({ path: `/devices/${id}`, method: "PUT", body: v })} fields={[
        { name: "label", label: t("display_name"), initial: "", help: d.hostname }, { name: "department_id", label: t("department"), type: "department" }, { name: "assigned_user", label: t("user"), initial: "" }, { name: "location", label: t("location_or_lab_room"), initial: "" }, { name: "notes", label: t("notes"), type: "area", initial: "" },
        { name: "auto_isolate_exempt", label: t("never_cut_off_automatically"), type: "switch", help: t("for_servers_or_backup_machines") },
      ]} />
      <FormModal title={reason === "isolate" ? t("cut_off_the_network") : t("take_a_screenshot")} okText={t("continue")} row={reason ? {} : null} onClose={() => setReason(null)} fields={[{ name: "reason", label: t("reason"), required: true, help: reason === "screenshot" ? t("the_person_at_the_machine_sees") : t("only_the_crosslab_server_stays") }]}
        onSave={(v) => act.mutateAsync({ path: `/devices/${id}/${reason}`, body: v, ok: t("sent_2") })} />
      {seating && <SeatingModal devices={[d]} onClose={() => setSeating(false)} />}
      {job && <JobModal deviceIds={[d.id]} onClose={() => setJob(false)} />}
    </>
  );
}
