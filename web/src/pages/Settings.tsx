import { SyncOutlined } from "@ant-design/icons";
import { Alert, Button, Card, Descriptions, Form, Skeleton, Space, Tabs, Tag } from "antd";
import { useSearchParams } from "react-router-dom";
import { t, useAct, useGet, when, type Row } from "../lib";
import { Fields, Head, type Field } from "../ui";

function Section({ name, title, values, fields, test, note }: { name: string; title: string; values: Row; fields: Field[]; test?: boolean; note?: string }) {
  const act = useAct();
  const tester = useAct();
  const [form] = Form.useForm();
  const save = (v: Row) => act.mutateAsync({ path: `/settings/${name}`, method: "PUT", body: Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x === undefined ? null : x])) });
  // What is typed is saved first, so that the test is about what the person sees.
  const tryOut = async () => {
    try {
      await save(await form.validateFields());
      await tester.mutateAsync({ path: `/settings/${name}/test`, ok: t("បានផ្ញើសារសាកល្បង", "Test message sent") });
    } catch {
      // Shown already.
    }
  };
  return (
    <Card title={title} style={{ marginBottom: 16, maxWidth: 760 }}>
      {note && <p style={{ color: "var(--muted)", marginTop: 0 }}>{note}</p>}
      {tester.error && <Alert type="error" showIcon style={{ marginBottom: 12 }} title={<span style={{ wordBreak: "break-all" }}>{tester.error.message}</span>} />}
      <Form form={form} layout="vertical" initialValues={values} onFinish={(v) => save(v).catch(() => null)}>
        <Fields fields={fields} />
        <Space>
          <Button type="primary" htmlType="submit" loading={act.isPending}>{t("រក្សាទុក", "Save")}</Button>
          {test && <Button loading={tester.isPending} onClick={tryOut}>{t("រក្សាទុក និងសាកល្បង", "Save and test")}</Button>}
        </Space>
      </Form>
    </Card>
  );
}

const on: Field = { name: "enabled", label: t("បើកប្រើ", "Enabled"), type: "switch" };
const allowed: Field = { name: "allowed_user_ids", label: t("User ID ដែលអាចបញ្ជាបាន", "User ids allowed to give commands"), help: t("បំបែកដោយសញ្ញាក្បៀស។ អ្នកមិនមានក្នុងបញ្ជីនឹងឃើញ ID របស់ខ្លួនពេលសាកវាយ /status", "Separated by commas. Someone not on the list is told their id when they try /status") };

export default function Settings() {
  const { data: s } = useGet<Row>("/settings", { refetchInterval: false });
  const { data: sys } = useGet<Row>("/system");
  const [params, setParams] = useSearchParams();
  const act = useAct();
  if (!s || !sys) return <Skeleton active />;
  const up = sys.update;
  const db = sys.database;
  return (
    <>
      <Head title={t("ការកំណត់", "Settings")} />
      <Tabs activeKey={params.get("tab") ?? "rules"} onChange={(k) => setParams({ tab: k })} items={[
        { key: "rules", label: t("ច្បាប់ និងកម្រិត", "Rules & limits"), children: <>
          <Section name="general" title={t("ទូទៅ", "General")} values={s.general} fields={[{ name: "org_name", label: t("ឈ្មោះក្រុមហ៊ុន ឬសាលា", "Company or school name") }, { name: "timezone", label: t("ម៉ោងតំបន់", "Time zone"), help: "Asia/Phnom_Penh" }]} />
          <Section name="health" title={t("សុខភាពម៉ាស៊ីន", "Machine health")} values={s.health} fields={[{ name: "disk_pct", label: t("ជូនដំណឹងពេល Disk ពេញលើស (%)", "Alert when a disk is fuller than (%)"), type: "number", min: 50, max: 100 }, { name: "disk_forecast_days", label: t("ជូនដំណឹងបើព្យាករថា Disk ពេញក្នុង (ថ្ងៃ)", "Alert when a disk is forecast to fill within (days)"), type: "number", min: 1, max: 90 }, { name: "cpu_temp", label: t("កម្តៅ CPU លើស (°C)", "CPU hotter than (°C)"), type: "number", min: 40, max: 120 }, { name: "battery_health", label: t("សុខភាពថ្មក្រោម (%)", "Battery health below (%)"), type: "number", min: 1, max: 100 }, { name: "offline_alert_minutes", label: t("ជូនដំណឹងពេល Offline លើស (នាទី)", "Alert when offline longer than (minutes)"), type: "number", min: 0, help: t("0 = មិនជូនដំណឹង", "0 = never") }]} />
          <Section name="dlp" title={t("ការពារទិន្នន័យ", "Data protection")} values={s.dlp} fields={[{ name: "usb_whitelist", label: t("បិទ USB ដែលមិនបានចុះបញ្ជី", "Block unregistered USB drives"), type: "switch" }, { name: "log_file_transfers", label: t("កត់ត្រាឯកសារដែលចម្លងទៅ USB ឬ Cloud", "Log files copied to USB or cloud"), type: "switch" }, { name: "anomaly_gb_per_hour", label: t("Upload អតិបរមាក្នុងមួយម៉ោង (GB)", "Upload limit per hour (GB)"), type: "number", min: 0.1 }, { name: "anomaly_sigma", label: t("ភាពរសើប (σ)", "Sensitivity (σ)"), type: "number", min: 2, help: t("លេខតូច = រសើបជាង", "Lower = more sensitive") }, { name: "auto_isolate", label: t("ផ្តាច់បណ្តាញដោយស្វ័យប្រវត្តិពេល Upload ខុសប្រក្រតី", "Cut the machine off after unusual uploads"), type: "switch" }, { name: "isolate_on_attack", label: t("ផ្តាច់បណ្តាញពេលម៉ាស៊ីនវាយប្រហារ (Scan, DDoS)", "Cut the machine off when it attacks others (scans, floods)"), type: "switch" }, { name: "clipboard_watch", label: t("ពិនិត្យ Clipboard រកទិន្នន័យសម្ងាត់", "Check the clipboard for sensitive data"), type: "switch", help: t("រកលេខកាត និង Private key។ អត្ថបទដែល copy មិនត្រូវបានផ្ញើ ឬរក្សាទុកទេ។ អ្នកប្រើត្រូវបានជូនដំណឹង។", "Finds card numbers and private keys. The copied text is never sent or stored. People are told.") }, { name: "clipboard_words", label: t("ពាក្យសម្ងាត់បន្ថែម (បំបែកដោយក្បៀស)", "More words to look for (separated by commas)") }]} />
          <Section name="productivity" title={t("ផលិតភាព", "Productivity")} values={s.productivity} fields={[{ name: "tracking", label: t("កត់ត្រាកម្មវិធី និងវេបសាយ", "Record apps and websites"), type: "switch" }, { name: "idle_minutes", label: t("រាប់ជាទំនេរក្រោយ (នាទី)", "Idle after (minutes)"), type: "number", min: 1, max: 120 }]} />
          <Section name="software" title={t("កម្មវិធី", "Software")} values={s.software} fields={[{ name: "mode", label: t("របៀប", "Mode"), type: "select", options: [{ value: "blocklist", label: t("ហាមតែអ្វីក្នុងបញ្ជីហាម", "Only the blocked list is forbidden") }, { value: "allowlist", label: t("ហាមអ្វីទាំងអស់ក្រៅពីបញ្ជីអនុញ្ញាត", "Everything not on the allowed list is forbidden") }] }]} />
          <Section name="retention" title={t("រយៈពេលរក្សាទុក (ថ្ងៃ)", "Keep data for (days)")} values={s.retention} fields={[{ name: "metrics_days", label: t("ទិន្នន័យសុខភាព", "Health data"), type: "number", min: 1 }, { name: "screenshots_days", label: t("រូបថតអេក្រង់", "Screenshots"), type: "number", min: 1 }, { name: "activity_days", label: t("ផលិតភាព", "Productivity"), type: "number", min: 1 }, { name: "history_days", label: t("ប្រវត្តិលម្អិត", "Detailed history"), type: "number", min: 1 }, { name: "reports_days", label: t("របាយការណ៍", "Reports"), type: "number", min: 1 }]} />
        </> },
        { key: "network", label: t("បណ្តាញ និង Router", "Network & router"), children: <>
          <Section name="network" title={t("ស្វែងរកឧបករណ៍", "Device discovery")} values={s.network} note={t("សូមស្កេនតែបណ្តាញដែលអ្នកទទួលខុសត្រូវ។", "Only scan networks you are responsible for.")} fields={[{ name: "scan_enabled", label: t("ស្កេនដោយស្វ័យប្រវត្តិ", "Scan automatically"), type: "switch" }, { name: "scan_minutes", label: t("រៀងរាល់ (នាទី)", "Every (minutes)"), type: "number", min: 1, max: 1440 }, { name: "subnets", label: t("បណ្តាញ (បំបែកដោយក្បៀស)", "Networks (separated by commas)"), help: t("ឧ. 192.168.1.0/24។ ទុកទទេ = បណ្តាញរបស់ server", "Such as 192.168.1.0/24. Empty = this server's own network") }, { name: "rogue_alerts", label: t("ជូនដំណឹងពេលមានឧបករណ៍ថ្មី", "Alert about new devices"), type: "switch" }, { name: "block_unknown", label: t("បិទឧបករណ៍ថ្មីដោយស្វ័យប្រវត្តិ (ត្រូវការ Router)", "Block new devices automatically (needs the router)"), type: "switch", help: t("ប្រយ័ត្ន៖ ទូរសព្ទថ្មីរបស់បុគ្គលិកក៏ត្រូវបិទដែរ រហូតដល់អ្នកទទួលស្គាល់វា។", "Careful: a colleague's new phone is blocked too, until you unblock it.") }]} />
          <Section name="router" test title="MikroTik Router (RouterOS 7)" values={s.router} note={t("ប្រើសម្រាប់បិទអ៊ីនធឺណិត កំណត់ល្បឿន និងបិទវេបសាយ លើឧបករណ៍ដែលគ្មាន Agent។ CrossLab ប៉ះតែច្បាប់ដែលខ្លួនបង្កើត (comment ផ្តើមដោយ crosslab:)។ របៀបរៀបចំមាននៅក្នុង README។", "Blocks internet access, limits speed and blocks websites for devices without an agent. CrossLab only touches rules it made itself (comment starts with crosslab:). The README shows how to prepare the router.")} fields={[on, { name: "url", label: t("អាសយដ្ឋាន", "Address"), help: "https://192.168.88.1" }, { name: "username", label: "Username" }, { name: "password", label: "Password", type: "password" }, { name: "cert_sha256", label: t("SHA-256 នៃ Certificate", "Certificate SHA-256"), help: t("ចុច «រក្សាទុក និងសាកល្បង» ដើម្បីមើល ហើយផ្ទៀងផ្ទាត់លើ Router មុនបញ្ចូល", "Press Save and test to see it, and compare it on the router before entering it here") }, { name: "dns_filter", label: t("បិទវេបសាយតាម DNS របស់ Router", "Block websites in the router's DNS"), type: "switch", help: t("តែវេបសាយដែលបិទសម្រាប់គ្រប់ផ្នែក", "Only websites that are blocked for every department") }]} />
        </> },
        { key: "monitoring", label: t("ការតាមដានលម្អិត", "Detailed monitoring"), children: <>
          <Alert type="warning" showIcon style={{ marginBottom: 16, maxWidth: 760 }} title={t("ត្រូវជូនដំណឹងបុគ្គលិកជាលាយលក្ខណ៍អក្សរ ហើយពិនិត្យច្បាប់មុនបើក", "Tell staff in writing and check the law before switching these on")} description={t("Agent បង្ហាញសារប្រាប់អ្នកប្រើម្តង ពេលអ្វីមួយខាងក្រោមត្រូវបានបើក។ ប្រវត្តិអាចមើលបានតែ Admin និង HR ហើយការមើលត្រូវបានកត់ត្រា។", "The agent tells each person once when something below is switched on. Only admins and HR can open the history, and every view is logged.")} />
          <Section name="monitoring" title={t("ប្រវត្តិ និងរូបថតអេក្រង់", "History and screenshots")} values={s.monitoring} fields={[{ name: "history", label: t("កត់ត្រាប្រវត្តិកម្មវិធី និងវេបសាយតាមម៉ោង", "Record when each app and website was used"), type: "switch" }, { name: "window_titles", label: t("រួមទាំងចំណងជើង Window", "Include window titles"), type: "switch", help: t("ចំណងជើងអាចមានឈ្មោះឯកសារ ឬប្រធានបទអ៊ីមែល", "Titles can show file names and email subjects") }, { name: "full_urls", label: t("រួមទាំងអាសយដ្ឋានទំព័រពេញ", "Include page addresses"), type: "switch", help: t("មិនរាប់បញ្ចូលផ្នែកក្រោយ ? ឬទំព័រ Private ទេ", "Without the part after ?, and never from private windows") }, { name: "screenshot_minutes", label: t("ថតអេក្រង់រៀងរាល់ (នាទី)", "Take a screenshot every (minutes)"), type: "number", min: 0, max: 480, help: t("0 = មិនថត។ តិចបំផុត ៥។ ថតតែពេលមានគេកំពុងប្រើ។", "0 = never. At least 5. Only while someone is working.") }, { name: "screenshot_department_id", label: t("តែផ្នែក", "Only for department"), type: "department" }, { name: "screenshot_start", label: t("ចាប់ពីម៉ោង", "From"), type: "time" }, { name: "screenshot_end", label: t("ដល់ម៉ោង", "Until"), type: "time" }]} />
        </> },
        { key: "reports", label: t("របាយការណ៍", "Reports"), children: <Section name="reports" title={t("របាយការណ៍ស្វ័យប្រវត្តិ", "Automatic reports")} values={s.reports} note={t("PDF និង Excel។ ការផ្ញើប្រើ Email ក្នុងផ្ទាំងបន្ទាប់។", "PDF and Excel. Sending uses the email account on the next tab.")} fields={[{ name: "daily", label: t("ប្រចាំថ្ងៃ", "Daily"), type: "switch" }, { name: "weekly", label: t("ប្រចាំសប្ដាហ៍ (ចន្ទ ដល់ អាទិត្យ)", "Weekly (Monday to Sunday)"), type: "switch" }, { name: "monthly", label: t("ប្រចាំខែ", "Monthly"), type: "switch" }, { name: "time", label: t("បង្កើតនៅម៉ោង", "Made at"), type: "time" }, { name: "language", label: t("ភាសា", "Language"), type: "select", options: [{ value: "km", label: "ខ្មែរ" }, { value: "en", label: "English" }] }, { name: "email", label: t("ផ្ញើតាម Email", "Send by email"), type: "switch" }, { name: "recipients", label: t("ផ្ញើទៅ (បំបែកដោយក្បៀស)", "To (separated by commas)"), help: t("ទុកទទេ = អ្នកទទួលការជូនដំណឹង", "Empty = the people who receive alerts") }]} /> },
        { key: "channels", label: t("Telegram, Slack, Discord, Email", "Telegram, Slack, Discord, email"), children: <>
          <Section name="notify" title={t("ផ្ញើការជូនដំណឹង", "Send alerts")} values={s.notify} fields={[{ name: "min_severity", label: t("ចាប់ពីកម្រិត", "From severity"), type: "select", options: ["info", "warning", "critical"] }]} />
          <Section name="telegram" test title="Telegram Bot" values={s.telegram} note={t("បង្កើត Bot ជាមួយ @BotFather រួចដាក់ Token នៅទីនេះ។ វាយ /help ដើម្បីមើលពាក្យបញ្ជាទាំងអស់ ដូចជា /status /hosts /block <IP> /lock <IP>", "Create a bot with @BotFather and put its token here. Send /help for all commands, such as /status /hosts /block <IP> /lock <IP>")} fields={[on, { name: "token", label: "Bot Token", type: "password" }, { name: "chat_ids", label: t("Chat ID ដែលទទួលការជូនដំណឹង", "Chat ids that receive alerts") }, allowed]} />
          <Section name="slack" test title="Slack" values={s.slack} note={t("ការជូនដំណឹងប្រើ Webhook។ ពាក្យបញ្ជា /crosslab ត្រូវការឱ្យ server ចូលបានពី Internet តាម https://…/hooks/slack", "Alerts use the webhook. The /crosslab command needs this server to be reachable from the internet at https://…/hooks/slack")} fields={[on, { name: "webhook_url", label: "Webhook URL", type: "password" }, { name: "signing_secret", label: "Signing Secret", type: "password" }, allowed]} />
          <Section name="discord" test title="Discord" values={s.discord} note={t("ពាក្យបញ្ជា /crosslab ត្រូវការ Interactions Endpoint URL: https://…/hooks/discord", "The /crosslab command needs the Interactions Endpoint URL https://…/hooks/discord")} fields={[on, { name: "webhook_url", label: "Webhook URL", type: "password" }, { name: "public_key", label: "Application Public Key" }, allowed]} />
          <Section name="email" test title="Email (SMTP)" values={s.email} fields={[on, { name: "host", label: "SMTP Host", help: "smtp.gmail.com" }, { name: "port", label: "Port", type: "number", min: 1, max: 65535 }, { name: "security", label: t("សុវត្ថិភាព", "Security"), type: "select", options: [{ value: "starttls", label: "STARTTLS (587)" }, { value: "ssl", label: "SSL/TLS (465)" }, { value: "none", label: t("គ្មាន", "None") }] }, { name: "username", label: "Username" }, { name: "password", label: "Password", type: "password" }, { name: "sender", label: t("ផ្ញើពី", "From") }, { name: "recipients", label: t("ផ្ញើទៅ (បំបែកដោយក្បៀស)", "To (separated by commas)") }]} />
        </> },
        { key: "system", label: t("Update និង Database", "Updates & database"), children: <>
          <Card title={t("កំណែ", "Version")} style={{ marginBottom: 16, maxWidth: 760 }} extra={<Button icon={<SyncOutlined />} loading={act.isPending} onClick={() => act.mutate({ path: "/system/check-update", ok: t("បានពិនិត្យ", "Checked") })}>{t("ពិនិត្យឥឡូវនេះ", "Check now")}</Button>}>
            {up?.error && <Alert type="error" showIcon title={up.error} style={{ marginBottom: 12 }} />}
            {up?.update_available && <Alert type="info" showIcon style={{ marginBottom: 12 }} title={t(`មានកំណែថ្មី ${up.latest}`, `Version ${up.latest} is available`)} description={<>{t("លើ server សូមវាយ៖", "On the server, run:")} <code>python -m app.cli update</code></>} />}
            {up && !up.configured && <Alert type="warning" showIcon style={{ marginBottom: 12 }} title={t("សូមដាក់អាសយដ្ឋាន Git repository ខាងក្រោម", "Set the Git repository address below")} />}
            <Descriptions size="small" bordered column={1} items={[
              { label: t("កំពុងប្រើ", "Installed"), children: sys.version }, { label: t("ចុងក្រោយ", "Latest"), children: up?.latest ?? "–" }, { label: t("Commit ថ្មី", "New commits"), children: up?.new_commits ? t("មាន", "Yes") : t("គ្មាន", "No") }, { label: t("ពិនិត្យចុងក្រោយ", "Last checked"), children: when(up?.checked_at) },
              { label: "Agent", children: <>{sys.agent_version} {sys.agents_outdated ? <Tag color="gold">{t(`${sys.agents_outdated} ម៉ាស៊ីនប្រើកំណែផ្សេង`, `${sys.agents_outdated} machines on another version`)}</Tag> : null}</> }, { label: t("អាសយដ្ឋានសម្រាប់ Agent", "Agent address"), children: sys.agent_url }, { label: "mTLS", children: sys.mtls ? <Tag color="green">{t("បើក", "On")}</Tag> : <Tag color="red">{t("បិទ", "Off")}</Tag> },
            ]} />
          </Card>
          <Section name="updates" title="Git repository" values={s.updates} note={t("កំណែថ្មីគឺ tag ដូចជា v1.1.0 ក្នុង repository", "A new version is a tag such as v1.1.0 in the repository")} fields={[{ name: "repo_url", label: "Repository URL", help: "https://github.com/your-company/crosslab.git" }, { name: "branch", label: "Branch" }, { name: "auto_check", label: t("ពិនិត្យរាល់ថ្ងៃ", "Check every day"), type: "switch" }, { name: "auto_update_agents", label: t("Update Agent ដោយស្វ័យប្រវត្តិ", "Update agents automatically"), type: "switch" }]} />
          <Card title="Database" style={{ maxWidth: 760 }}>
            <Descriptions size="small" bordered column={1} items={[{ label: t("ប្រភេទ", "Engine"), children: db.engine }, { label: t("កំណែ Schema", "Schema version"), children: <>{db.current} {db.up_to_date ? <Tag color="green">{t("ថ្មីបំផុត", "Up to date")}</Tag> : <Tag color="gold">→ {db.head}</Tag>}</> }, { label: t("កំណែទាំងអស់", "All versions"), children: db.revisions.join(", ") }, { label: t("ប្តូរទៅ Database ផ្សេង", "Move to another engine"), children: <code>python -m app.cli db copy postgresql+psycopg://…</code> }]} />
          </Card>
        </> },
      ]} />
    </>
  );
}
