import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Form, Input } from "antd";
import { useState } from "react";
import { Logo } from "../App";
import { page } from "../i18n";
import { api, type Row } from "../lib";
import { LanguagePicker } from "../ui";

const t = page("login");

export default function Login({ setup }: { setup: boolean }) {
  const client = useQueryClient();
  const [error, setError] = useState("");
  const [otp, setOtp] = useState(false);
  const [busy, setBusy] = useState(false);
  const submit = async (v: Row) => {
    setBusy(true);
    setError("");
    try {
      const r = await api(setup ? "/setup" : "/login", "POST", v);
      if (r.otp_required) setOtp(true);
      else await client.invalidateQueries({ queryKey: ["/session"] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const need = [{ required: true, message: t("required") }];
  return (
    <div className="login">
      <div className="login-lang"><LanguagePicker /></div>
      <Card>
        <div style={{ textAlign: "center", marginBottom: 20 }}>
          <Logo size={150} />
          <h1 style={{ fontSize: 22, margin: "8px 0 0" }}>{setup ? t("create_the_admin_account") : "CrossLab"}</h1>
        </div>
        {error && <Alert type="error" title={error} showIcon style={{ marginBottom: 16 }} />}
        <Form layout="vertical" onFinish={submit} requiredMark={false}>
          {setup && <Form.Item name="code" label={t("setup_code")} extra={t("shown_in_the_terminal_where_the")} rules={need}><Input autoFocus /></Form.Item>}
          {setup && <Form.Item name="full_name" label={t("full_name")} initialValue=""><Input /></Form.Item>}
          <Form.Item name="username" label={t("username")} rules={need}><Input autoComplete="username" autoFocus={!setup} disabled={otp} /></Form.Item>
          <Form.Item name="password" label={t("password")} extra={setup ? t("at_least_10_characters") : undefined} rules={need}><Input.Password autoComplete={setup ? "new-password" : "current-password"} disabled={otp} /></Form.Item>
          {otp && <Form.Item name="otp" label={t("6_digit_code_from_your")} rules={need}><Input autoFocus inputMode="numeric" autoComplete="one-time-code" /></Form.Item>}
          <Button type="primary" htmlType="submit" block size="large" loading={busy}>{setup ? t("create") : t("sign_in")}</Button>
        </Form>
      </Card>
    </div>
  );
}
