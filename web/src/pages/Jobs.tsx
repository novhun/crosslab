import { PlayCircleOutlined, UploadOutlined } from "@ant-design/icons";
import { Alert, Button, Drawer, Form, Input, InputNumber, Modal, Popconfirm, Radio, Select, Space, Tabs, Upload } from "antd";
import { useState } from "react";
import { bytes, useAct, useGet, when, type Row } from "../lib";
import { page } from "../i18n";
import { Badge, Crud, DepartmentSelect, Grid, Head, useCan } from "../ui";

const t = page("jobs");

const KINDS = ["script", "app", "package", "os_update", "message", "shutdown", "restart", "sleep", "lock", "wake", "update_agent"] as const;
const kindName = (k: string) => ((KINDS as readonly string[]).includes(k) ? t(`kind_${k as (typeof KINDS)[number]}`) : k);

export const Output = ({ c }: { c: Row }) => <pre className="output">{c.output || t("no_output")}{c.exit_code != null && `\n[exit ${c.exit_code}]`}</pre>;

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
  const need = [{ required: true, message: t("required") }];
  const send = async (v: Row) => {
    const { target: to, source: from, ...body } = v;
    if (from === "library") delete body.content;
    else delete body.script_id;
    await act.mutateAsync({ path: "/jobs", body: { ...body, all_devices: to === "all", device_ids: deviceIds ?? body.device_ids ?? [] }, ok: t("sent_to_the_machines") }).then(onClose, () => null);
  };
  return (
    <Modal open width={680} title={deviceIds ? t("run_on_machine_s", { n: deviceIds.length }) : t("new_job")} onCancel={onClose} onOk={() => form.submit()} okText={t("run")} cancelText={t("cancel")} confirmLoading={act.isPending}>
      <Form form={form} layout="vertical" onFinish={send} initialValues={{ kind: "script", source: "library", script_id: script, shell: "auto", timeout: 300, app_action: "install", delay: 60, target: "devices" }}>
        {!deviceIds && <Form.Item name="target" label={t("machines")}><Radio.Group options={[{ value: "devices", label: t("choose") }, { value: "department", label: t("jobs_department") }, { value: "all", label: t("all") }]} /></Form.Item>}
        {!deviceIds && target === "devices" && <Form.Item name="device_ids" rules={need}><Select mode="multiple" optionFilterProp="label" placeholder={t("choose_machines")} options={devices.map((d) => ({ value: d.id, label: `${d.name} (${d.ip})${d.online ? "" : " · offline"}` }))} /></Form.Item>}
        {!deviceIds && target === "department" && <Form.Item name="department_id" rules={need}><DepartmentSelect /></Form.Item>}
        {!deviceIds && target === "all" && <Alert type="warning" showIcon style={{ marginBottom: 16 }} title={t("this_runs_on_all_machines", { n: devices.length })} />}
        <Form.Item name="kind" label={t("jobs_action")}><Select options={KINDS.map((v) => ({ value: v, label: kindName(v) }))} /></Form.Item>
        {kind === "script" && <>
          {admin && <Form.Item name="source"><Radio.Group options={[{ value: "library", label: t("from_the_library") }, { value: "new", label: t("write_one") }]} /></Form.Item>}
          {source === "new" ? <>
            <Form.Item name="shell" label="Shell"><Select options={[{ value: "auto", label: t("automatic_powershell_on_windows") }, { value: "powershell", label: "PowerShell" }, { value: "bash", label: "bash" }, { value: "python", label: "Python" }]} /></Form.Item>
            <Form.Item name="content" label="Script" rules={need}><Input.TextArea rows={8} spellCheck={false} style={{ fontFamily: "ui-monospace, Consolas, monospace" }} /></Form.Item>
          </> : <Form.Item name="script_id" label="Script" rules={need}><Select options={scripts.map((s) => ({ value: s.id, label: s.name }))} /></Form.Item>}
          <Form.Item name="timeout" label={t("time_limit_seconds")}><InputNumber min={5} max={7200} /></Form.Item>
        </>}
        {kind === "app" && <Space align="start"><Form.Item name="app_action" label={t("action")}><Select style={{ width: 150 }} options={[{ value: "install", label: t("install") }, { value: "upgrade", label: "Update" }, { value: "uninstall", label: t("uninstall") }]} /></Form.Item><Form.Item name="app_id" label="Package ID" rules={need} extra="Windows: Mozilla.Firefox · macOS: firefox · Linux: firefox-esr"><Input style={{ width: 320 }} /></Form.Item></Space>}
        {kind === "package" && <Form.Item name="package_id" label={t("installer")} rules={need}><Select options={packages.map((p) => ({ value: p.id, label: `${p.name} (${p.platform})` }))} notFoundContent={t("upload_one_on_the_installers_tab")} /></Form.Item>}
        {kind === "message" && <Form.Item name="text" label={t("message")} rules={need}><Input.TextArea rows={3} maxLength={500} showCount /></Form.Item>}
        {["shutdown", "restart"].includes(kind) && <Form.Item name="delay" label={t("warning_time_seconds")}><InputNumber min={0} max={3600} /></Form.Item>}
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
      <Head title={t("remote_jobs")} sub={t("send_scripts_software_or_updates")}>{operator && <Button type="primary" icon={<PlayCircleOutlined />} onClick={() => setRun({})}>{t("new_job")}</Button>}</Head>
      <Tabs items={[
        { key: "jobs", label: t("history"), children: <Grid loading={isLoading} dataSource={data} onRow={(r) => ({ onClick: () => setId(r.id), style: { cursor: "pointer" } })} columns={[
          { title: "#", dataIndex: "id" }, { title: t("jobs_action"), dataIndex: "kind", render: kindName }, { title: t("name"), dataIndex: "name", render: (v, r) => <Button type="link" style={{ padding: 0 }} onClick={() => setId(r.id)}>{v}</Button> }, { title: t("results"), dataIndex: "counts", render: (c) => <Space>{Object.entries(c).map(([s, n]) => <span key={s}><Badge v={s} />{n as number}</span>)}</Space> }, { title: t("by"), dataIndex: "created_by" }, { title: t("when"), dataIndex: "created_at", render: when },
        ]} /> },
        { key: "scripts", label: t("script_library"), children: <Crud path="/scripts" title="Script" extraActions={(r) => operator && <Button size="small" icon={<PlayCircleOutlined />} onClick={() => setRun({ script: r.id })}>{t("run")}</Button>} columns={[{ title: t("name"), dataIndex: "name" }, { title: t("description"), dataIndex: "description" }, { title: "Shell", dataIndex: "shell" }]}
          fields={[{ name: "name", label: t("name"), required: true }, { name: "description", label: t("description"), initial: "" }, { name: "shell", label: "Shell", type: "select", options: ["auto", "powershell", "bash", "python"], initial: "auto" }, { name: "content", label: "Script", type: "code", required: true }]} /> },
        { key: "packages", label: t("installers"), children: <Grid dataSource={packages.data} extra={admin && <Button type="primary" icon={<UploadOutlined />} onClick={() => setUpload(true)}>Upload</Button>} columns={[{ title: t("name"), dataIndex: "name" }, { title: t("file"), dataIndex: "filename" }, { title: t("system"), dataIndex: "platform" }, { title: t("size"), dataIndex: "size", render: bytes }, { title: "Arguments", dataIndex: "install_args" }, { title: "SHA-256", dataIndex: "sha256", render: (v) => v.slice(0, 12) + "…" },
          { render: (_, r) => admin && <Popconfirm title={t("delete_this")} onConfirm={() => act.mutate({ path: `/packages/${r.id}`, method: "DELETE", ok: t("deleted") })}><Button size="small" danger>{t("delete")}</Button></Popconfirm> }]} /> },
      ]} />
      <Drawer open={!!id} onClose={() => setId(null)} size={720} title={job && `#${job.id} ${job.name}`} extra={operator && waiting ? <Button danger onClick={() => act.mutate({ path: `/jobs/${id}/cancel` })}>{t("cancel_waiting", { n: waiting })}</Button> : null}>
        <Grid search={false} dataSource={job?.commands} expandable={{ expandedRowRender: (c) => <Output c={c} />, defaultExpandAllRows: job?.commands.length === 1 }} key={job?.id} columns={[{ title: t("machine"), dataIndex: "device" }, { dataIndex: "status", render: (v) => <Badge v={v} /> }, { title: t("finished"), dataIndex: "finished_at", render: when }]} />
      </Drawer>
      {run && <JobModal script={run.script} onClose={() => setRun(null)} />}
      <Modal open={upload} title={t("upload_an_installer")} footer={null} onCancel={() => setUpload(false)} destroyOnHidden>
        <Form layout="vertical" initialValues={{ platform: "windows", install_args: "" }} onFinish={(v) => {
          const f = new FormData();
          f.set("name", v.name); f.set("platform", v.platform); f.set("install_args", v.install_args); f.set("file", v.file[0].originFileObj);
          act.mutate({ path: "/packages", body: f }, { onSuccess: () => setUpload(false) });
        }}>
          <Form.Item name="name" label={t("name")} rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="platform" label={t("system")}><Select options={[{ value: "windows", label: "Windows (.msi, .exe)" }, { value: "macos", label: "macOS (.pkg)" }, { value: "linux", label: "Linux (.deb, .rpm)" }]} /></Form.Item>
          <Form.Item name="install_args" label={t("silent_install_arguments")} extra={t("for_exe_files_such_as_s_or")}><Input /></Form.Item>
          <Form.Item name="file" valuePropName="fileList" getValueFromEvent={(e) => e?.fileList} rules={[{ required: true, message: t("choose_a_file") }]}><Upload beforeUpload={() => false} maxCount={1}><Button icon={<UploadOutlined />}>{t("choose_a_file")}</Button></Upload></Form.Item>
          <Button type="primary" htmlType="submit" loading={act.isPending}>Upload</Button>
        </Form>
      </Modal>
    </>
  );
}
