import { PlusOutlined } from "@ant-design/icons";
import { Button, Descriptions, Drawer, Form, Input, Select, Space } from "antd";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { bytes, t, useAct, useGet, when, type Row } from "../lib";
import { Badge, FormModal, Grid, Head, label, useCan } from "../ui";
import { Shot } from "./Device";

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
      <Head title={t("សំណើជំនួយ IT", "IT support tickets")} sub={t("បុគ្គលិកផ្ញើពី Icon CrossLab នៅ System Tray", "People send these from the CrossLab tray icon")}>{operator && <Button type="primary" icon={<PlusOutlined />} onClick={() => setAdd(true)}>{t("បង្កើតសំណើ", "New ticket")}</Button>}</Head>
      <Grid loading={isLoading} dataSource={data} onRow={(r) => ({ onClick: () => setId(r.id), style: { cursor: "pointer" } })} columns={[
        { title: "#", dataIndex: "id" }, { title: t("បញ្ហា", "Problem"), dataIndex: "title", render: (v, r) => <Button type="link" style={{ padding: 0 }} onClick={() => setId(r.id)}>{v}</Button> }, { title: t("អ្នករាយការណ៍", "Reporter"), dataIndex: "reporter" }, { title: t("ម៉ាស៊ីន", "Machine"), dataIndex: "device" },
        { title: t("អាទិភាព", "Priority"), dataIndex: "priority", render: (v) => <Badge v={v} /> }, { title: t("ស្ថានភាព", "Status"), dataIndex: "status", render: (v) => <Badge v={v} /> }, { title: t("ទទួលខុសត្រូវ", "Assigned to"), dataIndex: "assigned_to" }, { title: t("បង្កើត", "Created"), dataIndex: "created_at", render: when },
      ]} />
      <Drawer open={!!row} onClose={() => setId(null)} size={560} title={row && `#${row.id} ${row.title}`}>
        {row && <>
          <p style={{ whiteSpace: "pre-wrap" }}>{row.description || t("គ្មានពិពណ៌នា", "No details")}</p>
          {info && <Descriptions size="small" bordered column={1} style={{ marginBottom: 16 }} items={[
            { label: t("ម៉ាស៊ីន", "Machine"), children: <Link to={`/devices/${row.device_id}`}>{info.hostname}</Link> }, { label: "IP", children: info.ip }, { label: t("ប្រព័ន្ធ", "System"), children: info.os }, { label: "CPU / RAM", children: `${info.cpu ?? "–"} / ${bytes(info.ram_total)}` },
            { label: t("ពេលរាយការណ៍", "At that moment"), children: `CPU ${Math.round(info.metrics?.cpu ?? 0)}% · RAM ${Math.round(info.metrics?.mem ?? 0)}%` },
          ]} />}
          {row.screenshot_id && operator && <div style={{ marginBottom: 16 }}><Shot key={row.screenshot_id} id={row.screenshot_id} /></div>}
          <Form form={form} layout="vertical" disabled={!operator} onFinish={(v) => act.mutate({ path: `/tickets/${row.id}`, method: "PUT", body: { ...row, ...v } }, { onSuccess: () => setId(null) })}>
            <Space size="large" wrap>
              <Form.Item name="status" label={t("ស្ថានភាព", "Status")}><Select style={{ width: 170 }} options={pick(["open", "in_progress", "closed"])} /></Form.Item>
              <Form.Item name="priority" label={t("អាទិភាព", "Priority")}><Select style={{ width: 140 }} options={pick(["high", "normal", "low"])} /></Form.Item>
            </Space>
            <Form.Item name="assigned_to" label={t("ទទួលខុសត្រូវ", "Assigned to")}><Input /></Form.Item>
            <Button type="primary" htmlType="submit" loading={act.isPending}>{t("រក្សាទុក", "Save")}</Button>
          </Form>
        </>}
      </Drawer>
      <FormModal title={t("បង្កើតសំណើ", "New ticket")} row={add ? {} : null} onClose={() => setAdd(false)} onSave={(v) => act.mutateAsync({ path: "/tickets", body: v })} fields={[{ name: "title", label: t("បញ្ហា", "Problem"), required: true }, { name: "description", label: t("ពិពណ៌នា", "Details"), type: "area", initial: "" }, { name: "priority", label: t("អាទិភាព", "Priority"), type: "select", options: ["high", "normal", "low"], initial: "normal" }]} />
    </>
  );
}
