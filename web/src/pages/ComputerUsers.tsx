import { CheckOutlined, ClockCircleOutlined, CloseOutlined, LogoutOutlined } from "@ant-design/icons";
import { Alert, Button, InputNumber, Modal, Popconfirm, Space, Tabs, Tag } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { page } from "../i18n";
import { duration, useAct, useGet, when, type Row } from "../lib";
import { days, FormModal, Grid, useCan, useDepartments, type Field } from "../ui";
import { Section } from "./Settings";

const t = page("computer_users");
const WHY: Record<string, string> = { disabled: t("why_disabled"), expired: t("why_expired"), not_today: t("why_not_today"), too_early: t("why_too_early"), hours_over: t("why_hours_over"), used_up: t("why_used_up"), not_here: t("why_not_here"), signed_out: t("why_signed_out"), elsewhere: t("why_elsewhere"), by_it: t("why_by_it"), midnight: t("why_midnight"), lost: t("why_lost") };
const REQUEST: Record<string, [string, string]> = { pending: ["gold", t("waiting")], approved: ["green", t("approved")], denied: ["red", t("denied")], expired: ["default", t("not_answered")] };
const minutes = (s: number) => duration(Math.floor(s / 60) * 60);

export default function ComputerUsers() {
  const { data, isLoading } = useGet<Row>("/computer-users");
  const requests = useGet<Row[]>("/time-requests").data ?? [];
  const sessions = useGet<Row[]>("/seat-sessions");
  const choices = useGet<Row>("/app-choices").data;
  const [row, setRow] = useState<Row | null>(null);
  const [give, setGive] = useState<Row | null>(null);
  const act = useAct();
  const dept = useDepartments();
  const admin = useCan("admin");
  const operator = useCan("operator");
  const waiting = requests.filter((r) => r.status === "pending");
  const signin = data?.signin;
  const fields: Field[] = [
    { name: "username", label: t("username"), required: true, help: t("username_help") }, { name: "full_name", label: t("full_name"), initial: "" }, { name: "department_id", label: t("department"), type: "department" },
    { name: "password", label: row?.id ? t("new_password") : t("first_password"), type: "password", required: !row?.id, initial: "", help: row?.id ? t("empty_keeps_it") : t("at_least_8") }, { name: "must_change", label: t("must_change"), type: "switch", initial: true },
    { name: "minutes_per_day", label: t("minutes_per_day"), type: "number", min: 0, max: 1440, initial: 0, help: t("minutes_per_day_help") },
    { name: "days", label: t("days"), type: "days", initial: "0,1,2,3,4,5,6" }, { name: "start_time", label: t("from"), type: "time" }, { name: "end_time", label: t("until"), type: "time", help: t("hours_help") },
    { name: "expires_on", label: t("expires_on"), help: t("expires_help") }, { name: "is_active", label: t("active"), type: "switch", initial: true },
    { name: "apps_only", label: t("only_these_apps"), type: "switch", initial: false, help: t("only_these_apps_help") }, { name: "apps", label: t("allowed_apps"), type: "tags", options: [...(choices?.catalog ?? []), ...(choices?.seen ?? [])], initial: [], help: t("allowed_apps_help") },
  ];
  const answer = (r: Row, n: number) => act.mutate({ path: `/time-requests/${r.id}`, body: { minutes: n }, ok: n ? t("time_given") : t("denied") });
  return (
    <>
      {signin && !signin.enabled && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("sign_in_is_off")} description={t("sign_in_is_off_help")} />}
      <Tabs type="card" size="small" items={[
        { key: "users", label: t("accounts"), children: <Grid loading={isLoading} dataSource={data?.users} extra={admin && <Button type="primary" onClick={() => setRow({})}>{t("add_account")}</Button>} columns={[
          { title: t("username"), dataIndex: "username", sorter: (a, b) => a.username.localeCompare(b.username), render: (v, r) => <Space>{v}{!r.is_active && <Tag>{t("why_disabled")}</Tag>}{r.must_change && <Tag color="gold">{t("first_password")}</Tag>}</Space> },
          { title: t("full_name"), dataIndex: "full_name" }, { title: t("department"), dataIndex: "department_id", render: (v) => (v ? dept.name(v) : "–") },
          { title: t("hours"), render: (_, r) => <>{days(r.days)}<br />{r.start_time || r.end_time ? `${r.start_time ?? "00:00"} – ${r.end_time ?? "24:00"}` : t("all_day")}</> },
          { title: t("used_today"), dataIndex: "used", sorter: (a, b) => a.used - b.used, render: (v, r) => `${minutes(v)}${r.minutes_per_day ? ` / ${minutes(r.minutes_per_day * 60 + r.extra)}` : ""}` },
          { title: t("left"), render: (_, r) => (r.why ? <Tag color="red">{WHY[r.why] ?? r.why}</Tag> : r.remaining == null ? t("no_limit") : minutes(r.remaining)) },
          { title: t("apps"), dataIndex: "apps", render: (v, r) => (r.apps_only ? <Space size={4} wrap style={{ maxWidth: 260 }}>{v.map((a: string) => <Tag key={a} style={{ margin: 0 }}>{a}</Tag>)}</Space> : t("all_apps")) },
          { title: t("signed_in_at"), dataIndex: "device", render: (v, r) => (v ? <Link to={`/devices/${r.device_id}`}>{v}</Link> : "–") },
          ...(operator ? [{ key: "actions", align: "right" as const, fixed: "right" as const, render: (_: any, r: Row) => (
            <Space>
              <Button size="small" icon={<ClockCircleOutlined />} onClick={() => setGive({ user: r, minutes: 30 })}>{t("give_time")}</Button>
              {r.device && <Popconfirm title={t("sign_them_out")} onConfirm={() => act.mutate({ path: `/computer-users/${r.id}/sign-out`, ok: t("why_signed_out") })}><Button size="small" icon={<LogoutOutlined />} aria-label={t("sign_out")} title={t("sign_out")} /></Popconfirm>}
              {admin && <Button size="small" onClick={() => setRow(r)}>{t("edit")}</Button>}
              {admin && <Popconfirm title={t("delete_account")} onConfirm={() => act.mutate({ path: `/computer-users/${r.id}`, method: "DELETE", ok: t("deleted") })}><Button size="small" danger>{t("delete")}</Button></Popconfirm>}
            </Space>) }] : []),
        ]} /> },
        { key: "requests", label: <>{t("requests")}{waiting.length > 0 && <Tag color="red" style={{ marginInlineStart: 8, marginInlineEnd: 0 }}>{waiting.length}</Tag>}</>, children: <Grid dataSource={requests} columns={[
          { title: t("when"), dataIndex: "created_at", render: when }, { title: t("full_name"), dataIndex: "user" }, { title: t("machine"), dataIndex: "device", render: (v) => v ?? "–" }, { title: t("asked"), dataIndex: "minutes", render: (v) => duration(v * 60) }, { title: t("reason"), dataIndex: "reason" },
          { title: t("status"), dataIndex: "status", render: (v, r) => <Space><Tag color={REQUEST[v]?.[0]}>{REQUEST[v]?.[1] ?? v}</Tag>{r.granted > 0 && duration(r.granted * 60)}{r.decided_by && <span className="stat-label">{r.decided_by}</span>}</Space> },
          { align: "right", render: (_, r) => operator && r.status === "pending" && <Space>
            <Button size="small" type="primary" icon={<CheckOutlined />} onClick={() => answer(r, r.minutes)}>{t("give_n", { n: r.minutes })}</Button>
            <Button size="small" onClick={() => setGive({ request: r, minutes: r.minutes })}>{t("other_amount")}</Button>
            <Button size="small" danger icon={<CloseOutlined />} onClick={() => answer(r, 0)}>{t("deny")}</Button>
          </Space> },
        ]} /> },
        { key: "sessions", label: t("history"), children: <Grid loading={sessions.isLoading} dataSource={sessions.data} columns={[
          { title: t("from"), dataIndex: "started_at", render: when }, { title: t("until"), dataIndex: "ended_at", render: (v) => (v ? when(v) : <Tag color="green">{t("now")}</Tag>) }, { title: t("full_name"), dataIndex: "user" }, { title: t("machine"), dataIndex: "device" }, { title: t("used"), dataIndex: "seconds", render: minutes }, { title: t("ended_because"), dataIndex: "end_reason", render: (v) => WHY[v] ?? v },
        ]} /> },
        ...(admin && signin ? [{ key: "settings", label: t("sign_in_settings"), children: <Section name="signin" title={t("sign_in_settings")} note={t("sign_in_note")} values={signin} fields={[
          { name: "enabled", label: t("require_sign_in"), type: "switch" }, { name: "department_id", label: t("only_department"), type: "department" },
          { name: "offline", label: t("when_offline"), type: "select", options: [{ value: "open", label: t("offline_open") }, { value: "locked", label: t("offline_locked") }] },
        ]} /> }] : []),
      ]} />
      <FormModal title={row?.id ? t("edit_account") : t("add_account")} row={row && { ...row, password: "" }} fields={fields} onClose={() => setRow(null)}
        onSave={(v) => act.mutateAsync({ path: row?.id ? `/computer-users/${row.id}` : "/computer-users", method: row?.id ? "PUT" : "POST", body: v })} />
      <Modal open={!!give} title={give?.request ? give.request.user : give?.user?.full_name || give?.user?.username} okText={t("give_time")} cancelText={t("cancel")} onCancel={() => setGive(null)} confirmLoading={act.isPending}
        onOk={() => act.mutateAsync({ path: give!.request ? `/time-requests/${give!.request.id}` : `/computer-users/${give!.user.id}/time`, body: { minutes: give!.minutes }, ok: t("time_given") }).then(() => setGive(null), () => null)}>
        <p>{t("give_help")}</p>
        <Space wrap><InputNumber min={1} max={720} value={give?.minutes} onChange={(v) => setGive({ ...give, minutes: v ?? 1 })} aria-label={t("minutes")} /> {t("minutes")} {[15, 30, 60, 120].map((n) => <Button key={n} size="small" onClick={() => setGive({ ...give, minutes: n })}>{n}</Button>)}</Space>
      </Modal>
    </>
  );
}
