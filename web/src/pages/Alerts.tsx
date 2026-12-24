import { Button, Segmented } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useAct, useGet, when, type Row } from "../lib";
import { page } from "../i18n";
import { Badge, Grid, Head, useCan } from "../ui";

const t = page("alerts");

export default function Alerts() {
  const [status, setStatus] = useState("open");
  const [picked, setPicked] = useState<number[]>([]);
  const { data, isLoading } = useGet<Row[]>(`/alerts?status=${status}`);
  const act = useAct();
  const operator = useCan("operator");
  const set = (s: string) => act.mutate({ path: "/alerts/status", body: { ids: picked, status: s } }, { onSuccess: () => setPicked([]) });
  return (
    <>
      <Head title={t("alerts")}>
        {picked.length > 0 && <><Button onClick={() => set("acknowledged")}>{t("acknowledge")}</Button><Button type="primary" onClick={() => set("resolved")}>{t("resolve")}</Button></>}
      </Head>
      <Grid loading={isLoading} dataSource={data} rowSelection={operator ? { selectedRowKeys: picked, onChange: (k) => setPicked(k as number[]) } : undefined}
        extra={<Segmented value={status} onChange={(v) => { setStatus(v); setPicked([]); }} options={[{ value: "open", label: t("open") }, { value: "ack", label: t("acknowledged") }, { value: "all", label: t("all") }]} />}
        columns={[
          { title: t("severity"), dataIndex: "severity", render: (v) => <Badge v={v} /> }, { title: t("type"), dataIndex: "type", render: (v) => <Badge v={v} /> },
          { title: t("title"), dataIndex: "title", render: (v, r) => <>{r.device_id ? <Link to={`/devices/${r.device_id}`}>{v}</Link> : v}<div style={{ color: "var(--muted)", maxWidth: 560, whiteSpace: "normal" }}>{r.message}</div></> },
          { title: t("count"), dataIndex: "count" }, { title: t("when"), dataIndex: "at", render: when }, { title: t("status"), dataIndex: "status", render: (v) => <Badge v={v} /> }, { title: t("by"), dataIndex: "handled_by" },
        ]} />
    </>
  );
}
