import { DownloadOutlined, SafetyCertificateOutlined } from "@ant-design/icons";
import { App, Button, Input, Space, Table, Tabs } from "antd";
import { useState } from "react";
import { api, useGet, when, type Row } from "../lib";
import { page } from "../i18n";
import { Head } from "../ui";
import RemoteSessions from "./RemoteSessions";

const t = page("audit");

export default function Audit() {
  const [page, setPage] = useState(1);
  const [actor, setActor] = useState("");
  const [action, setAction] = useState("");
  const { modal, message } = App.useApp();
  const q = `actor=${encodeURIComponent(actor)}&action=${encodeURIComponent(action)}`;
  const { data, isLoading } = useGet<Row>(`/audit?page=${page}&${q}`);
  const verify = async () => {
    try {
      const r = await api("/audit/verify");
      if (r.ok) modal.success({ title: t("the_log_is_intact"), content: t("entries_checked_none_edited_or", { n: r.checked }) });
      else modal.error({ title: t("the_log_was_changed"), content: t("starting_at_entry", { n: r.broken_at }) });
    } catch (e) {
      message.error((e as Error).message);
    }
  };
  return (
    <>
      <Head title={t("audit_log")} sub={t("who_did_what_to_which_machine_and")}>
        <Button icon={<SafetyCertificateOutlined />} onClick={verify}>{t("check_integrity")}</Button>
        <Button icon={<DownloadOutlined />} href={`/api/audit/export?${q}`}>CSV</Button>
      </Head>
      <Tabs items={[{ key: "log", label: t("audit_log"), children: <>
      <Space wrap style={{ marginBottom: 12 }}>
        <Input.Search allowClear placeholder={t("person")} onSearch={(v) => { setActor(v); setPage(1); }} />
        <Input.Search allowClear placeholder={t("action_e_g_device_isolate")} style={{ width: 260 }} onSearch={(v) => { setAction(v); setPage(1); }} />
      </Space>
      <Table<Row> rowKey="id" size="middle" loading={isLoading} dataSource={data?.rows} scroll={{ x: "max-content" }} pagination={{ current: page, pageSize: 50, total: data?.total, onChange: setPage, showSizeChanger: false }} expandable={{ rowExpandable: (r) => !!r.detail, expandedRowRender: (r) => <pre className="output">{JSON.stringify(r.detail, null, 2)}</pre> }}
        columns={[{ title: t("when"), dataIndex: "at", render: when }, { title: t("who"), dataIndex: "actor" }, { title: t("action"), dataIndex: "action" }, { title: t("target"), dataIndex: "target" }, { title: "IP", dataIndex: "ip" }]} />
      </> }, { key: "remote", label: t("remote_sessions"), children: <RemoteSessions /> }]} />
    </>
  );
}
