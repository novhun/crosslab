import { PlusOutlined } from "@ant-design/icons";
import { Button, Descriptions, Drawer, Form, Input, Select, Space } from "antd";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { bytes, useAct, useGet, when, type Row } from "../lib";
import { Badge, FormModal, Grid, Head, label, useCan } from "../ui";
import { page } from "../i18n";
import { Shot } from "./Device";

const t = page("tickets");

export default function Tickets() {
  const { data, isLoading } = useGet<Row[]>("/tickets");
  const [id, setId] = useState<number | null>(null);
  const [add, setAdd] = useState(false);
  const act = useAct();
  const operator = useCan("operator");
  const row = data?.find((x) => x.id === id);
  const [form] = Form.useForm();
  useEffect(() => { if (row) form.setFieldsValue(row); }, [id]);
  const info = row?.device_info;
  const pick = (v: string[]) => v.map((x) => ({ value: x, label: label(x) }));
  return (
    <>
      <Head title={t("it_support_tickets")} sub={t("people_send_these_from_the")}>{operator && <Button type="primary" icon={<PlusOutlined />} onClick={() => setAdd(true)}>{t("new_ticket")}</Button>}</Head>
      <Grid loading={isLoading} dataSource={data} onRow={(r) => ({ onClick: () => setId(r.id), style: { cursor: "pointer" } })} columns={[
        { title: "#", dataIndex: "id" }, { title: t("problem"), dataIndex: "title", render: (v, r) => <Button type="link" style={{ padding: 0 }} onClick={() => setId(r.id)}>{v}</Button> }, { title: t("reporter"), dataIndex: "reporter" }, { title: t("machine"), dataIndex: "device" },
        { title: t("priority"), dataIndex: "priority", render: (v) => <Badge v={v} /> }, { title: t("status"), dataIndex: "status", render: (v) => <Badge v={v} /> }, { title: t("assigned_to"), dataIndex: "assigned_to" }, { title: t("created"), dataIndex: "created_at", render: when },
      ]} />
      <Drawer open={!!row} onClose={() => setId(null)} size={560} title={row && `#${row.id} ${row.title}`}>
        {row && <>
          <p style={{ whiteSpace: "pre-wrap" }}>{row.description || t("no_details")}</p>
          {info && <Descriptions size="small" bordered column={1} style={{ marginBottom: 16 }} items={[
            { label: t("machine"), children: <Link to={`/devices/${row.device_id}`}>{info.hostname}</Link> }, { label: "IP", children: info.ip }, { label: t("system"), children: info.os }, { label: "CPU / RAM", children: `${info.cpu ?? "–"} / ${bytes(info.ram_total)}` },
            { label: t("at_that_moment"), children: `CPU ${Math.round(info.metrics?.cpu ?? 0)}% · RAM ${Math.round(info.metrics?.mem ?? 0)}%` },
          ]} />}
          {row.screenshot_id && operator && <div style={{ marginBottom: 16 }}><Shot key={row.screenshot_id} id={row.screenshot_id} /></div>}
          <Form form={form} layout="vertical" disabled={!operator} onFinish={(v) => act.mutate({ path: `/tickets/${row.id}`, method: "PUT", body: { ...row, ...v } }, { onSuccess: () => setId(null) })}>
            <Space size="large" wrap>
              <Form.Item name="status" label={t("status")}><Select style={{ width: 170 }} options={pick(["open", "in_progress", "closed"])} /></Form.Item>
              <Form.Item name="priority" label={t("priority")}><Select style={{ width: 140 }} options={pick(["high", "normal", "low"])} /></Form.Item>
            </Space>
            <Form.Item name="assigned_to" label={t("assigned_to")}><Input /></Form.Item>
            <Button type="primary" htmlType="submit" loading={act.isPending}>{t("save")}</Button>
          </Form>
        </>}
      </Drawer>
      <FormModal title={t("new_ticket")} row={add ? {} : null} onClose={() => setAdd(false)} onSave={(v) => act.mutateAsync({ path: "/tickets", body: v })} fields={[{ name: "title", label: t("problem"), required: true }, { name: "description", label: t("details"), type: "area", initial: "" }, { name: "priority", label: t("priority"), type: "select", options: ["high", "normal", "low"], initial: "normal" }]} />
    </>
  );
}
