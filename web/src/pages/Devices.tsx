import { AppstoreOutlined, DesktopOutlined, DownloadOutlined, EditOutlined, LockOutlined, PlusOutlined, RadarChartOutlined, UnorderedListOutlined, UnlockOutlined, UserOutlined } from "@ant-design/icons";
import { Alert, App, Badge as Dot, Button, Checkbox, Form, InputNumber, Modal, Popconfirm, Progress, QRCode, Segmented, Select, Space, Tabs, Tag, Typography } from "antd";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, bytes, useAct, useGet, when, type Row } from "../lib";
import { DepartmentSelect, FormModal, Grid, Head, OsIcon, OsLabel, useCan } from "../ui";
import { page } from "../i18n";
import { JobModal } from "./Jobs";
import { LiveScreenModal, ScreenTile, type LiveSession } from "./LiveScreen";
import { People, SeatingModal } from "./Seating";

const t = page("devices");
const tr = page("remote");

export const Online = ({ d }: { d: Row }) => <Dot status={d.revoked ? "error" : d.online ? "success" : "default"} text={d.revoked ? t("revoked") : d.online ? "Online" : "Offline"} />;

export default function Devices() {
  const { data, isLoading } = useGet<Row[]>("/devices");
  const [params, setParams] = useSearchParams();
  const [picked, setPicked] = useState<string[]>([]);
  const [job, setJob] = useState(false);
  const [seating, setSeating] = useState<Row[] | null>(null);
  const [dept, setDept] = useState<number | null>(null);
  const [state, setState] = useState<string>();
  const [view, setView] = useState<"table" | "screens">("table");
  const [watchTarget, setWatchTarget] = useState<Row | null>(null);
  const [modalLive, setModalLive] = useState<{ device: Row; session: LiveSession } | null>(null);
  const [tileSessions, setTileSessions] = useState<Record<string, LiveSession>>({});
  const admin = useCan("admin");
  const operator = useCan("operator");
  const act = useAct();
  const { modal, message } = App.useApp();
  const startLive = async (d: Row, reason: string) => {
    try {
      const s = (await api(`/devices/${d.id}/remote`, "POST", { kind: "screen", reason })) as LiveSession;
      if (view === "screens") setTileSessions((prev) => ({ ...prev, [d.id]: s }));
      else setModalLive({ device: d, session: s });
    } catch (e) {
      message.error((e as Error).message, 6);
      throw e;
    }
  };
  const find = async () => {
    const r = await act.mutateAsync({ path: "/devices/find", ok: () => "" }).catch(() => null);
    if (!r || r.asking) return;  // shown on the page
    if (!data?.some((d) => d.kind === "agent" && !d.revoked)) return void modal.info({ title: t("list_empty"), content: t("list_empty_help") });
    const back = r.reconnected.length > 0 && <p>{t("machines_back", { n: r.reconnected.length, names: r.reconnected.join(", ") })}</p>;
    if (!r.missing.length) modal.success({ title: t("all_connected"), content: back });
    else modal.info({ title: back ? t("find_missing") : t("none_answered"), content: <>{back}<p>Offline: {r.missing.join(", ")}</p><p>{t("none_answered_help")}</p></> });
  };
  const rows = data?.filter((d) => (!dept || d.department_id === dept) && (!state || (state === "online" ? d.online : state === "offline" ? !d.online : d.isolated)));
  const computers = (data ?? []).filter((d) => picked.includes(d.id) && d.kind === "agent");
  const pct = (v?: number) => (v == null ? "–" : <Progress percent={Math.round(v)} size="small" status={v > 90 ? "exception" : "normal"} style={{ width: 110, margin: 0 }} />);
  return (
    <>
      <Head title={t("machines")}>
        {operator && picked.length > 0 && <Button onClick={() => setJob(true)}>{t("run_on_machines", { n: picked.length })}</Button>}
        {admin && picked.length > 0 && <Button icon={<UserOutlined />} disabled={!computers.length} onClick={() => setSeating(computers)}>{t("users_and_sign_in")}</Button>}
        {operator && <Button icon={<RadarChartOutlined />} loading={act.isPending} onClick={find}>{t("find_missing")}</Button>}
        {admin && <Button type="primary" icon={<PlusOutlined />} onClick={() => setParams({ add: "1" })}>{t("add_machines")}</Button>}
      </Head>
      {admin && <Rejoin />}
      {view === "screens" && operator ? (
        <>
          <Space wrap style={{ marginBottom: 12 }}>
            <Segmented value={view} onChange={(v) => setView(v as "table" | "screens")} options={[{ value: "table", icon: <UnorderedListOutlined />, label: t("view_table") }, { value: "screens", icon: <AppstoreOutlined />, label: t("view_screens") }]} />
            <DepartmentSelect value={dept} onChange={setDept} />
            <Select allowClear placeholder={t("status")} style={{ width: 170 }} value={state} onChange={setState} options={[{ value: "online", label: "Online" }, { value: "offline", label: "Offline" }, { value: "isolated", label: t("isolated") }]} />
          </Space>
          <div className="screen-grid">
            {(rows ?? []).map((d) => (
              <ScreenTile
                key={d.id}
                device={d}
                session={tileSessions[d.id]}
                canWatch={operator}
                onWatch={(target) => setWatchTarget(target)}
                onStop={(id) => setTileSessions((prev) => { const next = { ...prev }; delete next[id]; return next; })}
              />
            ))}
          </div>
        </>
      ) : (
      <Grid loading={isLoading} dataSource={rows} rowSelection={operator ? { selectedRowKeys: picked, onChange: (k) => setPicked(k as string[]) } : undefined}
        extra={<>{operator && <Segmented value={view} onChange={(v) => setView(v as "table" | "screens")} options={[{ value: "table", icon: <UnorderedListOutlined />, label: t("view_table") }, { value: "screens", icon: <AppstoreOutlined />, label: t("view_screens") }]} />}<DepartmentSelect value={dept} onChange={setDept} /><Select allowClear placeholder={t("status")} style={{ width: 170 }} value={state} onChange={setState} options={[{ value: "online", label: "Online" }, { value: "offline", label: "Offline" }, { value: "isolated", label: t("isolated") }]} /></>}
        columns={[
          { title: t("name"), dataIndex: "name", sorter: (a, b) => a.name.localeCompare(b.name), render: (v, d) => <Space><Link to={`/devices/${d.id}`}>{v}</Link>{d.isolated && <Tag color="red">{t("isolated")}</Tag>}{d.kind === "mobile" ? <Tag color="purple">{t("phone")}</Tag> : !d.enforcing && <Tag>{t("observe_only")}</Tag>}</Space> },
          { title: t("status"), render: (_, d) => <Online d={d} /> },
          { title: "IP", dataIndex: "ip" },
          { title: t("system"), render: (_, d) => <OsLabel os={d.os} version={d.os_version} /> },
          { title: t("department"), dataIndex: "department", render: (v) => v ?? "–" },
          { title: t("user"), key: "people", render: (_, d) => <Space><People d={d} />{admin && d.kind === "agent" && <Button size="small" type="text" icon={<EditOutlined />} aria-label={`${t("users_and_sign_in")}: ${d.name}`} onClick={() => setSeating([d])} />}</Space> },
          { title: "Login", key: "signin", render: (_, d) => (d.kind !== "agent" ? "–" : d.signin ? <LockOutlined title={t("signin_on")} style={{ color: "var(--s1)" }} /> : <UnlockOutlined title={t("signin_off")} style={{ opacity: 0.45 }} />) },
          ...(operator ? [{ title: t("screen"), key: "screen", render: (_: unknown, d: Row) => (d.kind !== "agent" ? "–" : !d.online || d.revoked ? <Typography.Text type="secondary">{t("offline")}</Typography.Text> : <Button size="small" icon={<DesktopOutlined />} type={d.screen_live ? "primary" : "default"} onClick={() => setWatchTarget(d)}>{d.screen_live ? t("screen_in_use") : t("live")}</Button>) }] : []),
          { title: "CPU", render: (_, d) => pct(d.metrics?.cpu) },
          { title: "RAM", render: (_, d) => pct(d.metrics?.mem) },
          { title: "Disk", render: (_, d) => pct(d.metrics?.disks?.length ? Math.max(...d.metrics.disks.map((x: Row) => x.percent)) : undefined) },
          { title: t("last_seen"), dataIndex: "last_seen", render: when, sorter: (a, b) => (a.last_seen ?? "").localeCompare(b.last_seen ?? "") },
        ]} />
      )}
      <FormModal title={`${tr("remote_screen")}${watchTarget ? ` · ${watchTarget.name}` : ""}`} okText={tr("connect")} row={watchTarget ? {} : null} onClose={() => setWatchTarget(null)}
        fields={[{ name: "reason", label: tr("reason"), required: true, help: tr("screen_help") }]}
        onSave={async (v) => { if (watchTarget) await startLive(watchTarget, v.reason); }} />
      <LiveScreenModal device={modalLive?.device ?? null} session={modalLive?.session ?? null} onClose={() => setModalLive(null)} />
      {job && <JobModal deviceIds={picked} onClose={() => { setJob(false); setPicked([]); }} />}
      {seating && <SeatingModal devices={seating} onClose={() => setSeating(null)} />}
      {params.get("add") && admin && <AddMachines onClose={() => setParams({})} />}
    </>
  );
}

/** Deleted here, but the agent is still installed there and asks to come back. */
function Rejoin() {
  const { data } = useGet<Row[]>("/rejoin-requests");
  const act = useAct();
  if (!data?.length) return null;
  return (
    <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("asking_to_come_back")} description={<>
      <p>{t("asking_to_come_back_help")}</p>
      {data.map((r) => (
        <Space key={r.id} wrap style={{ display: "flex", marginTop: 8 }}>
          <b>{r.hostname}</b><span>{r.ip}</span><OsLabel os={r.os} version={r.os_version} /><Typography.Text type="secondary">{when(r.last_seen)}</Typography.Text>
          <Button size="small" type="primary" disabled={act.isPending} onClick={() => act.mutate({ path: `/rejoin-requests/${r.id}/accept`, ok: t("back_within_a_minute") })}>{t("connect_again")}</Button>
          <Popconfirm title={t("refuse_this_machine")} description={t("refuse_this_machine_help")} onConfirm={() => act.mutate({ path: `/rejoin-requests/${r.id}`, method: "DELETE" })}><Button size="small" danger disabled={act.isPending}>{t("refuse")}</Button></Popconfirm>
        </Space>))}
    </>} />
  );
}

const SYSTEMS: Record<string, string> = { windows: "Windows", macos: "macOS", linux: "Linux" };
const CHIPS: Record<string, string> = { "macos-arm64": "Apple silicon", "macos-x64": "Intel" };

function DesktopApps({ code }: { code: string }) {
  const { data } = useGet<Row[]>("/desktop-apps");
  if (data && !data.length) return <Alert type="info" showIcon title={t("no_desktop_apps")} />;
  return (
    <>
      <p>{t("desktop_app_help")}</p>
      <Space wrap>{data?.map((a) => <Button key={a.name} icon={<OsIcon os={a.os} size={16} />} href={`/api/desktop-apps/${a.name}`} title={a.name}>{SYSTEMS[a.os]} {CHIPS[`${a.os}-${a.arch}`] ?? a.arch} .{a.name.split(/-\w+\./).pop()} · {bytes(a.size)}</Button>)}</Space>
      <h4>{t("connection_code")}</h4>
      <Typography.Paragraph copyable={{ text: code }}><pre className="output">{code}</pre></Typography.Paragraph>
      <Typography.Text type="secondary">{t("desktop_app_unsigned")}</Typography.Text>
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
            { key: "app", label: t("desktop_app"), children: <DesktopApps code={made.args + flag} /> },
            { key: "win", label: <Space size={6}><OsIcon os="windows" size={14} />Windows</Space>, children: <><p>{t("windows_10_11_and_server_2019_or")}</p><Cmd text={observe ? made.commands.windows.replace(`-Token ${made.token}`, `-Token ${made.token} -NoEnforce`) : made.commands.windows} /></> },
            { key: "mac", label: <Space size={6}><OsIcon os="macos" size={14} />macOS</Space>, children: <><p>{t("macos_11_or_newer_apple_silicon")}</p><Cmd text={made.commands.unix + flag} /></> },
            { key: "linux", label: <Space size={6}><OsIcon os="linux" size={14} />Linux</Space>, children: <><p>Ubuntu, Debian, Mint, Fedora, RHEL, Rocky, openSUSE, Arch, Alpine, Raspberry Pi OS</p><Cmd text={made.commands.unix + flag} /><p>{t("without_curl")}</p><Cmd text={made.commands.unix_wget + flag} /></> },
            { key: "phone", label: t("phones_chromebooks"), children: made.commands.mobile ? <><p>{t("android_iphone_ipad_chromeos_scan")}</p><QRCode value={made.commands.mobile} size={200} /><p>{t("phones_can_ask_for_help_and")}</p></> : <Alert type="info" showIcon title={t("the_phone_page_is_off")} description={<>{t("set")} <code>CROSSLAB_MOBILE_PORT=8444</code> {t("in_server_env_and_restart_the")}</>} /> },
            { key: "zip", label: t("by_hand"), children: <><p>{t("needs_python_3_9_or_newer_download")}</p><Button icon={<DownloadOutlined />} href="/api/agent-installer">crosslab-agent.zip</Button><Cmd text={`sudo python3 install.py ${made.args}${flag}`} /></> },
          ]} />
        </>
      )}
    </Modal>
  );
}
