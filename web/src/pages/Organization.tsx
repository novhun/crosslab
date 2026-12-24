import { EditOutlined, PlusOutlined } from "@ant-design/icons";
import { Button, Tabs } from "antd";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { speed, useAct, useGet, when, type Row } from "../lib";
import { page } from "../i18n";
import ComputerUsers from "./ComputerUsers";
import { On, Badge, Crud, FormModal, Grid, Head, useCan } from "../ui";

const t = page("organization");

export default function Organization() {
  const admin = useCan("admin");
  const { data } = useGet<Row[]>("/users", { enabled: admin });
  const [params, setParams] = useSearchParams();
  const act = useAct();
  const [row, setRow] = useState<Row | null>(null);
  return (
    <>
      <Head title={t("departments_users")} />
      <Tabs activeKey={params.get("tab") ?? "c"} onChange={(k) => setParams({ tab: k })} items={[
        { key: "c", label: t("computer_users"), children: <ComputerUsers /> }, ...(admin ? [
        { key: "d", label: t("departments"), children: <Crud path="/departments" title={t("department")} columns={[{ title: t("name"), dataIndex: "name" }, { title: t("description"), dataIndex: "description" }, { title: t("download_limit"), dataIndex: "limit_down", render: speed }, { title: t("upload_limit"), dataIndex: "limit_up", render: speed }]} fields={[{ name: "name", label: t("name"), required: true }, { name: "description", label: t("description"), initial: "" }, { name: "limit_down", label: t("download_limit_per_machine_kbps"), type: "number", min: 0, initial: 0, help: t("5000_5_mbps_0_no_limit_needs_the") }, { name: "limit_up", label: t("upload_limit_per_machine_kbps"), type: "number", min: 0, initial: 0 }]} /> },
        { key: "u", label: t("dashboard_users"), children: <Grid dataSource={data} extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => setRow({})}>{t("add")}</Button>} columns={[
          { title: t("username"), dataIndex: "username" }, { title: t("full_name"), dataIndex: "full_name" }, { title: t("role"), dataIndex: "role", render: (v) => <Badge v={v} /> }, { title: "2FA", dataIndex: "totp_enabled", render: (v) => <On v={v} /> }, { title: t("last_sign_in"), dataIndex: "last_login", render: when }, { title: t("status"), dataIndex: "is_active", render: (v) => <On v={v} /> }, { render: (_, r) => <Button size="small" icon={<EditOutlined />} aria-label={t("edit")} onClick={() => setRow(r)} /> },
        ]} /> },
      ] : [])]} />
      <FormModal title={t("user")} row={row} onClose={() => setRow(null)} onSave={(v) => act.mutateAsync({ path: row?.id ? `/users/${row.id}` : "/users", method: row?.id ? "PUT" : "POST", body: v })} fields={[
        { name: "username", label: t("username"), required: true, help: row?.id ? t("cannot_be_changed") : undefined }, { name: "full_name", label: t("full_name"), initial: "" },
        { name: "role", label: t("role"), type: "select", options: ["admin", "operator", "auditor", "manager", "viewer"], initial: "viewer", help: t("operators_control_machines") },
        { name: "password", label: t("password"), type: "password", required: !row?.id, initial: "", help: row?.id ? t("empty_keep_the_current_one") : t("at_least_10_characters") }, { name: "is_active", label: t("active"), type: "switch", initial: true },
      ]} />
    </>
  );
}
