import { page } from "../i18n";
import { On, Badge, Crud, days, Head, useDepartments } from "../ui";

const t = page("rules");

export default function Rules() {
  const dept = useDepartments();
  return (
    <>
      <Head title={t("access_rules_by_department")} sub={t("a_departments_own_rule_wins_over_a")} />
      <Crud path="/access-rules" title={t("rule")} columns={[
        { title: t("type"), dataIndex: "kind", render: (v) => <Badge v={v} /> }, { title: t("website_or_app"), dataIndex: "pattern" }, { dataIndex: "action", render: (v) => <Badge v={v} /> }, { title: t("department"), dataIndex: "department_id", render: dept.name }, { title: t("days"), dataIndex: "days", render: days }, { title: t("hours"), render: (_, r) => (r.start_time || r.end_time ? `${r.start_time ?? "00:00"} – ${r.end_time ?? "24:00"}` : t("all_day")) }, { title: t("status"), dataIndex: "enabled", render: (v) => <On v={v} /> },
      ]} fields={[
        { name: "kind", label: t("type"), type: "select", options: ["domain", "app"], initial: "domain" }, { name: "pattern", label: t("website_or_app"), required: true, help: t("website_facebook_com_app_steam_or") }, { name: "action", label: t("action"), type: "select", options: ["block", "allow"], initial: "block" }, { name: "department_id", label: t("department"), type: "department" },
        { name: "days", label: t("days"), type: "days", initial: "0,1,2,3,4,5,6" }, { name: "start_time", label: t("from"), type: "time", help: t("empty_all_day") }, { name: "end_time", label: t("until"), type: "time" }, { name: "name", label: t("note"), initial: "" }, { name: "enabled", label: t("enabled"), type: "switch", initial: true },
      ]} />
    </>
  );
}
