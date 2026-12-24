import { Button, Segmented } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { t, useAct, useGet, when, type Row } from "../lib";
import { Badge, Grid, Head, useCan } from "../ui";

export default function Alerts() {
  const [status, setStatus] = useState("open");
  const [picked, setPicked] = useState<number[]>([]);
  const { data, isLoading } = useGet<Row[]>(`/alerts?status=${status}`);
  const act = useAct();
  const operator = useCan("operator");
  const set = (s: string) => act.mutate({ path: "/alerts/status", body: { ids: picked, status: s } }, { onSuccess: () => setPicked([]) });
  return (
    <>
      <Head title={t("ការជូនដំណឹង", "Alerts")}>
        {picked.length > 0 && <><Button onClick={() => set("acknowledged")}>{t("ទទួលដឹង", "Acknowledge")}</Button><Button type="primary" onClick={() => set("resolved")}>{t("ដោះស្រាយរួច", "Resolve")}</Button></>}
      </Head>
      <Grid loading={isLoading} dataSource={data} rowSelection={operator ? { selectedRowKeys: picked, onChange: (k) => setPicked(k as number[]) } : undefined}
        extra={<Segmented value={status} onChange={(v) => { setStatus(v); setPicked([]); }} options={[{ value: "open", label: t("បើក", "Open") }, { value: "ack", label: t("បានទទួលដឹង", "Acknowledged") }, { value: "all", label: t("ទាំងអស់", "All") }]} />}
        columns={[
          { title: t("កម្រិត", "Severity"), dataIndex: "severity", render: (v) => <Badge v={v} /> }, { title: t("ប្រភេទ", "Type"), dataIndex: "type", render: (v) => <Badge v={v} /> },
          { title: t("ចំណងជើង", "Title"), dataIndex: "title", render: (v, r) => <>{r.device_id ? <Link to={`/devices/${r.device_id}`}>{v}</Link> : v}<div style={{ color: "var(--muted)", maxWidth: 560, whiteSpace: "normal" }}>{r.message}</div></> },
          { title: t("ចំនួនដង", "Count"), dataIndex: "count" }, { title: t("ពេលវេលា", "When"), dataIndex: "at", render: when }, { title: t("ស្ថានភាព", "Status"), dataIndex: "status", render: (v) => <Badge v={v} /> }, { title: t("ដោយ", "By"), dataIndex: "handled_by" },
        ]} />
    </>
  );
}
