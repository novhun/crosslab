import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Form, Input } from "antd";
import { useState } from "react";
import { Logo } from "../App";
import { api, t, type Row } from "../lib";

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
  const need = [{ required: true, message: t("ត្រូវបំពេញ", "Required") }];
  return (
    <div className="login">
      <Card>
        <div style={{ textAlign: "center", marginBottom: 20 }}>
          <Logo size={52} />
          <h1 style={{ fontSize: 22, margin: "8px 0 0" }}>{setup ? t("បង្កើតគណនីអ្នកគ្រប់គ្រង", "Create the admin account") : "CrossLab"}</h1>
        </div>
        {error && <Alert type="error" title={error} showIcon style={{ marginBottom: 16 }} />}
        <Form layout="vertical" onFinish={submit} requiredMark={false}>
          {setup && <Form.Item name="code" label={t("លេខកូដដំឡើង", "Setup code")} extra={t("មើលក្នុងផ្ទាំង Terminal ដែលបើក server", "Shown in the terminal where the server runs")} rules={need}><Input autoFocus /></Form.Item>}
          {setup && <Form.Item name="full_name" label={t("ឈ្មោះពេញ", "Full name")} initialValue=""><Input /></Form.Item>}
          <Form.Item name="username" label={t("ឈ្មោះអ្នកប្រើ", "Username")} rules={need}><Input autoComplete="username" autoFocus={!setup} disabled={otp} /></Form.Item>
          <Form.Item name="password" label={t("ពាក្យសម្ងាត់", "Password")} extra={setup ? t("យ៉ាងតិច ១០ តួ", "At least 10 characters") : undefined} rules={need}><Input.Password autoComplete={setup ? "new-password" : "current-password"} disabled={otp} /></Form.Item>
          {otp && <Form.Item name="otp" label={t("លេខកូដ ៦ ខ្ទង់ពីកម្មវិធី Authenticator", "6-digit code from your authenticator app")} rules={need}><Input autoFocus inputMode="numeric" autoComplete="one-time-code" /></Form.Item>}
          <Button type="primary" htmlType="submit" block size="large" loading={busy}>{setup ? t("បង្កើត", "Create") : t("ចូល", "Sign in")}</Button>
        </Form>
      </Card>
    </div>
  );
}
