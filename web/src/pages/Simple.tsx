import { Button, Tabs, Tag } from "antd";
import { useState } from "react";
import { EditOutlined, PlusOutlined } from "@ant-design/icons";
import { speed, t, useAct, useGet, when, type Row } from "../lib";
import { Badge, Crud, days, FormModal, Grid, Head, useDepartments } from "../ui";

const On = ({ v }: { v: boolean }) => (v ? <Tag color="green">{t("បើក", "On")}</Tag> : <Tag>{t("បិទ", "Off")}</Tag>);

export function Power() {
  const dept = useDepartments();
  return (
    <>
      <Head title={t("កាលវិភាគបិទបើកម៉ាស៊ីន", "Power schedule")} sub={t("បិទពេលយប់ដើម្បីសន្សំភ្លើង ហើយបើកវិញដោយ Wake-on-LAN មុនម៉ោងធ្វើការ", "Shut down at night to save power, wake up with Wake-on-LAN before work")} />
      <Crud path="/power-schedules" title={t("កាលវិភាគ", "Schedule")} columns={[
        { title: t("ឈ្មោះ", "Name"), dataIndex: "name" }, { title: t("ផ្នែក", "Department"), dataIndex: "department_id", render: dept.name }, { title: t("ថ្ងៃ", "Days"), dataIndex: "days", render: days }, { title: t("បិទ", "Shut down"), dataIndex: "shutdown_time", render: (v) => v ?? "–" }, { title: t("បើក", "Wake"), dataIndex: "wake_time", render: (v) => v ?? "–" }, { title: t("ទំនេរ (នាទី)", "Idle (min)"), dataIndex: "idle_minutes" }, { title: t("ស្ថានភាព", "Status"), dataIndex: "enabled", render: (v) => <On v={v} /> },
      ]} fields={[
        { name: "name", label: t("ឈ្មោះ", "Name"), required: true }, { name: "department_id", label: t("ផ្នែក", "Department"), type: "department" }, { name: "days", label: t("ថ្ងៃ", "Days"), type: "days", initial: "0,1,2,3,4,5" }, { name: "shutdown_time", label: t("ម៉ោងបិទ", "Shut down at"), type: "time", initial: "19:00" },
        { name: "idle_minutes", label: t("បិទតែពេលគ្មានអ្នកប្រើ (នាទី)", "Only when unused for (minutes)"), type: "number", min: 0, max: 600, initial: 15, help: t("បើមានអ្នកកំពុងប្រើ Agent រង់ចាំរហូតដល់ ៤ ម៉ោង។ 0 = បិទភ្លាម។ អ្នកប្រើត្រូវបានព្រមាន ៥ នាទីមុន។", "While someone is working the agent waits, for up to 4 hours. 0 = always. People get a 5 minute warning.") },
        { name: "wake_time", label: t("ម៉ោងបើក", "Wake at"), type: "time", initial: "07:00", help: t("ត្រូវបើក Wake-on-LAN ក្នុង BIOS ហើយប្រើខ្សែ LAN", "Needs Wake-on-LAN switched on in the BIOS and a network cable") }, { name: "enabled", label: t("ដំណើរការ", "Enabled"), type: "switch", initial: true },
      ]} />
    </>
  );
}

export function AccessRules() {
  const dept = useDepartments();
  return (
    <>
      <Head title={t("ច្បាប់ប្រើប្រាស់តាមផ្នែក", "Access rules by department")} sub={t("ច្បាប់របស់ផ្នែកមានអាទិភាពលើច្បាប់សម្រាប់ទាំងអស់គ្នា ហើយច្បាប់ដែលមានម៉ោងមានអាទិភាពលើច្បាប់ពេញមួយថ្ងៃ", "A department's own rule wins over a rule for everyone, and a rule with hours wins over an all-day rule")} />
      <Crud path="/access-rules" title={t("ច្បាប់", "Rule")} columns={[
        { title: t("ប្រភេទ", "Type"), dataIndex: "kind", render: (v) => <Badge v={v} /> }, { title: t("វេបសាយ ឬកម្មវិធី", "Website or app"), dataIndex: "pattern" }, { dataIndex: "action", render: (v) => <Badge v={v} /> }, { title: t("ផ្នែក", "Department"), dataIndex: "department_id", render: dept.name }, { title: t("ថ្ងៃ", "Days"), dataIndex: "days", render: days }, { title: t("ម៉ោង", "Hours"), render: (_, r) => (r.start_time || r.end_time ? `${r.start_time ?? "00:00"} – ${r.end_time ?? "24:00"}` : t("ពេញមួយថ្ងៃ", "All day")) }, { title: t("ស្ថានភាព", "Status"), dataIndex: "enabled", render: (v) => <On v={v} /> },
      ]} fields={[
        { name: "kind", label: t("ប្រភេទ", "Type"), type: "select", options: ["domain", "app"], initial: "domain" }, { name: "pattern", label: t("វេបសាយ ឬកម្មវិធី", "Website or app"), required: true, help: t("វេបសាយ៖ facebook.com · កម្មវិធី៖ steam ឬ roblox*", "Website: facebook.com · App: steam or roblox*") }, { name: "action", label: t("សកម្មភាព", "Action"), type: "select", options: ["block", "allow"], initial: "block" }, { name: "department_id", label: t("ផ្នែក", "Department"), type: "department" },
        { name: "days", label: t("ថ្ងៃ", "Days"), type: "days", initial: "0,1,2,3,4,5,6" }, { name: "start_time", label: t("ចាប់ពីម៉ោង", "From"), type: "time", help: t("ទុកទទេ = ពេញមួយថ្ងៃ", "Empty = all day") }, { name: "end_time", label: t("ដល់ម៉ោង", "Until"), type: "time" }, { name: "name", label: t("កំណត់ចំណាំ", "Note"), initial: "" }, { name: "enabled", label: t("ដំណើរការ", "Enabled"), type: "switch", initial: true },
      ]} />
    </>
  );
}

export function Organization() {
  const { data } = useGet<Row[]>("/users");
  const act = useAct();
  const [row, setRow] = useState<Row | null>(null);
  return (
    <>
      <Head title={t("ផ្នែក និងអ្នកប្រើ", "Departments & users")} />
      <Tabs items={[
        { key: "d", label: t("ផ្នែក", "Departments"), children: <Crud path="/departments" title={t("ផ្នែក", "Department")} columns={[{ title: t("ឈ្មោះ", "Name"), dataIndex: "name" }, { title: t("ពិពណ៌នា", "Description"), dataIndex: "description" }, { title: t("ល្បឿន Download", "Download limit"), dataIndex: "limit_down", render: speed }, { title: t("ល្បឿន Upload", "Upload limit"), dataIndex: "limit_up", render: speed }]} fields={[{ name: "name", label: t("ឈ្មោះ", "Name"), required: true }, { name: "description", label: t("ពិពណ៌នា", "Description"), initial: "" }, { name: "limit_down", label: t("ល្បឿន Download អតិបរមា ក្នុងមួយម៉ាស៊ីន (kbps)", "Download limit per machine (kbps)"), type: "number", min: 0, initial: 0, help: t("5000 = 5 Mbps · 0 = គ្មានកម្រិត · ត្រូវភ្ជាប់ Router ជាមុន", "5000 = 5 Mbps · 0 = no limit · needs the router to be connected") }, { name: "limit_up", label: t("ល្បឿន Upload អតិបរមា ក្នុងមួយម៉ាស៊ីន (kbps)", "Upload limit per machine (kbps)"), type: "number", min: 0, initial: 0 }]} /> },
        { key: "u", label: t("អ្នកប្រើ Dashboard", "Dashboard users"), children: <Grid dataSource={data} extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => setRow({})}>{t("បន្ថែម", "Add")}</Button>} columns={[
          { title: t("ឈ្មោះអ្នកប្រើ", "Username"), dataIndex: "username" }, { title: t("ឈ្មោះពេញ", "Full name"), dataIndex: "full_name" }, { title: t("តួនាទី", "Role"), dataIndex: "role", render: (v) => <Badge v={v} /> }, { title: "2FA", dataIndex: "totp_enabled", render: (v) => <On v={v} /> }, { title: t("ចូលចុងក្រោយ", "Last sign-in"), dataIndex: "last_login", render: when }, { title: t("ស្ថានភាព", "Status"), dataIndex: "is_active", render: (v) => <On v={v} /> }, { render: (_, r) => <Button size="small" icon={<EditOutlined />} aria-label={t("កែ", "Edit")} onClick={() => setRow(r)} /> },
        ]} /> },
      ]} />
      <FormModal title={t("អ្នកប្រើ", "User")} row={row} onClose={() => setRow(null)} onSave={(v) => act.mutateAsync({ path: row?.id ? `/users/${row.id}` : "/users", method: row?.id ? "PUT" : "POST", body: v })} fields={[
        { name: "username", label: t("ឈ្មោះអ្នកប្រើ", "Username"), required: true, help: row?.id ? t("ប្តូរមិនបាន", "Cannot be changed") : undefined }, { name: "full_name", label: t("ឈ្មោះពេញ", "Full name"), initial: "" },
        { name: "role", label: t("តួនាទី", "Role"), type: "select", options: ["admin", "operator", "auditor", "manager", "viewer"], initial: "viewer", help: t("បុគ្គលិក IT បញ្ជាម៉ាស៊ីនបាន · សវនករមើលកំណត់ត្រាបាន · HR មើលបានតែរបាយការណ៍ និងផលិតភាព · អ្នកមើលមើលបានតែប៉ុណ្ណោះ", "Operators control machines · auditors read the audit log · HR / managers see only reports and productivity · viewers only look") },
        { name: "password", label: t("ពាក្យសម្ងាត់", "Password"), type: "password", required: !row?.id, initial: "", help: row?.id ? t("ទុកទទេ = មិនប្តូរ", "Empty = keep the current one") : t("យ៉ាងតិច ១០ តួ", "At least 10 characters") }, { name: "is_active", label: t("ដំណើរការ", "Active"), type: "switch", initial: true },
      ]} />
    </>
  );
}
