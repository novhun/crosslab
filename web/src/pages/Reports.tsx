import { FileExcelOutlined, FilePdfOutlined } from "@ant-design/icons";
import { Button, DatePicker, Popconfirm, Space, Tag, Tooltip } from "antd";
import dayjs from "dayjs";
import { useState } from "react";
import { Link } from "react-router-dom";
import { t, useAct, useGet, when, type Row } from "../lib";
import { Badge, Grid, Head, useCan } from "../ui";

export default function Reports() {
  const { data, isLoading } = useGet<Row[]>("/reports");
  const [range, setRange] = useState<[dayjs.Dayjs, dayjs.Dayjs]>([dayjs().subtract(6, "day"), dayjs()]);
  const make = useAct();
  const act = useAct();
  const admin = useCan("admin");
  const day = (v: string) => dayjs(v).format("DD/MM/YYYY");
  return (
    <>
      <Head title={t("របាយការណ៍", "Reports")} sub={t("ម៉ាស៊ីន ការជូនដំណឹង ផលិតភាព ឯកសារចេញក្រៅ និងសំណើជំនួយ ជា PDF និង Excel", "Machines, alerts, productivity, files copied out and tickets, as PDF and Excel")}>
        {admin && <Link to="/settings?tab=reports"><Button>{t("កាលវិភាគ", "Schedule")}</Button></Link>}
      </Head>
      <Grid search={false} loading={isLoading} dataSource={data} extra={<>
        <DatePicker.RangePicker value={range} allowClear={false} format="DD/MM/YYYY" onChange={(v) => v?.[0] && v[1] && setRange([v[0], v[1]])} presets={[{ label: t("ថ្ងៃនេះ", "Today"), value: [dayjs(), dayjs()] }, { label: t("៧ ថ្ងៃ", "7 days"), value: [dayjs().subtract(6, "day"), dayjs()] }, { label: t("ខែនេះ", "This month"), value: [dayjs().startOf("month"), dayjs()] }]} />
        <Button type="primary" loading={make.isPending} onClick={() => make.mutate({ path: "/reports", body: { start: range[0].format("YYYY-MM-DD"), end: range[1].format("YYYY-MM-DD") }, ok: t("បានបង្កើត", "Report made") })}>{t("បង្កើតរបាយការណ៍", "Make a report")}</Button>
      </>} columns={[
        { title: t("រយៈពេល", "Period"), render: (_, r) => (r.start === r.end ? day(r.start) : `${day(r.start)} – ${day(r.end)}`) }, { title: t("ប្រភេទ", "Type"), dataIndex: "kind", render: (v) => <Badge v={v} /> },
        { title: t("បង្កើត", "Made"), dataIndex: "created_at", render: when }, { title: t("ដោយ", "By"), dataIndex: "created_by", render: (v) => (v === "schedule" ? t("កាលវិភាគ", "Schedule") : v) },
        { title: "Email", dataIndex: "delivery", render: (v: string) => (!v ? "–" : v === "sent" ? <Tag color="green">{t("បានផ្ញើ", "Sent")}</Tag> : <Tooltip title={v}><Tag color="red">{t("ផ្ញើមិនបាន", "Not sent")}</Tag></Tooltip>) },
        { align: "right", render: (_, r) => (
          <Space>
            <Button size="small" icon={<FilePdfOutlined />} href={`/api/reports/${r.id}/pdf`}>PDF</Button>
            <Button size="small" icon={<FileExcelOutlined />} href={`/api/reports/${r.id}/xlsx`}>Excel</Button>
            {admin && <Popconfirm title={t("ផ្ញើតាម Email ទៅអ្នកទទួលក្នុងការកំណត់?", "Email it to the recipients in Settings?")} onConfirm={() => act.mutate({ path: `/reports/${r.id}/send`, ok: t("បានផ្ញើ", "Sent") })}><Button size="small">{t("ផ្ញើ", "Send")}</Button></Popconfirm>}
            {admin && <Popconfirm title={t("លុបមែនទេ?", "Delete this?")} onConfirm={() => act.mutate({ path: `/reports/${r.id}`, method: "DELETE", ok: t("បានលុប", "Deleted") })}><Button size="small" danger>{t("លុប", "Delete")}</Button></Popconfirm>}
          </Space>) },
      ]} />
    </>
  );
}
