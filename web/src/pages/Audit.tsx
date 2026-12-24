import { DownloadOutlined, SafetyCertificateOutlined } from "@ant-design/icons";
import { App, Button, Input, Space, Table } from "antd";
import { useState } from "react";
import { api, t, useGet, when, type Row } from "../lib";
import { Head } from "../ui";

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
      if (r.ok) modal.success({ title: t("កំណត់ត្រាត្រឹមត្រូវ", "The log is intact"), content: t(`បានពិនិត្យ ${r.checked} ជួរ គ្មានការកែ ឬលុបទេ។`, `${r.checked} entries checked, none edited or deleted.`) });
      else modal.error({ title: t("កំណត់ត្រាត្រូវបានកែប្រែ", "The log was changed"), content: t(`ចាប់ពីជួរលេខ ${r.broken_at}`, `Starting at entry ${r.broken_at}`) });
    } catch (e) {
      message.error((e as Error).message);
    }
  };
  return (
    <>
      <Head title={t("កំណត់ត្រាសវនកម្ម", "Audit log")} sub={t("អ្នកណាធ្វើអ្វី លើម៉ាស៊ីនណា នៅពេលណា", "Who did what, to which machine, and when")}>
        <Button icon={<SafetyCertificateOutlined />} onClick={verify}>{t("ពិនិត្យភាពត្រឹមត្រូវ", "Check integrity")}</Button>
        <Button icon={<DownloadOutlined />} href={`/api/audit/export?${q}`}>CSV</Button>
      </Head>
      <Space wrap style={{ marginBottom: 12 }}>
        <Input.Search allowClear placeholder={t("ឈ្មោះអ្នកធ្វើ", "Person")} onSearch={(v) => { setActor(v); setPage(1); }} />
        <Input.Search allowClear placeholder={t("សកម្មភាព ឧ. device.isolate", "Action, e.g. device.isolate")} style={{ width: 260 }} onSearch={(v) => { setAction(v); setPage(1); }} />
      </Space>
      <Table<Row> rowKey="id" size="middle" loading={isLoading} dataSource={data?.rows} scroll={{ x: "max-content" }} pagination={{ current: page, pageSize: 50, total: data?.total, onChange: setPage, showSizeChanger: false }} expandable={{ rowExpandable: (r) => !!r.detail, expandedRowRender: (r) => <pre className="output">{JSON.stringify(r.detail, null, 2)}</pre> }}
        columns={[{ title: t("ពេលវេលា", "When"), dataIndex: "at", render: when }, { title: t("អ្នកធ្វើ", "Who"), dataIndex: "actor" }, { title: t("សកម្មភាព", "Action"), dataIndex: "action" }, { title: t("លើ", "Target"), dataIndex: "target" }, { title: "IP", dataIndex: "ip" }]} />
    </>
  );
}
