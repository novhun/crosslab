import { DownloadOutlined, PlusOutlined } from "@ant-design/icons";
import { Alert, Badge as Dot, Button, Checkbox, Form, InputNumber, Modal, Progress, QRCode, Select, Space, Tabs, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { t, useAct, useGet, when, type Row } from "../lib";
import { DepartmentSelect, Grid, Head, useCan } from "../ui";
import { JobModal } from "./Jobs";

export const Online = ({ d }: { d: Row }) => <Dot status={d.revoked ? "error" : d.online ? "success" : "default"} text={d.revoked ? t("ដកសិទ្ធិ", "Revoked") : d.online ? "Online" : "Offline"} />;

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
      <Head title={t("ម៉ាស៊ីន", "Machines")}>
        {operator && picked.length > 0 && <Button onClick={() => setJob(true)}>{t(`បញ្ជា ${picked.length} ម៉ាស៊ីន`, `Run on ${picked.length} machines`)}</Button>}
        {admin && <Button type="primary" icon={<PlusOutlined />} onClick={() => setParams({ add: "1" })}>{t("បន្ថែមម៉ាស៊ីន", "Add machines")}</Button>}
      </Head>
      <Grid loading={isLoading} dataSource={rows} rowSelection={operator ? { selectedRowKeys: picked, onChange: (k) => setPicked(k as string[]) } : undefined}
        extra={<><DepartmentSelect value={dept} onChange={setDept} /><Select allowClear placeholder={t("ស្ថានភាព", "Status")} style={{ width: 170 }} value={state} onChange={setState} options={[{ value: "online", label: "Online" }, { value: "offline", label: "Offline" }, { value: "isolated", label: t("ផ្តាច់ពីបណ្តាញ", "Isolated") }]} /></>}
        columns={[
          { title: t("ឈ្មោះ", "Name"), dataIndex: "name", sorter: (a, b) => a.name.localeCompare(b.name), render: (v, d) => <Space><Link to={`/devices/${d.id}`}>{v}</Link>{d.isolated && <Tag color="red">{t("ផ្តាច់ពីបណ្តាញ", "Isolated")}</Tag>}{d.kind === "mobile" ? <Tag color="purple">{t("ទូរសព្ទ", "Phone")}</Tag> : !d.enforcing && <Tag>{t("មើលប៉ុណ្ណោះ", "Observe only")}</Tag>}</Space> },
          { title: t("ស្ថានភាព", "Status"), render: (_, d) => <Online d={d} /> },
          { title: "IP", dataIndex: "ip" },
          { title: t("ប្រព័ន្ធ", "System"), render: (_, d) => `${d.os} ${d.os_version}` },
          { title: t("ផ្នែក", "Department"), dataIndex: "department", render: (v) => v ?? "–" },
          { title: t("អ្នកប្រើ", "User"), dataIndex: "assigned_user", render: (v) => v || "–" },
          { title: "CPU", render: (_, d) => pct(d.metrics?.cpu) },
          { title: "RAM", render: (_, d) => pct(d.metrics?.mem) },
          { title: "Disk", render: (_, d) => pct(d.metrics?.disks?.length ? Math.max(...d.metrics.disks.map((x: Row) => x.percent)) : undefined) },
          { title: t("ឃើញចុងក្រោយ", "Last seen"), dataIndex: "last_seen", render: when, sorter: (a, b) => (a.last_seen ?? "").localeCompare(b.last_seen ?? "") },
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
    <Modal open title={t("បន្ថែមម៉ាស៊ីន", "Add machines")} width={760} onCancel={onClose} footer={null}>
      {!made ? (
        <>
          <Form layout="vertical" initialValues={{ max_uses: 1, hours: 24 }} onFinish={async (v) => setMade(await act.mutateAsync({ path: "/enrollment-tokens", body: { ...v, label: "" }, ok: t("បានបង្កើតលេខកូដ", "Code created") }).catch(() => null))}>
            <Form.Item name="department_id" label={t("ដាក់ក្នុងផ្នែក", "Put them in department")}><DepartmentSelect placeholder={t("គ្មាន", "None")} /></Form.Item>
            <Space size="large">
              <Form.Item name="max_uses" label={t("ចំនួនម៉ាស៊ីន", "Number of machines")}><InputNumber min={1} max={500} /></Form.Item>
              <Form.Item name="hours" label={t("សុពលភាព (ម៉ោង)", "Valid for (hours)")}><InputNumber min={1} max={720} /></Form.Item>
            </Space>
            <div><Button type="primary" htmlType="submit" loading={act.isPending}>{t("បង្កើតលេខកូដ", "Create the code")}</Button></div>
          </Form>
          <h3>{t("លេខកូដមុនៗ", "Earlier codes")}</h3>
          <Grid search={false} size="small" dataSource={tokens} pagination={{ pageSize: 5, hideOnSinglePage: true }} columns={[
            { title: t("បង្កើតដោយ", "Created by"), dataIndex: "created_by" }, { title: t("បានប្រើ", "Used"), render: (_, r) => `${r.uses} / ${r.max_uses}` }, { title: t("ផុតកំណត់", "Expires"), dataIndex: "expires_at", render: when },
            { render: (_, r) => (r.revoked ? <Tag>{t("បានបិទ", "Revoked")}</Tag> : <Button size="small" danger onClick={() => act.mutate({ path: `/enrollment-tokens/${r.id}`, method: "DELETE" })}>{t("បិទ", "Revoke")}</Button>) },
          ]} />
        </>
      ) : (
        <>
          <Alert type="warning" showIcon style={{ marginBottom: 12 }} title={t("លេខកូដនេះបង្ហាញតែម្តងប៉ុណ្ណោះ", "This code is shown only once")} />
          <Checkbox checked={observe} onChange={(e) => setObserve(e.target.checked)}>{t("មើលប៉ុណ្ណោះ៖ មិនបិទ ឬប្តូរអ្វីលើម៉ាស៊ីន (ល្អសម្រាប់សាកដំបូង)", "Observe only: never block or change anything (good for a first try)")}</Checkbox>
          <Tabs items={[
            { key: "win", label: "Windows", children: <><p>{t("Windows 10, 11 និង Server 2019 ឡើងទៅ (Intel/AMD និង ARM)។ ចុចស្តាំលើ Start > Terminal (Admin) រួចបិទភ្ជាប់៖", "Windows 10, 11 and Server 2019 or newer (Intel/AMD and ARM). Right-click Start > Terminal (Admin), then paste:")}</p><Cmd text={observe ? made.commands.windows.replace(`-Token ${made.token}`, `-Token ${made.token} -NoEnforce`) : made.commands.windows} /></> },
            { key: "mac", label: "macOS", children: <><p>{t("macOS 11 ឡើងទៅ (Apple Silicon និង Intel)។ បើក Terminal រួចបិទភ្ជាប់៖", "macOS 11 or newer (Apple silicon and Intel). Open Terminal, then paste:")}</p><Cmd text={made.commands.unix + flag} /></> },
            { key: "linux", label: "Linux", children: <><p>Ubuntu, Debian, Mint, Fedora, RHEL, Rocky, openSUSE, Arch, Alpine, Raspberry Pi OS</p><Cmd text={made.commands.unix + flag} /><p>{t("បើគ្មាន curl៖", "Without curl:")}</p><Cmd text={made.commands.unix_wget + flag} /></> },
            { key: "phone", label: t("ទូរសព្ទ និង Chromebook", "Phones & Chromebooks"), children: made.commands.mobile ? <><p>{t("Android, iPhone, iPad, ChromeOS។ ស្កេន QR នេះ បំពេញឈ្មោះ រួចបន្ថែមទៅ Home Screen។", "Android, iPhone, iPad, ChromeOS. Scan this, fill in the name, then add it to the home screen.")}</p><QRCode value={made.commands.mobile} size={200} /><p>{t("ទូរសព្ទអាចផ្ញើសំណើជំនួយ និងទទួលសារ។ ការចាក់សោ ឬបញ្ជាទូរសព្ទត្រូវការប្រព័ន្ធ MDM។", "Phones can ask for help and receive messages. Locking or controlling a phone needs an MDM system.")}</p></> : <Alert type="info" showIcon title={t("ទំព័រទូរសព្ទបិទ", "The phone page is off")} description={<>{t("ដាក់", "Set")} <code>CROSSLAB_MOBILE_PORT=8444</code> {t("ក្នុង server/.env រួចបើក server ឡើងវិញ។ មើល README សម្រាប់ certificate។", "in server/.env and restart the server. The README explains the certificate.")}</>} /> },
            { key: "zip", label: t("ដំឡើងដោយដៃ", "By hand"), children: <><p>{t("ត្រូវការ Python 3.9 ឡើងទៅ។ ទាញយក ពន្លា រួចដំណើរការក្នុង folder នោះ (Windows ប្រើ py ជំនួស sudo python3)៖", "Needs Python 3.9 or newer. Download, unzip and run this in that folder (on Windows use py instead of sudo python3):")}</p><Button icon={<DownloadOutlined />} href="/api/agent-installer">crosslab-agent.zip</Button><Cmd text={`sudo python3 install.py ${made.args}${flag}`} /></> },
          ]} />
        </>
      )}
    </Modal>
  );
}
