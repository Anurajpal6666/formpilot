import React, { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { FileCheck2, AlertCircle } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../AuthContext";
import { useLanguage } from "../i18n";

export function LoginPage() {
  const { setUser } = useAuth();
  const { t } = useLanguage();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const nextPath = params.get("next") || "/dashboard";

  const [mode, setMode] = useState<"login" | "register">("login");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [phoneNumber, setPhoneNumber] = useState("");
  const [city, setCity] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const res =
        mode === "register"
          ? await api.register({
              full_name: fullName,
              email,
              password,
              phone_number: phoneNumber || undefined,
              city: city || undefined,
            })
          : await api.login({ email, password });
      setUser(res.user);
      navigate(nextPath);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleDemoLogin = async () => {
    setError("");
    setBusy(true);
    try {
      const res = await api.demoLogin();
      setUser(res.user);
      navigate(nextPath);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Demo sign-in failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-md mx-auto px-4 py-12">
      <div className="bg-white border border-slate-300 rounded overflow-hidden shadow-sm">
        <div className="bg-navy-900 text-white px-6 py-4 flex items-center gap-3">
          <span className="w-9 h-9 rounded bg-white text-brand-600 flex items-center justify-center shrink-0">
            <FileCheck2 className="w-5 h-5" />
          </span>
          <div>
            <h1 className="text-lg font-bold">
              {mode === "login" ? t("login_title") : t("register_title")}
            </h1>
            <p className="text-xs text-slate-300">{t("login_sub")}</p>
          </div>
        </div>

        <div className="p-6">

        <div className="grid grid-cols-2 bg-slate-100 p-1 rounded-lg mb-5">
          <button
            type="button"
            onClick={() => { setMode("login"); setError(""); }}
            className={`py-1.5 text-sm font-medium rounded-md transition-colors ${
              mode === "login" ? "bg-white text-navy-900 shadow-sm" : "text-slate-600"
            }`}
          >
            {t("login_tab_signin")}
          </button>
          <button
            type="button"
            onClick={() => { setMode("register"); setError(""); }}
            className={`py-1.5 text-sm font-medium rounded-md transition-colors ${
              mode === "register" ? "bg-white text-navy-900 shadow-sm" : "text-slate-600"
            }`}
          >
            {t("login_tab_register")}
          </button>
        </div>

        {error && (
          <div className="mb-4 p-3 rounded-lg bg-red-50 border border-red-200 text-red-800 text-sm flex items-start gap-2">
            <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" && (
            <div>
              <label className="block text-sm font-medium text-navy-800 mb-1" htmlFor="fullName">
                {t("lbl_full_name")}
              </label>
              <input
                id="fullName"
                type="text"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Aarav Sharma"
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
          )}

          <div>
            <label className="block text-sm font-medium text-navy-800 mb-1" htmlFor="email">
              {t("lbl_email")}
            </label>
            <input
              id="email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.org"
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-navy-800 mb-1" htmlFor="password">
              {t("lbl_password")}
            </label>
            <input
              id="password"
              type="password"
              required
              minLength={mode === "register" ? 8 : 1}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === "register" ? t("ph_password_new") : t("ph_password_enter")}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
            />
          </div>

          {mode === "register" && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-navy-800 mb-1" htmlFor="regPhone">
                  {t("lbl_phone_opt")}
                </label>
                <input
                  id="regPhone"
                  type="text"
                  value={phoneNumber}
                  onChange={(e) => setPhoneNumber(e.target.value)}
                  placeholder="+91 98000 12345"
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-navy-800 mb-1" htmlFor="regCity">
                  {t("lbl_city_opt")}
                </label>
                <input
                  id="regCity"
                  type="text"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  placeholder="Kolkata / Pune"
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>
            </div>
          )}

          <button
            type="submit"
            disabled={busy}
            className="w-full py-2.5 rounded-lg bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700 disabled:opacity-60"
          >
            {busy ? t("btn_please_wait") : mode === "login" ? t("login_tab_signin") : t("login_tab_register")}
          </button>
        </form>

        <div className="mt-6 pt-5 border-t border-slate-200">
          <p className="text-xs text-slate-600 mb-2.5">{t("login_demo_hint")}</p>
          <button
            type="button"
            disabled={busy}
            onClick={handleDemoLogin}
            className="w-full py-2.5 rounded bg-slate-100 text-navy-900 text-sm font-semibold hover:bg-slate-200 border border-slate-300"
          >
            {t("login_demo_btn")}
          </button>
        </div>
        </div>
      </div>
    </div>
  );
}
