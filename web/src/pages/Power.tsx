import { page } from "../i18n";
import { On, Crud, days, Head, useDepartments } from "../ui";

const t = page("power");

export default function Power() {
  const dept = useDepartments();
  return (
    <>
      <Head title={t("power_schedule")} sub={t("shut_down_at_night_to_save_power")} />
      <Crud path="/power-schedules" title={t("schedule")} columns={[
        { title: t("name"), dataIndex: "name" }, { title: t("department"), dataIndex: "department_id", render: dept.name }, { title: t("days"), dataIndex: "days", render: days }, { title: t("shut_down"), dataIndex: "shutdown_time", render: (v) => v ?? "–" }, { title: t("wake"), dataIndex: "wake_time", render: (v) => v ?? "–" }, { title: t("idle_min"), dataIndex: "idle_minutes" }, { title: t("status"), dataIndex: "enabled", render: (v) => <On v={v} /> },
      ]} fields={[
        { name: "name", label: t("name"), required: true }, { name: "department_id", label: t("department"), type: "department" }, { name: "days", label: t("days"), type: "days", initial: "0,1,2,3,4,5" }, { name: "shutdown_time", label: t("shut_down_at"), type: "time", initial: "19:00" },
        { name: "idle_minutes", label: t("only_when_unused_for_minutes"), type: "number", min: 0, max: 600, initial: 15, help: t("while_someone_is_working_the_agent") },
        { name: "wake_time", label: t("wake_at"), type: "time", initial: "07:00", help: t("needs_wake_on_lan_switched_on_in") }, { name: "enabled", label: t("enabled"), type: "switch", initial: true },
      ]} />
    </>
  );
}
