import { Button, Tag } from "antd";
import { page } from "../i18n";
import { duration, useGet, when, type Row } from "../lib";
import { Grid } from "../ui";

const t = page("remote");

export default function RemoteSessions() {
  const { data, isLoading } = useGet<Row[]>("/remote-sessions");
  const length = (r: Row) => (r.ended_at ? duration(Math.max(60, (Date.parse(r.ended_at) - Date.parse(r.created_at)) / 1000)) : "–");
  return (
    <Grid loading={isLoading} dataSource={data} columns={[
      { title: t("when"), dataIndex: "created_at", render: when }, { title: t("machine"), dataIndex: "device" }, { title: t("type"), dataIndex: "kind", render: (v) => (v === "terminal" ? t("remote_terminal") : t("remote_screen")) },
      { title: t("by"), dataIndex: "started_by" }, { title: t("reason"), dataIndex: "reason" }, { title: t("length"), render: (_, r) => (r.live ? <Tag color="green">{t("connected")}</Tag> : length(r)) }, { title: t("end_reason"), dataIndex: "end_reason" },
      { render: (_, r) => r.has_transcript && <Button size="small" href={`/api/remote-sessions/${r.id}/transcript`}>{t("transcript")}</Button> },
    ]} />
  );
}
