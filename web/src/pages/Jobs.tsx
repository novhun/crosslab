import { PlayCircleOutlined, UploadOutlined } from "@ant-design/icons";
import { Alert, Button, Drawer, Form, Input, InputNumber, Modal, Popconfirm, Radio, Select, Space, Tabs, Upload } from "antd";
import { useState } from "react";
import { bytes, t, useAct, useGet, when, type Row } from "../lib";
import { Badge, Crud, DepartmentSelect, Grid, Head, useCan } from "../ui";

const KINDS: [string, string, string][] = [
  ["script", "ដំណើរការ Script", "Run a script"], ["app", "ដំឡើង ឬ Update កម្មវិធី (winget, brew, apt)", "Install or update an app (winget, brew, apt)"], ["package", "ដំឡើងពីឯកសារ (.msi, .exe, .pkg, .deb)", "Install from a file (.msi, .exe, .pkg, .deb)"], ["os_update", "Update ប្រព័ន្ធប្រតិបត្តិការ", "Install system updates"],
  ["message", "ផ្ញើសារ", "Send a message"], ["shutdown", "បិទម៉ាស៊ីន", "Shut down"], ["restart", "ចាប់ផ្តើមឡើងវិញ", "Restart"], ["sleep", "ដាក់ឱ្យគេង (Sleep)", "Sleep"], ["lock", "ចាក់សោអេក្រង់", "Lock the screen"], ["wake", "បើកម៉ាស៊ីន (Wake-on-LAN)", "Wake up (Wake-on-LAN)"], ["update_agent", "Update Agent", "Update the agent"],
];
const kindName = (k: string) => { const x = KINDS.find((i) => i[0] === k); return x ? t(x[1], x[2]) : k; };

export const Output = ({ c }: { c: Row }) => <pre className="output">{c.output || t("គ្មានលទ្ធផល", "No output")}{c.exit_code != null && `\n[exit ${c.exit_code}]`}</pre>;

export function JobModal({ deviceIds, onClose, script }: { deviceIds?: string[]; onClose: () => void; script?: number }) {
  const [form] = Form.useForm();
  const kind = Form.useWatch("kind", form);
  const source = Form.useWatch("source", form);
  const target = Form.useWatch("target", form);
  const act = useAct();
  const admin = useCan("admin");
  const scripts = useGet<Row[]>("/scripts").data ?? [];
  const packages = useGet<Row[]>("/packages").data ?? [];
  const devices = useGet<Row[]>("/devices").data ?? [];
  const need = [{ required: true, message: t("ត្រូវបំពេញ", "Required") }];
  const send = async (v: Row) => {
    const { target: to, source: from, ...body } = v;
    if (from === "library") delete body.content;
    else delete body.script_id;
    await act.mutateAsync({ path: "/jobs", body: { ...body, all_devices: to === "all", device_ids: deviceIds ?? body.device_ids ?? [] }, ok: t("បានផ្ញើទៅម៉ាស៊ីន", "Sent to the machines") }).then(onClose, () => null);
  };
  return (
    <Modal open width={680} title={deviceIds ? t(`បញ្ជា ${deviceIds.length} ម៉ាស៊ីន`, `Run on ${deviceIds.length} machine(s)`) : t("ការបញ្ជាថ្មី", "New job")} onCancel={onClose} onOk={() => form.submit()} okText={t("ដំណើរការ", "Run")} cancelText={t("បោះបង់", "Cancel")} confirmLoading={act.isPending}>
      <Form form={form} layout="vertical" onFinish={send} initialValues={{ kind: "script", source: "library", script_id: script, shell: "auto", timeout: 300, app_action: "install", delay: 60, target: "devices" }}>
        {!deviceIds && <Form.Item name="target" label={t("ម៉ាស៊ីន", "Machines")}><Radio.Group options={[{ value: "devices", label: t("ជ្រើសរើស", "Choose") }, { value: "department", label: t("តាមផ្នែក", "Department") }, { value: "all", label: t("ទាំងអស់", "All") }]} /></Form.Item>}
        {!deviceIds && target === "devices" && <Form.Item name="device_ids" rules={need}><Select mode="multiple" optionFilterProp="label" placeholder={t("ជ្រើសម៉ាស៊ីន", "Choose machines")} options={devices.map((d) => ({ value: d.id, label: `${d.name} (${d.ip})${d.online ? "" : " · offline"}` }))} /></Form.Item>}
        {!deviceIds && target === "department" && <Form.Item name="department_id" rules={need}><DepartmentSelect /></Form.Item>}
        {!deviceIds && target === "all" && <Alert type="warning" showIcon style={{ marginBottom: 16 }} title={t(`នេះនឹងដំណើរការលើម៉ាស៊ីនទាំង ${devices.length}`, `This runs on all ${devices.length} machines`)} />}
        <Form.Item name="kind" label={t("ការងារ", "Action")}><Select options={KINDS.map(([v]) => ({ value: v, label: kindName(v) }))} /></Form.Item>
        {kind === "script" && <>
          {admin && <Form.Item name="source"><Radio.Group options={[{ value: "library", label: t("ពីបណ្ណាល័យ", "From the library") }, { value: "new", label: t("សរសេរថ្មី", "Write one") }]} /></Form.Item>}
          {source === "new" ? <>
            <Form.Item name="shell" label="Shell"><Select options={[{ value: "auto", label: t("ស្វ័យប្រវត្តិ (PowerShell លើ Windows, bash លើផ្សេងទៀត)", "Automatic (PowerShell on Windows, bash elsewhere)") }, { value: "powershell", label: "PowerShell" }, { value: "bash", label: "bash" }, { value: "python", label: "Python" }]} /></Form.Item>
            <Form.Item name="content" label="Script" rules={need}><Input.TextArea rows={8} spellCheck={false} style={{ fontFamily: "ui-monospace, Consolas, monospace" }} /></Form.Item>
          </> : <Form.Item name="script_id" label="Script" rules={need}><Select options={scripts.map((s) => ({ value: s.id, label: s.name }))} /></Form.Item>}
          <Form.Item name="timeout" label={t("រយៈពេលអតិបរមា (វិនាទី)", "Time limit (seconds)")}><InputNumber min={5} max={7200} /></Form.Item>
        </>}
        {kind === "app" && <Space align="start"><Form.Item name="app_action" label={t("សកម្មភាព", "Action")}><Select style={{ width: 150 }} options={[{ value: "install", label: t("ដំឡើង", "Install") }, { value: "upgrade", label: "Update" }, { value: "uninstall", label: t("លុប", "Uninstall") }]} /></Form.Item><Form.Item name="app_id" label="Package ID" rules={need} extra="Windows: Mozilla.Firefox · macOS: firefox · Linux: firefox-esr"><Input style={{ width: 320 }} /></Form.Item></Space>}
        {kind === "package" && <Form.Item name="package_id" label={t("ឯកសារដំឡើង", "Installer")} rules={need}><Select options={packages.map((p) => ({ value: p.id, label: `${p.name} (${p.platform})` }))} notFoundContent={t("Upload ជាមុនសិនក្នុងផ្ទាំង «ឯកសារដំឡើង»", "Upload one on the Installers tab first")} /></Form.Item>}
        {kind === "message" && <Form.Item name="text" label={t("សារ", "Message")} rules={need}><Input.TextArea rows={3} maxLength={500} showCount /></Form.Item>}
        {["shutdown", "restart"].includes(kind) && <Form.Item name="delay" label={t("ព្រមានមុន (វិនាទី)", "Warning time (seconds)")}><InputNumber min={0} max={3600} /></Form.Item>}
      </Form>
    </Modal>
  );
}

export default function Jobs() {
  const { data, isLoading } = useGet<Row[]>("/jobs");
  const packages = useGet<Row[]>("/packages");
  const [run, setRun] = useState<{ script?: number } | null>(null);
  const [id, setId] = useState<number | null>(null);
  const [upload, setUpload] = useState(false);
  const { data: job } = useGet<Row>(`/jobs/${id}`, { enabled: !!id });
  const act = useAct();
  const operator = useCan("operator");
  const admin = useCan("admin");
  const waiting = job?.commands.filter((c: Row) => c.status === "queued").length;
  return (
    <>
      <Head title={t("បញ្ជាពីចម្ងាយ", "Remote jobs")} sub={t("ផ្ញើ Script, កម្មវិធី ឬ Update ទៅម៉ាស៊ីនច្រើនព្រមគ្នា", "Send scripts, software or updates to many machines at once")}>{operator && <Button type="primary" icon={<PlayCircleOutlined />} onClick={() => setRun({})}>{t("ការបញ្ជាថ្មី", "New job")}</Button>}</Head>
      <Tabs items={[
        { key: "jobs", label: t("ប្រវត្តិ", "History"), children: <Grid loading={isLoading} dataSource={data} onRow={(r) => ({ onClick: () => setId(r.id), style: { cursor: "pointer" } })} columns={[
          { title: "#", dataIndex: "id" }, { title: t("ការងារ", "Action"), dataIndex: "kind", render: kindName }, { title: t("ឈ្មោះ", "Name"), dataIndex: "name", render: (v, r) => <Button type="link" style={{ padding: 0 }} onClick={() => setId(r.id)}>{v}</Button> }, { title: t("លទ្ធផល", "Results"), dataIndex: "counts", render: (c) => <Space>{Object.entries(c).map(([s, n]) => <span key={s}><Badge v={s} />{n as number}</span>)}</Space> }, { title: t("ដោយ", "By"), dataIndex: "created_by" }, { title: t("ពេលវេលា", "When"), dataIndex: "created_at", render: when },
        ]} /> },
        { key: "scripts", label: t("បណ្ណាល័យ Script", "Script library"), children: <Crud path="/scripts" title="Script" extraActions={(r) => operator && <Button size="small" icon={<PlayCircleOutlined />} onClick={() => setRun({ script: r.id })}>{t("ដំណើរការ", "Run")}</Button>} columns={[{ title: t("ឈ្មោះ", "Name"), dataIndex: "name" }, { title: t("ពិពណ៌នា", "Description"), dataIndex: "description" }, { title: "Shell", dataIndex: "shell" }]}
          fields={[{ name: "name", label: t("ឈ្មោះ", "Name"), required: true }, { name: "description", label: t("ពិពណ៌នា", "Description"), initial: "" }, { name: "shell", label: "Shell", type: "select", options: ["auto", "powershell", "bash", "python"], initial: "auto" }, { name: "content", label: "Script", type: "code", required: true }]} /> },
        { key: "packages", label: t("ឯកសារដំឡើង", "Installers"), children: <Grid dataSource={packages.data} extra={admin && <Button type="primary" icon={<UploadOutlined />} onClick={() => setUpload(true)}>Upload</Button>} columns={[{ title: t("ឈ្មោះ", "Name"), dataIndex: "name" }, { title: t("ឯកសារ", "File"), dataIndex: "filename" }, { title: t("ប្រព័ន្ធ", "System"), dataIndex: "platform" }, { title: t("ទំហំ", "Size"), dataIndex: "size", render: bytes }, { title: "Arguments", dataIndex: "install_args" }, { title: "SHA-256", dataIndex: "sha256", render: (v) => v.slice(0, 12) + "…" },
          { render: (_, r) => admin && <Popconfirm title={t("លុបមែនទេ?", "Delete this?")} onConfirm={() => act.mutate({ path: `/packages/${r.id}`, method: "DELETE", ok: t("បានលុប", "Deleted") })}><Button size="small" danger>{t("លុប", "Delete")}</Button></Popconfirm> }]} /> },
      ]} />
      <Drawer open={!!id} onClose={() => setId(null)} size={720} title={job && `#${job.id} ${job.name}`} extra={operator && waiting ? <Button danger onClick={() => act.mutate({ path: `/jobs/${id}/cancel` })}>{t(`បោះបង់ ${waiting} ដែលរង់ចាំ`, `Cancel ${waiting} waiting`)}</Button> : null}>
        <Grid search={false} dataSource={job?.commands} expandable={{ expandedRowRender: (c) => <Output c={c} />, defaultExpandAllRows: job?.commands.length === 1 }} key={job?.id} columns={[{ title: t("ម៉ាស៊ីន", "Machine"), dataIndex: "device" }, { dataIndex: "status", render: (v) => <Badge v={v} /> }, { title: t("ចប់", "Finished"), dataIndex: "finished_at", render: when }]} />
      </Drawer>
      {run && <JobModal script={run.script} onClose={() => setRun(null)} />}
      <Modal open={upload} title={t("Upload ឯកសារដំឡើង", "Upload an installer")} footer={null} onCancel={() => setUpload(false)} destroyOnHidden>
        <Form layout="vertical" initialValues={{ platform: "windows", install_args: "" }} onFinish={(v) => {
          const f = new FormData();
          f.set("name", v.name); f.set("platform", v.platform); f.set("install_args", v.install_args); f.set("file", v.file[0].originFileObj);
          act.mutate({ path: "/packages", body: f }, { onSuccess: () => setUpload(false) });
        }}>
          <Form.Item name="name" label={t("ឈ្មោះ", "Name")} rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="platform" label={t("ប្រព័ន្ធ", "System")}><Select options={[{ value: "windows", label: "Windows (.msi, .exe)" }, { value: "macos", label: "macOS (.pkg)" }, { value: "linux", label: "Linux (.deb, .rpm)" }]} /></Form.Item>
          <Form.Item name="install_args" label={t("Arguments ដំឡើងស្ងាត់", "Silent install arguments")} extra={t("សម្រាប់ .exe ឧ. /S ឬ /VERYSILENT", "For .exe files, such as /S or /VERYSILENT")}><Input /></Form.Item>
          <Form.Item name="file" valuePropName="fileList" getValueFromEvent={(e) => e?.fileList} rules={[{ required: true, message: t("ជ្រើសឯកសារ", "Choose a file") }]}><Upload beforeUpload={() => false} maxCount={1}><Button icon={<UploadOutlined />}>{t("ជ្រើសឯកសារ", "Choose a file")}</Button></Upload></Form.Item>
          <Button type="primary" htmlType="submit" loading={act.isPending}>Upload</Button>
        </Form>
      </Modal>
    </>
  );
}
