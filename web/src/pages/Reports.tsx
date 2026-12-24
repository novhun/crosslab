import { FileExcelOutlined, FilePdfOutlined } from "@ant-design/icons";
import { Button, DatePicker, Popconfirm, Space, Tag, Tooltip } from "antd";
import dayjs from "dayjs";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useAct, useGet, when, type Row } from "../lib";
import { page } from "../i18n";
import { Badge, Grid, Head, useCan } from "../ui";

const t = page("reports");

export default function Reports() {
  const { data, isLoading } = useGet<Row[]>("/reports");
  const [range, setRange] = useState<[dayjs.Dayjs, dayjs.Dayjs]>([dayjs().subtract(6, "day"), dayjs()]);
  const make = useAct();
  const act = useAct();
  const admin = useCan("admin");
  const day = (v: string) => dayjs(v).format("DD/MM/YYYY");
  return (
    <>
      <Head title={t("reports")} sub={t("machines_alerts_productivity_files")}>
        {admin && <Link to="/settings?tab=reports"><Button>{t("schedule")}</Button></Link>}
      </Head>
      <Grid search={false} loading={isLoading} dataSource={data} extra={<>
        <DatePicker.RangePicker value={range} allowClear={false} format="DD/MM/YYYY" onChange={(v) => v?.[0] && v[1] && setRange([v[0], v[1]])} presets={[{ label: t("today"), value: [dayjs(), dayjs()] }, { label: t("7_days"), value: [dayjs().subtract(6, "day"), dayjs()] }, { label: t("this_month"), value: [dayjs().startOf("month"), dayjs()] }]} />
        <Button type="primary" loading={make.isPending} onClick={() => make.mutate({ path: "/reports", body: { start: range[0].format("YYYY-MM-DD"), end: range[1].format("YYYY-MM-DD") }, ok: t("report_made") })}>{t("make_a_report")}</Button>
      </>} columns={[
        { title: t("period"), render: (_, r) => (r.start === r.end ? day(r.start) : `${day(r.start)} – ${day(r.end)}`) }, { title: t("type"), dataIndex: "kind", render: (v) => <Badge v={v} /> },
        { title: t("made"), dataIndex: "created_at", render: when }, { title: t("by"), dataIndex: "created_by", render: (v) => (v === "schedule" ? t("schedule") : v) },
        { title: "Email", dataIndex: "delivery", render: (v: string) => (!v ? "–" : v === "sent" ? <Tag color="green">{t("sent_2")}</Tag> : <Tooltip title={v}><Tag color="red">{t("not_sent")}</Tag></Tooltip>) },
        { align: "right", render: (_, r) => (
          <Space>
            <Button size="small" icon={<FilePdfOutlined />} href={`/api/reports/${r.id}/pdf`}>PDF</Button>
            <Button size="small" icon={<FileExcelOutlined />} href={`/api/reports/${r.id}/xlsx`}>Excel</Button>
            {admin && <Popconfirm title={t("email_it_to_the_recipients_in")} onConfirm={() => act.mutate({ path: `/reports/${r.id}/send`, ok: t("sent_2") })}><Button size="small">{t("send")}</Button></Popconfirm>}
            {admin && <Popconfirm title={t("delete_this")} onConfirm={() => act.mutate({ path: `/reports/${r.id}`, method: "DELETE", ok: t("deleted") })}><Button size="small" danger>{t("delete")}</Button></Popconfirm>}
          </Space>) },
      ]} />
    </>
  );
}
