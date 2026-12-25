import { BellOutlined, ClusterOutlined, ControlOutlined, DatabaseOutlined, EyeOutlined, FileTextOutlined, SyncOutlined } from "@ant-design/icons";
import { Alert, Button, Card, Descriptions, Form, Skeleton, Space, Tabs, Tag } from "antd";
import { useSearchParams } from "react-router-dom";
import { useAct, useGet, when, type Row } from "../lib";
import { LANGUAGES, page } from "../i18n";
import { Fields, Head, type Field } from "../ui";

const t = page("settings");
const LANGS = Object.entries(LANGUAGES).map(([value, label]) => ({ value, label }));

export function Section({ name, title, values, fields, test, note, wide }: { name: string; title: string; values: Row; fields: Field[] | ((v: Row) => Field[]); test?: boolean; note?: string; wide?: boolean }) {
  const act = useAct();
  const tester = useAct();
  const [form] = Form.useForm();
  const typed: Row = { ...values, ...Form.useWatch([], form) };
  const save = (v: Row) => act.mutateAsync({ path: `/settings/${name}`, method: "PUT", body: Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x === undefined ? null : x])) });
  // What is typed is saved first, so that the test is about what the person sees.
  const tryOut = async () => {
    try {
      await save(await form.validateFields());
      await tester.mutateAsync({ path: `/settings/${name}/test`, ok: t("test_message_sent") });
    } catch {
      // Shown already.
    }
  };
  return (
    <Card title={title} className={wide ? "settings-card wide" : "settings-card"}>
      {note && <p className="settings-note">{note}</p>}
      {tester.error && <Alert type="error" showIcon style={{ marginBottom: 12 }} title={<span style={{ wordBreak: "break-all" }}>{tester.error.message}</span>} />}
      <Form form={form} layout="vertical" initialValues={values} onFinish={(v) => save(v).catch(() => null)}>
        <Fields fields={typeof fields === "function" ? fields(typed) : fields} />
        <Space>
          <Button type="primary" htmlType="submit" loading={act.isPending}>{t("save")}</Button>
          {test && <Button loading={tester.isPending} onClick={tryOut}>{t("save_and_test")}</Button>}
        </Space>
      </Form>
    </Card>
  );
}

const Intro = ({ children }: { children: string }) => <div className="settings-intro">{children}</div>;
const Grid = ({ children }: { children: React.ReactNode }) => <div className="settings-grid">{children}</div>;

const on: Field = { name: "enabled", label: t("settings_enabled"), type: "switch" };
const allowed: Field = { name: "allowed_user_ids", label: t("user_ids_allowed_to_give_commands"), help: t("separated_by_commas_someone_not_on") };

const ROUTERS = [["mikrotik", "MikroTik (RouterOS 7)"], ["omada", "TP-Link Omada"], ["unifi", "Ubiquiti UniFi"], ["meraki", "Cisco Meraki"], ["iosxe", "Cisco IOS XE (RESTCONF)"], ["snmp", "SNMP v2c"]].map(([value, label]) => ({ value, label }));

/** Each maker asks for something else, under another name. */
function routerFields({ kind }: Row): Field[] {
  const is = (...k: string[]) => k.includes(kind);
  return [
    on,
    { name: "kind", label: t("kind_of_router"), type: "select", options: ROUTERS, help: t(`router_${kind as "mikrotik" | "omada" | "unifi" | "meraki" | "iosxe" | "snmp"}`) },
    { name: "url", label: is("omada", "unifi") ? t("address_of_the_controller") : t("address"), help: ({ mikrotik: "https://192.168.88.1", omada: "https://192.168.0.2:8043", unifi: "https://192.168.1.1", meraki: "https://api.meraki.com", iosxe: "https://192.168.1.1", snmp: "192.168.1.1" } as Record<string, string>)[kind] },
    ...(is("mikrotik", "iosxe") ? [{ name: "username", label: "Username" }] : is("omada") ? [{ name: "username", label: "Client ID", help: t("omada_client_id_help") }] : []),
    { name: "password", label: is("omada") ? "Client Secret / API Key" : is("unifi", "meraki") ? "API Key" : is("snmp") ? "Community" : "Password", type: "password" },
    ...(is("omada", "unifi", "meraki") ? [{ name: "site", label: is("meraki") ? "Network ID" : "Site", help: is("meraki") ? t("meraki_network_help") : is("omada") ? "Default" : "default" }] : []),
    ...(is("snmp", "meraki") ? [] : [{ name: "cert_sha256", label: t("certificate_sha_256"), help: t("press_save_and_test_to_see_it_and") }]),
    ...(is("mikrotik") ? [{ name: "dns_filter", label: t("block_websites_in_the_routers_dns"), type: "switch" as const, help: t("only_websites_that_are_blocked_for") }] : []),
  ];
}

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
      <Head title={t("settings")} />
      <Tabs activeKey={params.get("tab") ?? "rules"} onChange={(k) => setParams({ tab: k })} items={[
        { key: "rules", icon: <ControlOutlined />, label: t("rules_limits"), children: <>
          <Intro>{t("rules_intro")}</Intro>
          <Grid>
            <Section name="general" title={t("general")} values={s.general} fields={[{ name: "org_name", label: t("company_or_school_name") }, { name: "language", label: t("language_for_staff"), type: "select", options: LANGS, help: t("language_for_staff_help") }, { name: "timezone", label: t("time_zone"), help: "Asia/Phnom_Penh" }]} />
            <Section name="health" title={t("machine_health")} values={s.health} fields={[{ name: "disk_pct", label: t("alert_when_a_disk_is_fuller_than"), type: "number", min: 50, max: 100 }, { name: "disk_forecast_days", label: t("alert_when_a_disk_is_forecast_to"), type: "number", min: 1, max: 90 }, { name: "cpu_temp", label: t("cpu_hotter_than_c"), type: "number", min: 40, max: 120 }, { name: "battery_health", label: t("battery_health_below"), type: "number", min: 1, max: 100 }, { name: "offline_alert_minutes", label: t("alert_when_offline_longer_than"), type: "number", min: 0, help: t("0_never") }]} />
            <Section name="dlp" title={t("data_protection")} values={s.dlp} fields={[{ name: "usb_whitelist", label: t("block_unregistered_usb_drives"), type: "switch" }, { name: "log_file_transfers", label: t("log_files_copied_to_usb_or_cloud"), type: "switch" }, { name: "anomaly_gb_per_hour", label: t("upload_limit_per_hour_gb"), type: "number", min: 0.1 }, { name: "anomaly_sigma", label: t("sensitivity"), type: "number", min: 2, help: t("lower_more_sensitive") }, { name: "auto_isolate", label: t("cut_the_machine_off_after_unusual"), type: "switch" }, { name: "isolate_on_attack", label: t("cut_the_machine_off_when_it"), type: "switch" }, { name: "clipboard_watch", label: t("check_the_clipboard_for_sensitive"), type: "switch", help: t("finds_card_numbers_and_private") }, { name: "clipboard_words", label: t("more_words_to_look_for_separated") }]} />
            <Section name="remote" title={t("remote_access")} values={s.remote} fields={[{ name: "screen", label: t("allow_remote_screens"), type: "switch" }, { name: "ask_user", label: t("ask_before_screen"), type: "switch", help: t("ask_before_screen_help") }, { name: "terminal", label: t("allow_remote_terminals"), type: "switch" }, { name: "require_2fa", label: t("require_2fa"), type: "switch" }]} />
            <Section name="productivity" title={t("productivity")} values={s.productivity} fields={[{ name: "tracking", label: t("record_apps_and_websites"), type: "switch" }, { name: "idle_minutes", label: t("idle_after_minutes"), type: "number", min: 1, max: 120 }]} />
            <Section name="software" title={t("software")} values={s.software} fields={[{ name: "mode", label: t("mode"), type: "select", options: [{ value: "blocklist", label: t("only_the_blocked_list_is_forbidden") }, { value: "allowlist", label: t("everything_not_on_the_allowed_list") }] }]} />
            <Section name="retention" title={t("keep_data_for_days")} values={s.retention} fields={[{ name: "metrics_days", label: t("health_data"), type: "number", min: 1 }, { name: "screenshots_days", label: t("screenshots"), type: "number", min: 1 }, { name: "activity_days", label: t("productivity"), type: "number", min: 1 }, { name: "history_days", label: t("detailed_history"), type: "number", min: 1 }, { name: "reports_days", label: t("reports"), type: "number", min: 1 }]} />
          </Grid>
        </> },
        { key: "network", icon: <ClusterOutlined />, label: t("network_router"), children: <>
          <Intro>{t("network_intro")}</Intro>
          <Grid>
            <Section name="network" title={t("device_discovery")} values={s.network} note={t("only_scan_networks_you_are")} fields={[{ name: "scan_enabled", label: t("scan_automatically"), type: "switch" }, { name: "scan_minutes", label: t("every_minutes"), type: "number", min: 1, max: 1440 }, { name: "subnets", label: t("networks_separated_by_commas"), help: t("such_as_192_168_1_0_24_empty_this") }, { name: "server_addresses", label: t("server_addresses"), help: t("server_addresses_help") }, { name: "rogue_alerts", label: t("alert_about_new_devices"), type: "switch" }, { name: "block_unknown", label: t("block_new_devices_automatically"), type: "switch", help: t("careful_a_colleagues_new_phone_is") }]} />
            <Section name="router" test title="Router" values={s.router} note={t("router_note")} fields={routerFields} />
          </Grid>
        </> },
        { key: "monitoring", icon: <EyeOutlined />, label: t("detailed_monitoring"), children: <>
          <Intro>{t("monitoring_intro")}</Intro>
          <Alert type="warning" showIcon style={{ marginBottom: 16, maxWidth: 980 }} title={t("tell_staff_in_writing_and_check")} description={t("the_agent_tells_each_person_once")} />
          <Grid>
            <Section name="oversight" title={t("transparency_oversight")} values={s.oversight} note={t("oversight_note")} fields={[
              { name: "staff_notice", label: t("how_staff_are_told"), type: "select", help: t("how_staff_are_told_help"), options: [{ value: "written", label: t("notice_written") }, { value: "consent", label: t("notice_consent") }, { value: "none", label: t("notice_none") }] },
              { name: "alert_admin", label: t("alert_admins_when_watched"), type: "switch", help: t("alert_admins_help") },
            ]} />
            <Section name="monitoring" title={t("history_and_screenshots")} values={s.monitoring} fields={[{ name: "history", label: t("record_when_each_app_and_website"), type: "switch" }, { name: "window_titles", label: t("include_window_titles"), type: "switch", help: t("titles_can_show_file_names_and") }, { name: "full_urls", label: t("include_page_addresses"), type: "switch", help: t("without_the_part_after_and_never") }, { name: "screenshot_minutes", label: t("take_a_screenshot_every_minutes"), type: "number", min: 0, max: 480, help: t("0_never_at_least_5_only_while") }, { name: "screenshot_department_id", label: t("only_for_department"), type: "department" }, { name: "screenshot_start", label: t("from"), type: "time" }, { name: "screenshot_end", label: t("until"), type: "time" }]} />
          </Grid>
        </> },
        { key: "reports", icon: <FileTextOutlined />, label: t("reports"), children: <>
          <Intro>{t("reports_intro")}</Intro>
          <Grid><Section name="reports" title={t("automatic_reports")} values={s.reports} note={t("pdf_and_excel_sending_uses_the")} fields={[{ name: "daily", label: t("daily"), type: "switch" }, { name: "weekly", label: t("weekly_monday_to_sunday"), type: "switch" }, { name: "monthly", label: t("monthly"), type: "switch" }, { name: "time", label: t("made_at"), type: "time" }, { name: "language", label: t("language"), type: "select", options: LANGS }, { name: "email", label: t("send_by_email"), type: "switch" }, { name: "recipients", label: t("to_separated_by_commas"), help: t("empty_the_people_who_receive") }]} /></Grid>
        </> },
        { key: "channels", icon: <BellOutlined />, label: t("telegram_slack_discord_email"), children: <>
          <Intro>{t("channels_intro")}</Intro>
          <Grid>
            <Section name="notify" title={t("send_alerts")} values={s.notify} fields={[{ name: "min_severity", label: t("from_severity"), type: "select", options: ["info", "warning", "critical"] }]} />
            <Section name="telegram" test title="Telegram Bot" values={s.telegram} note={t("create_a_bot_with_botfather_and")} fields={[on, { name: "token", label: "Bot Token", type: "password" }, { name: "chat_ids", label: t("chat_ids_that_receive_alerts") }, allowed]} />
            <Section name="slack" test title="Slack" values={s.slack} note={t("alerts_use_the_webhook_the")} fields={[on, { name: "webhook_url", label: "Webhook URL", type: "password" }, { name: "signing_secret", label: "Signing Secret", type: "password" }, allowed]} />
            <Section name="discord" test title="Discord" values={s.discord} note={t("the_crosslab_command_needs_the")} fields={[on, { name: "webhook_url", label: "Webhook URL", type: "password" }, { name: "public_key", label: "Application Public Key" }, allowed]} />
            <Section name="email" test wide title="Email (SMTP)" values={s.email} fields={[on, { name: "host", label: "SMTP Host", help: "smtp.gmail.com" }, { name: "port", label: "Port", type: "number", min: 1, max: 65535 }, { name: "security", label: t("security"), type: "select", options: [{ value: "starttls", label: "STARTTLS (587)" }, { value: "ssl", label: "SSL/TLS (465)" }, { value: "none", label: t("none") }] }, { name: "username", label: "Username" }, { name: "password", label: "Password", type: "password" }, { name: "sender", label: t("settings_from") }, { name: "recipients", label: t("to_separated_by_commas") }]} />
          </Grid>
        </> },
        { key: "system", icon: <DatabaseOutlined />, label: t("updates_database"), children: <>
          <Intro>{t("system_intro")}</Intro>
          <Card title={t("version")} style={{ marginBottom: 16, maxWidth: 760 }} extra={<Button icon={<SyncOutlined />} loading={act.isPending} onClick={() => act.mutate({ path: "/system/check-update", ok: t("checked") })}>{t("check_now")}</Button>}>
            {up?.error && <Alert type="error" showIcon title={up.error} style={{ marginBottom: 12 }} />}
            {up?.update_available && <Alert type="info" showIcon style={{ marginBottom: 12 }} title={t("version_is_available", { version: up.latest })} description={<>{t("on_the_server_run")} <code>python -m app.cli update</code></>} />}
            {up && !up.configured && <Alert type="warning" showIcon style={{ marginBottom: 12 }} title={t("set_the_git_repository_address")} />}
            <Descriptions size="small" bordered column={1} items={[
              { label: t("installed"), children: sys.version }, { label: t("latest"), children: up?.latest ?? "–" }, { label: t("new_commits"), children: up?.new_commits ? t("yes") : t("no_2") }, { label: t("last_checked"), children: when(up?.checked_at) },
              { label: "Agent", children: <>{sys.agent_version} {sys.agents_outdated ? <Tag color="gold">{t("machines_on_another_version", { n: sys.agents_outdated })}</Tag> : null}</> }, { label: t("agent_address"), children: sys.agent_url }, { label: "mTLS", children: sys.mtls ? <Tag color="green">{t("on")}</Tag> : <Tag color="red">{t("off")}</Tag> },
            ]} />
          </Card>
          <Section name="updates" title="Git repository" values={s.updates} note={t("a_new_version_is_a_tag_such_as_v1")} fields={[{ name: "repo_url", label: "Repository URL", help: "https://github.com/your-company/crosslab.git" }, { name: "branch", label: "Branch" }, { name: "auto_check", label: t("check_every_day"), type: "switch" }, { name: "auto_update_agents", label: t("update_agents_automatically"), type: "switch" }]} />
          <Card title="Database" style={{ maxWidth: 760, marginTop: 16 }}>
            <Descriptions size="small" bordered column={1} items={[{ label: t("engine"), children: db.engine }, { label: t("schema_version"), children: <>{db.current} {db.up_to_date ? <Tag color="green">{t("up_to_date")}</Tag> : <Tag color="gold">→ {db.head}</Tag>}</> }, { label: t("all_versions"), children: db.revisions.join(", ") }, { label: t("move_to_another_engine"), children: <code>python -m app.cli db copy postgresql+psycopg://…</code> }]} />
          </Card>
        </> },
      ]} />
    </>
  );
}
