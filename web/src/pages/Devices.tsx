import { DownloadOutlined, PlusOutlined } from "@ant-design/icons";
import { Alert, Badge as Dot, Button, Checkbox, Form, InputNumber, Modal, Progress, QRCode, Select, Space, Tabs, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAct, useGet, when, type Row } from "../lib";
import { DepartmentSelect, Grid, Head, useCan } from "../ui";
import { page } from "../i18n";
import { JobModal } from "./Jobs";

const t = page("devices");

export const Online = ({ d }: { d: Row }) => <Dot status={d.revoked ? "error" : d.online ? "success" : "default"} text={d.revoked ? t("revoked") : d.online ? "Online" : "Offline"} />;

export default function Devices() {
  const { data, isLoading } = useGet<Row[]>("/devices");
  const [params, setParams] = useSearchParams();
  const [picked, setPicked] = useState<string[]>([]);
  const [job, setJob] = useState(false);
  const [dept, setDept] = useState<number | null>(null);
  const [state, setState] = useState<string>();
  const admin = useCan("admin");
  const operator = useCan("operator");
  const rows = data?.filter((d) => (!dept || d.department_id === dept) && (!state || (state === "online" ? d.online : state === "offline" ? !d.online : d.isolated)));
  const pct = (v?: number) => (v == null ? "–" : <Progress percent={Math.round(v)} size="small" status={v > 90 ? "exception" : "normal"} style={{ width: 110, margin: 0 }} />);
  return (
    <>
      <Head title={t("machines")}>
        {operator && picked.length > 0 && <Button onClick={() => setJob(true)}>{t("run_on_machines", { n: picked.length })}</Button>}
        {admin && <Button type="primary" icon={<PlusOutlined />} onClick={() => setParams({ add: "1" })}>{t("add_machines")}</Button>}
      </Head>
      <Grid loading={isLoading} dataSource={rows} rowSelection={operator ? { selectedRowKeys: picked, onChange: (k) => setPicked(k as string[]) } : undefined}
        extra={<><DepartmentSelect value={dept} onChange={setDept} /><Select allowClear placeholder={t("status")} style={{ width: 170 }} value={state} onChange={setState} options={[{ value: "online", label: "Online" }, { value: "offline", label: "Offline" }, { value: "isolated", label: t("isolated") }]} /></>}
        columns={[
          { title: t("name"), dataIndex: "name", sorter: (a, b) => a.name.localeCompare(b.name), render: (v, d) => <Space><Link to={`/devices/${d.id}`}>{v}</Link>{d.isolated && <Tag color="red">{t("isolated")}</Tag>}{d.kind === "mobile" ? <Tag color="purple">{t("phone")}</Tag> : !d.enforcing && <Tag>{t("observe_only")}</Tag>}</Space> },
          { title: t("status"), render: (_, d) => <Online d={d} /> },
          { title: "IP", dataIndex: "ip" },
          { title: t("system"), render: (_, d) => `${d.os} ${d.os_version}` },
          { title: t("department"), dataIndex: "department", render: (v) => v ?? "–" },
          { title: t("user"), dataIndex: "assigned_user", render: (v) => v || "–" },
          { title: "CPU", render: (_, d) => pct(d.metrics?.cpu) },
          { title: "RAM", render: (_, d) => pct(d.metrics?.mem) },
          { title: "Disk", render: (_, d) => pct(d.metrics?.disks?.length ? Math.max(...d.metrics.disks.map((x: Row) => x.percent)) : undefined) },
          { title: t("last_seen"), dataIndex: "last_seen", render: when, sorter: (a, b) => (a.last_seen ?? "").localeCompare(b.last_seen ?? "") },
        ]} />
      {job && <JobModal deviceIds={picked} onClose={() => { setJob(false); setPicked([]); }} />}
      {params.get("add") && admin && <AddMachines onClose={() => setParams({})} />}
    </>
  );
}

function AddMachines({ onClose }: { onClose: () => void }) {
  const act = useAct();
  const [made, setMade] = useState<Row | null>(null);
  const [observe, setObserve] = useState(false);
  const flag = observe ? " --no-enforce" : "";
  const { data: tokens } = useGet<Row[]>("/enrollment-tokens");
  const Cmd = ({ text }: { text: string }) => <Typography.Paragraph copyable={{ text }} style={{ margin: "6px 0" }}><pre className="output">{text}</pre></Typography.Paragraph>;
  return (
    <Modal open title={t("add_machines")} width={760} onCancel={onClose} footer={null}>
      {!made ? (
        <>
          <Form layout="vertical" initialValues={{ max_uses: 1, hours: 24 }} onFinish={async (v) => setMade(await act.mutateAsync({ path: "/enrollment-tokens", body: { ...v, label: "" }, ok: t("code_created") }).catch(() => null))}>
            <Form.Item name="department_id" label={t("put_them_in_department")}><DepartmentSelect placeholder={t("none")} /></Form.Item>
            <Space size="large">
              <Form.Item name="max_uses" label={t("number_of_machines")}><InputNumber min={1} max={500} /></Form.Item>
              <Form.Item name="hours" label={t("valid_for_hours")}><InputNumber min={1} max={720} /></Form.Item>
            </Space>
            <div><Button type="primary" htmlType="submit" loading={act.isPending}>{t("create_the_code")}</Button></div>
          </Form>
          <h3>{t("earlier_codes")}</h3>
          <Grid search={false} size="small" dataSource={tokens} pagination={{ pageSize: 5, hideOnSinglePage: true }} columns={[
            { title: t("created_by"), dataIndex: "created_by" }, { title: t("used"), render: (_, r) => `${r.uses} / ${r.max_uses}` }, { title: t("expires"), dataIndex: "expires_at", render: when },
            { render: (_, r) => (r.revoked ? <Tag>{t("revoked_2")}</Tag> : <Button size="small" danger onClick={() => act.mutate({ path: `/enrollment-tokens/${r.id}`, method: "DELETE" })}>{t("revoke")}</Button>) },
          ]} />
        </>
      ) : (
        <>
          <Alert type="warning" showIcon style={{ marginBottom: 12 }} title={t("this_code_is_shown_only_once")} />
          <Checkbox checked={observe} onChange={(e) => setObserve(e.target.checked)}>{t("observe_only_never_block_or_change")}</Checkbox>
          <Tabs items={[
            { key: "win", label: "Windows", children: <><p>{t("windows_10_11_and_server_2019_or")}</p><Cmd text={observe ? made.commands.windows.replace(`-Token ${made.token}`, `-Token ${made.token} -NoEnforce`) : made.commands.windows} /></> },
            { key: "mac", label: "macOS", children: <><p>{t("macos_11_or_newer_apple_silicon")}</p><Cmd text={made.commands.unix + flag} /></> },
            { key: "linux", label: "Linux", children: <><p>Ubuntu, Debian, Mint, Fedora, RHEL, Rocky, openSUSE, Arch, Alpine, Raspberry Pi OS</p><Cmd text={made.commands.unix + flag} /><p>{t("without_curl")}</p><Cmd text={made.commands.unix_wget + flag} /></> },
            { key: "phone", label: t("phones_chromebooks"), children: made.commands.mobile ? <><p>{t("android_iphone_ipad_chromeos_scan")}</p><QRCode value={made.commands.mobile} size={200} /><p>{t("phones_can_ask_for_help_and")}</p></> : <Alert type="info" showIcon title={t("the_phone_page_is_off")} description={<>{t("set")} <code>CROSSLAB_MOBILE_PORT=8444</code> {t("in_server_env_and_restart_the")}</>} /> },
            { key: "zip", label: t("by_hand"), children: <><p>{t("needs_python_3_9_or_newer_download")}</p><Button icon={<DownloadOutlined />} href="/api/agent-installer">crosslab-agent.zip</Button><Cmd text={`sudo python3 install.py ${made.args}${flag}`} /></> },
          ]} />
        </>
      )}
    </Modal>
  );
}
