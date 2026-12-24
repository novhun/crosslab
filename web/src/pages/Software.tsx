import { Tabs, Tag, Tooltip } from "antd";
import { useGet, type Row } from "../lib";
import { page } from "../i18n";
import { AppName, Badge, Crud, Grid, Head, useDepartments } from "../ui";

const t = page("software");

export default function Software() {
  const { data, isLoading } = useGet<Row[]>("/software");
  const usage = useGet<Record<number, number>>("/license-usage").data ?? {};
  const dept = useDepartments();
  const bad = data?.filter((r) => r.unauthorized) ?? [];
  const cols = [
    { title: t("name"), dataIndex: "name", sorter: (a: Row, b: Row) => a.name.localeCompare(b.name), render: (v: string, r: Row) => <AppName name={v} icon={r.icon} /> }, { title: t("publisher"), dataIndex: "publisher" }, { title: t("software_machines"), dataIndex: "count", sorter: (a: Row, b: Row) => a.count - b.count, render: (v: number, r: Row) => <Tooltip title={r.devices.join(", ")}>{v}</Tooltip> }, { title: t("versions"), dataIndex: "versions", render: (v: string[]) => v.slice(0, 3).join(", ") + (v.length > 3 ? "…" : "") },
  ];
  return (
    <>
      <Head title={t("software_licenses")} />
      <Tabs items={[
        { key: "all", label: t("all_software"), children: <Grid rowKey="name" loading={isLoading} dataSource={data} columns={[...cols, { title: t("status"), render: (_, r) => r.unauthorized && <Tag color="red">{t("unauthorized")}: {r.unauthorized}</Tag> }]} /> },
        { key: "bad", label: `${t("unauthorized")} (${bad.length})`, children: <Grid rowKey="name" dataSource={bad} columns={[...cols.slice(0, 2), { title: t("reason"), dataIndex: "unauthorized", render: (v) => <Tag color="red">{v}</Tag> }, { title: t("software_on"), dataIndex: "unauthorized_on", render: (v) => v.join(", ") }]} /> },
        { key: "lic", label: "License", children: <Crud path="/licenses" title="License" columns={[
          { title: t("name"), dataIndex: "name" }, { title: t("matches"), dataIndex: "pattern" }, { title: t("used_seats"), render: (_, r) => <Tag color={(usage[r.id] ?? 0) > r.seats ? "red" : "green"}>{usage[r.id] ?? 0} / {r.seats}{(usage[r.id] ?? 0) > r.seats ? ` ${t("over")}` : ""}</Tag> }, { title: t("expires"), dataIndex: "expires_on", render: (v) => v ?? "–" }, { title: t("vendor"), dataIndex: "vendor" },
        ]} fields={[{ name: "name", label: t("name"), required: true }, { name: "pattern", label: t("text_to_find_in_the_software_name"), required: true, help: "Microsoft Office" }, { name: "seats", label: t("seats"), type: "number", min: 0, initial: 1 }, { name: "expires_on", label: t("expiry_date"), help: "2027-12-31" }, { name: "vendor", label: t("vendor"), initial: "" }, { name: "notes", label: t("notes"), type: "area", initial: "" }]} /> },
        { key: "pol", label: t("blocked_allowed_list"), children: <Crud path="/software-policies" title={t("software_rule")} columns={[
          { title: t("software"), dataIndex: "pattern" }, { dataIndex: "action", render: (v) => <Badge v={v} /> }, { title: t("label"), dataIndex: "label" }, { title: t("department"), dataIndex: "department_id", render: dept.name },
        ]} fields={[{ name: "pattern", label: t("software_name"), required: true, help: t("part_of_the_name_is_enough_for") }, { name: "action", label: t("action"), type: "select", options: ["blocked", "allowed"], initial: "blocked" }, { name: "label", label: t("label"), initial: "" }, { name: "department_id", label: t("department"), type: "department" }]} /> },
      ]} />
    </>
  );
}
