import { Tabs, Tag, Tooltip } from "antd";
import { t, useGet, type Row } from "../lib";
import { Badge, Crud, Grid, Head, useDepartments } from "../ui";

export default function Software() {
  const { data, isLoading } = useGet<Row[]>("/software");
  const usage = useGet<Record<number, number>>("/license-usage").data ?? {};
  const dept = useDepartments();
  const bad = data?.filter((r) => r.unauthorized) ?? [];
  const cols = [
    { title: t("ឈ្មោះ", "Name"), dataIndex: "name" }, { title: t("អ្នកផលិត", "Publisher"), dataIndex: "publisher" }, { title: t("ចំនួនម៉ាស៊ីន", "Machines"), dataIndex: "count", sorter: (a: Row, b: Row) => a.count - b.count, render: (v: number, r: Row) => <Tooltip title={r.devices.join(", ")}>{v}</Tooltip> }, { title: t("កំណែ", "Versions"), dataIndex: "versions", render: (v: string[]) => v.slice(0, 3).join(", ") + (v.length > 3 ? "…" : "") },
  ];
  return (
    <>
      <Head title={t("កម្មវិធី និង License", "Software & licenses")} />
      <Tabs items={[
        { key: "all", label: t("កម្មវិធីទាំងអស់", "All software"), children: <Grid rowKey="name" loading={isLoading} dataSource={data} columns={[...cols, { title: t("ស្ថានភាព", "Status"), render: (_, r) => r.unauthorized && <Tag color="red">{t("មិនអនុញ្ញាត", "Unauthorized")}: {r.unauthorized}</Tag> }]} /> },
        { key: "bad", label: `${t("មិនអនុញ្ញាត", "Unauthorized")} (${bad.length})`, children: <Grid rowKey="name" dataSource={bad} columns={[...cols.slice(0, 2), { title: t("មូលហេតុ", "Reason"), dataIndex: "unauthorized", render: (v) => <Tag color="red">{v}</Tag> }, { title: t("លើម៉ាស៊ីន", "On"), dataIndex: "unauthorized_on", render: (v) => v.join(", ") }]} /> },
        { key: "lic", label: "License", children: <Crud path="/licenses" title="License" columns={[
          { title: t("ឈ្មោះ", "Name"), dataIndex: "name" }, { title: t("ពាក្យស្វែងរក", "Matches"), dataIndex: "pattern" }, { title: t("ប្រើ / មាន", "Used / seats"), render: (_, r) => <Tag color={(usage[r.id] ?? 0) > r.seats ? "red" : "green"}>{usage[r.id] ?? 0} / {r.seats}{(usage[r.id] ?? 0) > r.seats ? ` ${t("លើស", "over")}` : ""}</Tag> }, { title: t("ផុតកំណត់", "Expires"), dataIndex: "expires_on", render: (v) => v ?? "–" }, { title: t("អ្នកលក់", "Vendor"), dataIndex: "vendor" },
        ]} fields={[{ name: "name", label: t("ឈ្មោះ", "Name"), required: true }, { name: "pattern", label: t("ពាក្យស្វែងរកក្នុងឈ្មោះកម្មវិធី", "Text to find in the software name"), required: true, help: "Microsoft Office" }, { name: "seats", label: t("ចំនួន License", "Seats"), type: "number", min: 0, initial: 1 }, { name: "expires_on", label: t("ថ្ងៃផុតកំណត់", "Expiry date"), help: "2027-12-31" }, { name: "vendor", label: t("អ្នកលក់", "Vendor"), initial: "" }, { name: "notes", label: t("កំណត់ចំណាំ", "Notes"), type: "area", initial: "" }]} /> },
        { key: "pol", label: t("បញ្ជីហាម និងអនុញ្ញាត", "Blocked & allowed list"), children: <Crud path="/software-policies" title={t("ច្បាប់កម្មវិធី", "Software rule")} columns={[
          { title: t("កម្មវិធី", "Software"), dataIndex: "pattern" }, { dataIndex: "action", render: (v) => <Badge v={v} /> }, { title: t("ស្លាក", "Label"), dataIndex: "label" }, { title: t("ផ្នែក", "Department"), dataIndex: "department_id", render: dept.name },
        ]} fields={[{ name: "pattern", label: t("ឈ្មោះកម្មវិធី", "Software name"), required: true, help: t("ផ្នែកមួយនៃឈ្មោះក៏បាន ឧ. Steam", "Part of the name is enough, for example Steam") }, { name: "action", label: t("សកម្មភាព", "Action"), type: "select", options: ["blocked", "allowed"], initial: "blocked" }, { name: "label", label: t("ស្លាក", "Label"), initial: "" }, { name: "department_id", label: t("ផ្នែក", "Department"), type: "department" }]} /> },
      ]} />
    </>
  );
}
