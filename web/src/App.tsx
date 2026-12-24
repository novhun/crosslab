import { AlertOutlined, AppstoreOutlined, ApartmentOutlined, CodeSandboxOutlined, AuditOutlined, BarChartOutlined, BulbOutlined, CustomerServiceOutlined, DashboardOutlined, DesktopOutlined, FileTextOutlined, KeyOutlined, LogoutOutlined, PoweroffOutlined, SafetyOutlined, SettingOutlined, StopOutlined, TeamOutlined, ThunderboltOutlined, UserOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Badge as Count, Button, Dropdown, Grid as AntGrid, Layout, Menu, Result, Spin } from "antd";
import { Component, lazy, Suspense, useEffect, useState, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { api, lang, t, useGet, type Row } from "./lib";
import Account from "./pages/Account";
import Alerts from "./pages/Alerts";
import Audit from "./pages/Audit";
import Device from "./pages/Device";
import Devices from "./pages/Devices";
import Dlp from "./pages/Dlp";
import Home from "./pages/Home";
import Jobs from "./pages/Jobs";
import Login from "./pages/Login";
import Network from "./pages/Network";
import Reports from "./pages/Reports";
import { AccessRules, Organization, Power } from "./pages/Simple";
import Productivity from "./pages/Productivity";
import Settings from "./pages/Settings";
import Software from "./pages/Software";
import Tickets from "./pages/Tickets";
import { RANK } from "./lib";
import { label, UserContext } from "./ui";

/** A page that breaks shows this instead of blanking the whole dashboard. Changing page clears it. */
class PageError extends Component<{ at: string; children: ReactNode }, { at?: string }> {
  state: { at?: string } = {};
  static getDerivedStateFromError = () => ({ at: "" });
  componentDidCatch() {
    this.setState({ at: this.props.at });
  }
  componentDidUpdate() {
    if (this.state.at && this.state.at !== this.props.at) this.setState({ at: undefined });
  }
  render() {
    return this.state.at === undefined ? this.props.children : <Result status="error" title={t("ទំព័រនេះមានបញ្ហា", "This page stopped working")} extra={<Button onClick={() => location.reload()}>{t("បើកឡើងវិញ", "Reload")}</Button>} />;
  }
}

// three.js is large, so it only loads with this page.
const Lab = lazy(() => import("./pages/Lab"));

export const Logo = ({ size = 30 }) => (
  <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden><rect x="4" y="4" width="56" height="56" rx="14" fill="#1677ff" /><path d="M18 33l10 10 18-21" stroke="#fff" strokeWidth="7" fill="none" strokeLinecap="round" strokeLinejoin="round" /></svg>
);

// Which queries a nudge from the server makes stale.
const TOPICS: Record<string, string[]> = {
  devices: ["/devices", "/overview", "/network"], hosts: ["/hosts", "/overview"], alerts: ["/alerts", "/overview"], commands: ["/jobs", "/devices/"], events: ["/usb-events", "/file-transfers", "/overview", "/devices/"], tickets: ["/tickets", "/overview"],
};

function useLive(on: boolean) {
  const client = useQueryClient();
  useEffect(() => {
    if (!on) return;
    let ws: WebSocket, timer: number, closed = false;
    const connect = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/ws`);
      ws.onmessage = (e) => {
        const stale = TOPICS[JSON.parse(e.data).topic] ?? [];
        client.invalidateQueries({ predicate: (q) => stale.some((p) => String(q.queryKey[0]).startsWith(p)) });
      };
      ws.onclose = () => {
        if (!closed) timer = window.setTimeout(connect, 5000);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws.close();
    };
  }, [on, client]);
}

export default function App({ dark, toggleTheme }: { dark: boolean; toggleTheme: () => void }) {
  const session = useGet<Row>("/session", { refetchInterval: 300000 });
  const user = session.data?.user;
  useLive(!!user);
  if (session.isLoading) return <div className="login"><Spin size="large" /></div>;
  if (session.isError) return <Result status="warning" title={t("ភ្ជាប់ទៅ server មិនបាន", "The server cannot be reached")} extra={<Button onClick={() => session.refetch()}>{t("ព្យាយាមម្តងទៀត", "Try again")}</Button>} />;
  if (!user) return <Login setup={session.data?.setup_required} />;
  return <UserContext.Provider value={user}><Shell user={user} version={session.data!.version} dark={dark} toggleTheme={toggleTheme} /></UserContext.Provider>;
}

function Shell({ user, version, dark, toggleTheme }: { user: Row; version: string; dark: boolean; toggleTheme: () => void }) {
  const go = useNavigate();
  const at = "/" + useLocation().pathname.split("/")[1];
  const client = useQueryClient();
  const wide = AntGrid.useBreakpoint().lg;
  const [folded, setFolded] = useState(false);
  const overview = useGet<Row>("/overview").data;
  const open = Object.values(overview?.alerts ?? {}).reduce((a: number, b) => a + (b as number), 0);
  const admin = user.role === "admin";
  const item = (key: string, icon: any, text: string, count = 0) => ({ key, icon, label: count ? <span>{text} <Count count={count} size="small" /></span> : text });
  const manager = user.role === "manager";
  const auditor = ["admin", "auditor"].includes(user.role);
  const small = !wide || folded;
  // Folded, there is no room for a heading: a line separates the groups instead.
  const group = (key: string, title: string, children: ReturnType<typeof item>[]) => (small ? [{ key: `${key}-line`, type: "divider" as const }, ...children] : [{ key, type: "group" as const, label: title, children }]);
  const home = item("/", <DashboardOutlined />, t("ទិដ្ឋភាពរួម", "Overview"));
  const productivity = item("/productivity", <BarChartOutlined />, t("ផលិតភាព", "Productivity"));
  const reports = item("/reports", <FileTextOutlined />, t("របាយការណ៍", "Reports"));
  const menu = manager ? [home, productivity, reports] : [
    home,
    item("/lab", <CodeSandboxOutlined />, t("Lab 3D និងបញ្ជា", "3D command center")),
    ...group("g-assets", t("ម៉ាស៊ីន និងបណ្តាញ", "Machines & network"), [
      item("/devices", <DesktopOutlined />, t("ម៉ាស៊ីន", "Machines")),
      item("/network", <ApartmentOutlined />, t("បណ្តាញ", "Network"), overview?.unknown_hosts),
      item("/software", <AppstoreOutlined />, t("កម្មវិធី និង License", "Software & licenses")),
    ]),
    ...group("g-control", t("ការបញ្ជា", "Control"), [
      item("/jobs", <ThunderboltOutlined />, t("បញ្ជាពីចម្ងាយ", "Remote jobs")),
      item("/power", <PoweroffOutlined />, t("កាលវិភាគបិទបើក", "Power schedule")),
      item("/rules", <StopOutlined />, t("ច្បាប់តាមផ្នែក", "Access rules")),
    ]),
    ...group("g-security", t("សុវត្ថិភាព", "Security"), [
      item("/alerts", <AlertOutlined />, t("ការជូនដំណឹង", "Alerts"), open),
      item("/dlp", <SafetyOutlined />, t("ការពារទិន្នន័យ", "Data protection")),
      ...(auditor ? [item("/audit", <AuditOutlined />, t("កំណត់ត្រាសវនកម្ម", "Audit log"))] : []),
    ]),
    ...group("g-people", t("បុគ្គលិក និងជំនួយ", "People & support"), [
      item("/tickets", <CustomerServiceOutlined />, t("សំណើជំនួយ", "Tickets"), overview?.tickets),
      productivity,
      ...(admin ? [reports] : []),
    ]),
    ...(admin ? group("g-system", t("ប្រព័ន្ធ", "System"), [item("/organization", <TeamOutlined />, t("ផ្នែក និងអ្នកប្រើ", "Departments & users")), item("/settings", <SettingOutlined />, t("ការកំណត់", "Settings"))]) : []),
  ];
  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Sider width={250} theme={dark ? "dark" : "light"} collapsible collapsed={small} trigger={wide ? undefined : null} onCollapse={setFolded} style={{ position: "sticky", top: 0, height: "100vh", overflow: "auto" }}>
        <div className="brand"><Logo />{!small && "CrossLab"}</div>
        <Menu className="side" mode="inline" theme={dark ? "dark" : "light"} selectedKeys={[at]} items={menu} onClick={(e) => go(e.key)} style={{ background: "transparent", borderInlineEnd: 0 }} />
      </Layout.Sider>
      <Layout>
        <Layout.Header style={{ display: "flex", justifyContent: "flex-end", alignItems: "center", gap: 8, padding: "0 20px" }}>
          <Button type="text" onClick={() => { localStorage.setItem("lang", lang === "km" ? "en" : "km"); location.reload(); }}>{lang === "km" ? "English" : "ខ្មែរ"}</Button>
          <Button type="text" icon={<BulbOutlined />} onClick={toggleTheme} aria-label={t("ប្តូរពន្លឺ", "Switch theme")} />
          <Dropdown menu={{ items: [
            { key: "me", icon: <KeyOutlined />, label: t("គណនីខ្ញុំ", "My account"), onClick: () => go("/account") },
            { key: "out", icon: <LogoutOutlined />, label: t("ចាកចេញ", "Sign out"), onClick: async () => { await api("/logout", "POST").catch(() => null); client.clear(); location.href = "/"; } },
          ] }}><Button type="text" icon={<UserOutlined />}>{user.full_name || user.username} · {label(user.role)}</Button></Dropdown>
        </Layout.Header>
        <Layout.Content style={{ padding: 20, minWidth: 0 }}>
          <PageError at={at}><Routes>
            <Route path="/" element={<Home />} />
            <Route path="/productivity" element={<Productivity />} />
            <Route path="/account" element={<Account />} />
            {(admin || manager) && <Route path="/reports" element={<Reports />} />}
            {!manager && <>
            <Route path="/devices" element={<Devices />} />
            <Route path="/lab" element={<Suspense fallback={<Spin size="large" />}><Lab dark={dark} /></Suspense>} />
            <Route path="/network" element={<Network />} />
            <Route path="/devices/:id" element={<Device />} />
            <Route path="/alerts" element={<Alerts />} />
            <Route path="/tickets" element={<Tickets />} />
            <Route path="/software" element={<Software />} />
            <Route path="/dlp" element={<Dlp />} />
            <Route path="/jobs" element={<Jobs />} />
            <Route path="/power" element={<Power />} />
            <Route path="/rules" element={<AccessRules />} />
            </>}
            {["admin", "auditor"].includes(user.role) && <Route path="/audit" element={<Audit />} />}
            {RANK[user.role] >= 3 && <Route path="/organization" element={<Organization />} />}
            {RANK[user.role] >= 3 && <Route path="/settings" element={<Settings />} />}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes></PageError>
        </Layout.Content>
        <Layout.Footer style={{ textAlign: "center", padding: 12, color: "var(--muted)" }}>CrossLab {version}</Layout.Footer>
      </Layout>
    </Layout>
  );
}
