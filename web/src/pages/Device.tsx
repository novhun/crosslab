import { CameraOutlined, DisconnectOutlined, EditOutlined, LinkOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { Alert, App, Button, Card, Descriptions, Dropdown, Image, Segmented, Skeleton, Space, Tabs, Tag } from "antd";
import dayjs from "dayjs";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { bytes, byteUnit, duration, t, useAct, useGet, when, type Row } from "../lib";
import { Badge, FormModal, Grid, Head, Lines, useCan } from "../ui";
import { Online } from "./Devices";
import { JobModal, Output } from "./Jobs";

export function Shot({ id }: { id: number }) {
  // Loaded on click only: every view is written to the audit log.
  const [src, setSrc] = useState<string>();
  const { message } = App.useApp();
  useEffect(() => () => { if (src) URL.revokeObjectURL(src); }, [src]);
  return src ? <Image src={src} width={220} alt={t("រូបថតអេក្រង់", "Screenshot")} /> : (
    <Button size="small" onClick={async () => {
      const r = await fetch(`/api/screenshots/${id}`);
      if (r.ok) setSrc(URL.createObjectURL(await r.blob()));
      else message.error((await r.json().catch(() => null))?.detail ?? `HTTP ${r.status}`);
    }}>{t("មើលរូប", "View")}</Button>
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
  const phone = d?.kind === "mobile";
  const operator = useCan("operator") && !phone;
  const admin = useCan("admin");
  if (error) return <Alert type="error" title={error.message} />;
  if (!d) return <Skeleton active />;
  const hw = d.hardware ?? {};
  const m = d.metrics ?? {};
  const tick = (v: string) => dayjs(v).format(hours > 48 ? "DD/MM" : "HH:mm");
  const ask = (title: string, content: string, fn: () => void) => modal.confirm({ title, content, okText: t("បន្ត", "Continue"), cancelText: t("បោះបង់", "Cancel"), okButtonProps: { danger: true }, onOk: fn });
  return (
    <>
      <Head title={d.name} sub={`${d.os} ${d.os_version} · ${d.ip} · ${d.department ?? t("គ្មានផ្នែក", "no department")}`}>
        <Online d={d} />
        {operator && (d.isolated
          ? <Button type="primary" icon={<LinkOutlined />} onClick={() => act.mutate({ path: `/devices/${id}/release`, ok: t("កំពុងភ្ជាប់បណ្តាញវិញ", "Reconnecting") })}>{t("ភ្ជាប់បណ្តាញវិញ", "Reconnect")}</Button>
          : <Button danger icon={<DisconnectOutlined />} onClick={() => setReason("isolate")}>{t("ផ្តាច់ពីបណ្តាញ", "Cut off network")}</Button>)}
        {operator && <Button icon={<CameraOutlined />} onClick={() => setReason("screenshot")}>{t("ថតអេក្រង់", "Screenshot")}</Button>}
        {operator && <Button icon={<ThunderboltOutlined />} onClick={() => setJob(true)}>{t("បញ្ជា", "Run")}</Button>}
        {admin && <Dropdown.Button icon={undefined} onClick={() => setEdit(true)} menu={{ items: [
          { key: "revoke", danger: true, disabled: d.revoked, label: t("ដកសិទ្ធិម៉ាស៊ីន", "Revoke access"), onClick: () => ask(t("ដកសិទ្ធិម៉ាស៊ីននេះ?", "Revoke this machine?"), t("Agent លើម៉ាស៊ីននេះនឹងភ្ជាប់មកទៀតមិនបាន រហូតដល់ដំឡើងម្តងទៀត។", "Its agent can no longer connect until it is installed again."), () => act.mutate({ path: `/devices/${id}/revoke` })) },
          { key: "delete", danger: true, label: t("លុប និងទិន្នន័យទាំងអស់", "Delete with all its data"), onClick: () => ask(t(`លុប ${d.name}?`, `Delete ${d.name}?`), t("ប្រវត្តិ និងរូបថតទាំងអស់នឹងបាត់ ហើយយកមកវិញមិនបាន។", "All its history and screenshots are removed for good."), () => act.mutate({ path: `/devices/${id}`, method: "DELETE" }, { onSuccess: () => go("/devices") })) },
        ] }}><EditOutlined /> {t("កែ", "Edit")}</Dropdown.Button>}
      </Head>
      {d.isolated && <Alert type="error" showIcon style={{ marginBottom: 16 }} title={t("ម៉ាស៊ីននេះត្រូវបានផ្តាច់ពីបណ្តាញ", "This machine is cut off the network")} description={d.isolate_reason} />}
      {phone && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("នេះជាទូរសព្ទ៖ វាផ្ញើសំណើ និងទទួលសារប៉ុណ្ណោះ", "This is a phone: it only sends requests and receives messages")} />}
      {!phone && !d.enforcing && <Alert type="warning" showIcon style={{ marginBottom: 16 }} title={t("Agent នេះមើលប៉ុណ្ណោះ៖ វាមិនបិទ USB វេបសាយ ឬបណ្តាញទេ", "This agent only observes: it does not block USB drives, websites or the network")} />}
      <Tabs items={[
        { key: "health", label: t("សុខភាព", "Health"), children: (
          <>
            <Descriptions bordered size="small" column={{ xs: 1, md: 2, xl: 3 }} style={{ marginBottom: 16 }} items={[
              { label: "CPU", children: `${Math.round(m.cpu ?? 0)}%` }, { label: "RAM", children: `${Math.round(m.mem ?? 0)}%` },
              { label: t("កម្តៅ CPU", "CPU temperature"), children: m.temp != null ? `${Math.round(m.temp)}°C` : t("អានមិនបាន", "Not readable") },
              { label: t("សុខភាពថ្ម", "Battery health"), children: m.battery_health != null ? `${m.battery_health}% (${t("សាកថ្ម", "charge")} ${m.battery_pct}%)` : t("គ្មានថ្ម", "No battery") },
              { label: t("បើកបាន", "Uptime"), children: m.uptime ? duration(m.uptime) : "–" },
              { label: t("Disk ពេញក្នុង", "Disk full in"), children: d.disk_days_left != null ? `${d.disk_days_left} ${t("ថ្ងៃ (ព្យាករ)", "days (forecast)")}` : t("មិនទាន់អាចព្យាករ", "No forecast yet") },
              ...(m.disks ?? []).map((x: Row) => ({ label: `Disk ${x.mount}`, children: `${x.percent}% · ${t("នៅសល់", "free")} ${bytes(x.free)}` })),
            ]} />
            <Segmented value={hours} onChange={setHours} options={[{ value: 24, label: t("២៤ ម៉ោង", "24 hours") }, { value: 168, label: t("៧ ថ្ងៃ", "7 days") }, { value: 720, label: t("៣០ ថ្ងៃ", "30 days") }]} style={{ marginBottom: 16 }} />
            <div className="grid-2">
              <Card size="small" title={t("ការប្រើប្រាស់", "Usage")}><Lines data={metrics ?? []} x="at" max={100} format={(v) => `${Math.round(v)}%`} labelFormat={tick} series={[{ key: "cpu", label: "CPU", color: "var(--s1)" }, { key: "mem", label: "RAM", color: "var(--s2)" }, { key: "disk", label: "Disk", color: "var(--s3)" }]} /></Card>
              <Card size="small" title={t("បណ្តាញ", "Network")}><Lines data={metrics ?? []} x="at" format={bytes} unit={byteUnit} labelFormat={tick} series={[{ key: "sent", label: t("បញ្ជូនចេញ", "Sent"), color: "var(--s1)" }, { key: "recv", label: t("ទទួល", "Received"), color: "var(--s2)" }]} /></Card>
            </div>
          </>) },
        { key: "hardware", label: t("គ្រឿងបន្លាស់", "Hardware"), children: (
          <>
            <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} style={{ marginBottom: 16 }} items={[
              { label: t("ម៉ូដែល", "Model"), children: hw.model ?? "–" }, { label: "Serial Number", children: hw.serial ?? "–" }, { label: "CPU", children: `${hw.cpu ?? "–"} (${hw.cores ?? "?"} cores)` }, { label: "RAM", children: bytes(hw.ram_total) },
              { label: t("ផ្ទាំងមេ", "Mainboard"), children: hw.board ?? "–" }, { label: "MAC", children: d.mac || "–" }, { label: "Agent", children: d.agent_version }, { label: t("ចុះឈ្មោះ", "Enrolled"), children: when(d.enrolled_at) },
              { label: t("ទីតាំង", "Location"), children: d.location || "–" }, { label: t("អ្នកប្រើ", "User"), children: d.assigned_user || "–" }, { label: t("កំណត់ចំណាំ", "Notes"), children: d.notes || "–" },
            ]} />
            <Grid search={false} rowKey={(r) => `${r.kind}${r.serial}${r.slot}`} dataSource={[...(hw.disks ?? []).map((x: Row) => ({ ...x, kind: "Disk" })), ...(hw.ram_modules ?? []).map((x: Row) => ({ ...x, kind: `RAM ${x.slot ?? ""}` }))]} columns={[{ title: t("គ្រឿង", "Part"), dataIndex: "kind" }, { title: t("ម៉ូដែល", "Model"), dataIndex: "model" }, { title: t("ទំហំ", "Size"), dataIndex: "size", render: bytes }, { title: "Serial", dataIndex: "serial", render: (v) => v ?? "–" }]} />
            <h3>{t("ប្រវត្តិដោះដូរ", "Changes")}</h3>
            <Grid search={false} dataSource={d.hardware_changes} columns={[{ title: t("ពេលវេលា", "When"), dataIndex: "at", render: when }, { title: t("គ្រឿង", "Part"), dataIndex: "component" }, { dataIndex: "change", render: (v) => <Badge v={v} /> }, { title: t("មុន", "Before"), dataIndex: "old" }, { title: t("ក្រោយ", "After"), dataIndex: "new" }]} />
          </>) },
        { key: "software", label: `${t("កម្មវិធី", "Software")} (${d.software.length})`, children: <Grid dataSource={d.software} columns={[{ title: t("ឈ្មោះ", "Name"), dataIndex: "name", render: (v, r) => <Space>{v}{r.unauthorized && <Tag color="red">{t("មិនអនុញ្ញាត", "Unauthorized")}: {r.unauthorized}</Tag>}</Space> }, { title: t("កំណែ", "Version"), dataIndex: "version" }, { title: t("អ្នកផលិត", "Publisher"), dataIndex: "publisher" }, { title: t("ឃើញដំបូង", "First seen"), dataIndex: "first_seen", render: when }]} /> },
        { key: "dlp", label: t("USB និងឯកសារ", "USB & files"), children: (
          <>
            <Grid search={false} dataSource={d.usb_events} columns={[{ title: t("ពេលវេលា", "When"), dataIndex: "at", render: when }, { title: "USB", dataIndex: "name" }, { title: "Serial", dataIndex: "serial" }, { dataIndex: "action", render: (v) => <Badge v={v} /> }]} />
            <h3>{t("ឯកសារដែលចម្លងចេញ", "Files copied out")}</h3>
            <Grid search={false} dataSource={d.file_transfers} columns={[{ title: t("ពេលវេលា", "When"), dataIndex: "at", render: when }, { dataIndex: "channel", render: (v) => <Badge v={v} /> }, { title: t("ឯកសារ", "File"), dataIndex: "filename" }, { title: t("ទំហំ", "Size"), dataIndex: "size", render: bytes }, { title: t("ទៅកាន់", "To"), dataIndex: "target" }]} />
          </>) },
        { key: "commands", label: t("ការបញ្ជា", "Commands"), children: <Grid search={false} dataSource={d.commands} expandable={{ expandedRowRender: (c) => <Output c={c} /> }} columns={[{ title: t("ពេលវេលា", "When"), dataIndex: "created_at", render: when }, { title: t("ប្រភេទ", "Type"), dataIndex: "type" }, { dataIndex: "status", render: (v) => <Badge v={v} /> }, { title: t("ដោយ", "By"), dataIndex: "created_by" }]} /> },
        { key: "shots", label: t("រូបថតអេក្រង់", "Screenshots"), children: <><p>{t("ការមើលរូបនីមួយៗត្រូវបានកត់ត្រាក្នុងសវនកម្ម។", "Every view is written to the audit log.")}</p><Grid search={false} dataSource={d.screenshots} columns={[{ title: t("ពេលវេលា", "When"), dataIndex: "at", render: when }, { title: t("ស្នើដោយ", "Requested by"), dataIndex: "requested_by" }, { title: t("មូលហេតុ", "Reason"), dataIndex: "reason" }, { render: (_, r) => operator && <Shot id={r.id} /> }]} /></> },
      ]} />
      <FormModal title={t("កែព័ត៌មានម៉ាស៊ីន", "Edit machine")} row={edit ? d : null} onClose={() => setEdit(false)} onSave={(v) => act.mutateAsync({ path: `/devices/${id}`, method: "PUT", body: v })} fields={[
        { name: "label", label: t("ឈ្មោះបង្ហាញ", "Display name"), initial: "", help: d.hostname }, { name: "department_id", label: t("ផ្នែក", "Department"), type: "department" }, { name: "assigned_user", label: t("អ្នកប្រើ", "User"), initial: "" }, { name: "location", label: t("ទីតាំង ឬបន្ទប់ Lab", "Location or lab room"), initial: "" }, { name: "notes", label: t("កំណត់ចំណាំ", "Notes"), type: "area", initial: "" },
        { name: "auto_isolate_exempt", label: t("កុំផ្តាច់បណ្តាញដោយស្វ័យប្រវត្តិ", "Never cut off automatically"), type: "switch", help: t("សម្រាប់ server ឬម៉ាស៊ីន backup ដែល upload ច្រើនជាធម្មតា", "For servers or backup machines that upload a lot") },
      ]} />
      <FormModal title={reason === "isolate" ? t("ផ្តាច់ពីបណ្តាញ", "Cut off the network") : t("ថតអេក្រង់", "Take a screenshot")} okText={t("បន្ត", "Continue")} row={reason ? {} : null} onClose={() => setReason(null)} fields={[{ name: "reason", label: t("មូលហេតុ", "Reason"), required: true, help: reason === "screenshot" ? t("អ្នកប្រើម៉ាស៊ីននឹងឃើញមូលហេតុនេះ ហើយវាត្រូវបានកត់ត្រា។", "The person at the machine sees this, and it is logged.") : t("ម៉ាស៊ីននឹងភ្ជាប់បានតែ server CrossLab ប៉ុណ្ណោះ។", "Only the CrossLab server stays reachable.") }]}
        onSave={(v) => act.mutateAsync({ path: `/devices/${id}/${reason}`, body: v, ok: t("បានផ្ញើ", "Sent") })} />
      {job && <JobModal deviceIds={[d.id]} onClose={() => setJob(false)} />}
    </>
  );
}
