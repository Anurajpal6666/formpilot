import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertCircle, CheckCircle2, FileUp, Loader2, Save, Shield, Trash2 } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../AuthContext";
import { ReadAloudButton } from "../components/ReadAloudButton";
import { useLanguage } from "../i18n";
import type { ProfileItem } from "../types";

const BASIC_FIELDS = [
  { key: "full_name", labelKey: "profile_f_full_name", type: "text", placeholder: "Aarav Sharma", category: "identity" },
  { key: "date_of_birth", labelKey: "profile_f_dob", type: "date", placeholder: "", category: "identity" },
  { key: "email_address", labelKey: "profile_f_email", type: "email", placeholder: "aarav@example.org", category: "contact" },
  { key: "phone_number", labelKey: "profile_f_phone", type: "text", placeholder: "+91 98000 12345", category: "contact" },
  { key: "home_address", labelKey: "profile_f_address", type: "text", placeholder: "24 Green Park Road", category: "contact" },
  { key: "city", labelKey: "profile_f_city", type: "text", placeholder: "Kolkata / Pune", category: "contact" },
  { key: "state", labelKey: "profile_f_state", type: "text", placeholder: "West Bengal / Maharashtra", category: "contact" },
  { key: "postal_pin_code", labelKey: "profile_f_pin", type: "text", placeholder: "700001", category: "contact" },
  { key: "education_details", labelKey: "profile_f_education", type: "text", placeholder: "B.Tech / B.A. / Higher Secondary", category: "education" },
];

export function ProfilePage() {
  const { t, tField } = useLanguage();
  const { setUser } = useAuth();
  const navigate = useNavigate();
  const [items, setItems] = useState<ProfileItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<{ id: string; action: string; resource_id: string; outcome: string; created_at: string }[]>([]);
  const [basicValues, setBasicValues] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Voluntary document extraction state
  const [docConsent, setDocConsent] = useState(false);
  const [extractingDoc, setExtractingDoc] = useState(false);
  const [docSuggestions, setDocSuggestions] = useState<
    { field_key: string; label: string; value: string; category: string; confidence: number; page_number: number }[]
  >([]);
  const [skippedSensitive, setSkippedSensitive] = useState<string[]>([]);

  const load = async () => {
    setLoading(true);
    try {
      const [res, logs] = await Promise.all([api.getProfile(), api.getAuditLogs().catch(() => [])]);
      setItems(res.items);
      setAuditLogs(logs);
      const map: Record<string, string> = {};
      res.items.forEach((it) => {
        map[it.field_key] = it.value;
      });
      setBasicValues(map);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load saved profile.");
    } finally {
      setLoading(false);
    }
  };

  const handleDeleteAccount = async () => {
    if (!window.confirm("Permanently delete your account, all uploaded documents, and all saved profile data? This cannot be undone.")) {
      return;
    }
    try {
      await api.deleteAccount();
      setUser(null);
      navigate("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete account.");
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleSaveBasicProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setNotice("");
    setSaving(true);
    try {
      let savedCount = 0;
      for (const f of BASIC_FIELDS) {
        const val = (basicValues[f.key] || "").trim();
        if (val) {
          await api.upsertProfileItem({
            field_key: f.key,
            label: t(f.labelKey),
            value: val,
            category: f.category,
          });
          savedCount += 1;
        }
      }
      await load();
      setNotice(`Saved ${savedCount} profile detail(s). FormPilot will reuse them automatically on future forms.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save profile.");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (fieldKey: string) => {
    setError("");
    setNotice("");
    try {
      await api.deleteProfileItem(fieldKey);
      setItems((prev) => prev.filter((it) => it.field_key !== fieldKey));
      setBasicValues((prev) => {
        const next = { ...prev };
        delete next[fieldKey];
        return next;
      });
      setNotice("Saved detail removed.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete item.");
    }
  };

  const handleExtractDoc = async (file: File | null) => {
    if (!file) return;
    if (!docConsent) {
      setError(t("common_consent_err"));
      return;
    }
    setError("");
    setNotice("");
    setExtractingDoc(true);
    try {
      const res = await api.extractProfileDocument(file, true);
      setDocSuggestions(res.suggestions);
      setSkippedSensitive(res.skipped_sensitive);
      if (!res.suggestions.length) {
        setNotice("No new reusable non-sensitive fields were found in this document.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read document.");
    } finally {
      setExtractingDoc(false);
    }
  };

  const handleApproveSuggestion = async (s: { field_key: string; label: string; value: string; category: string }) => {
    setError("");
    try {
      await api.upsertProfileItem(s);
      setDocSuggestions((prev) => prev.filter((x) => x.field_key !== s.field_key));
      await load();
      setNotice(`Saved "${s.label}" to your profile.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save extracted detail.");
    }
  };

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      <div className="flex items-start justify-between gap-4 mb-6">
        <div>
          <h1 className="text-2xl font-bold text-navy-900">{t("profile_title")}</h1>
          <p className="text-sm text-slate-600 mt-1">{t("profile_sub")}</p>
        </div>
        <ReadAloudButton text={`${t("profile_title")}. ${t("profile_sub")}`} />
      </div>

      <div className="mb-6 p-4 rounded-xl bg-slate-100 border border-slate-200 flex items-start gap-3">
        <Shield className="w-5 h-5 text-brand-600 shrink-0 mt-0.5" />
        <p className="text-xs text-slate-700 leading-relaxed">
          <strong className="text-navy-900">{t("profile_privacy_bold")}</strong> {t("profile_privacy_text")}
        </p>
      </div>

      {error && (
        <div className="mb-4 p-3 rounded-lg bg-red-50 border border-red-200 text-red-800 text-sm flex items-start gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {notice && (
        <div className="mb-4 p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Guided Basic Profile Form */}
      <form onSubmit={handleSaveBasicProfile} className="bg-white border border-slate-200 rounded-xl p-6 mb-6">
        <h2 className="font-semibold text-base text-navy-900 mb-4">{t("profile_basic_title")}</h2>
        {loading ? (
          <p className="text-sm text-slate-500">…</p>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {BASIC_FIELDS.map((f) => (
              <div key={f.key} className={f.key === "home_address" || f.key === "education_details" ? "sm:col-span-2" : ""}>
                <div className="flex items-center justify-between mb-1">
                  <label htmlFor={`prof_${f.key}`} className="text-sm font-medium text-navy-800">
                    {t(f.labelKey)}
                  </label>
                  {basicValues[f.key] && (
                    <button
                      type="button"
                      onClick={() => handleDelete(f.key)}
                      className="text-xs text-slate-400 hover:text-red-700 inline-flex items-center gap-1"
                    >
                      <Trash2 className="w-3 h-3" /> {t("profile_clear")}
                    </button>
                  )}
                </div>
                <input
                  id={`prof_${f.key}`}
                  type={f.type}
                  value={basicValues[f.key] || ""}
                  onChange={(e) => setBasicValues((prev) => ({ ...prev, [f.key]: e.target.value }))}
                  placeholder={f.placeholder}
                  className="w-full px-3.5 py-2.5 rounded-lg border border-slate-300 text-sm"
                />
              </div>
            ))}
          </div>
        )}
        <div className="mt-5 flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700 disabled:opacity-50"
          >
            <Save className="w-4 h-4" />
            {saving ? t("analysis_saving") : t("profile_save_btn")}
          </button>
        </div>
      </form>

      <section className="bg-white border border-slate-200 rounded-xl p-6">
        <h2 className="font-semibold text-base text-navy-900">{t("profile_doc_title")}</h2>
        <p className="text-xs text-slate-600 mt-1 mb-3">{t("profile_doc_sub")}</p>

        <label className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex items-start gap-2.5 cursor-pointer mb-3">
          <input
            type="checkbox"
            checked={docConsent}
            onChange={(e) => setDocConsent(e.target.checked)}
            className="mt-0.5 rounded border-slate-300 text-brand-600"
          />
          <span className="text-xs text-slate-700">{t("profile_doc_consent")}</span>
        </label>

        <label
          className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-semibold border ${
            docConsent && !extractingDoc
              ? "bg-white border-slate-300 text-navy-900 hover:bg-slate-50 cursor-pointer"
              : "bg-slate-100 text-slate-400 border-slate-200 cursor-not-allowed"
          }`}
        >
          {extractingDoc ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileUp className="w-4 h-4 text-brand-600" />}
          {extractingDoc ? t("profile_doc_reading") : t("profile_doc_upload")}
          <input
            type="file"
            accept=".pdf,.jpg,.jpeg,.png"
            disabled={!docConsent || extractingDoc}
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0] || null;
              e.target.value = "";
              handleExtractDoc(f);
            }}
          />
        </label>

        {skippedSensitive.length > 0 && (
          <p className="mt-3 text-xs text-slate-500">
            {t("profile_skipped_sensitive")}: {skippedSensitive.join(", ")}.
          </p>
        )}

        {docSuggestions.length > 0 && (
          <div className="mt-4 space-y-2.5">
            <p className="text-xs font-semibold text-navy-900">{t("profile_review_extracted")}</p>
            {docSuggestions.map((s) => (
              <div
                key={s.field_key}
                className="p-3 rounded bg-brand-50 border border-brand-100 flex items-center justify-between gap-3"
              >
                <div className="text-xs">
                  <span className="text-slate-600 block">
                    {tField(s.label)} ({Math.round(s.confidence * 100)}% {t("profile_confidence")} · {t("analysis_page")} {s.page_number})
                  </span>
                  <strong className="text-sm text-navy-900">{s.value}</strong>
                </div>
                <button
                  type="button"
                  onClick={() => handleApproveSuggestion(s)}
                  className="px-3 py-1.5 rounded-lg bg-brand-600 text-white text-xs font-semibold hover:bg-brand-700 shrink-0"
                >
                  {t("profile_doc_approve")}
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Privacy, Security Activity & Account Deletion Controls */}
      <section className="mt-6 bg-white border border-slate-300 rounded divide-y divide-slate-200">
        <div className="p-6">
          <h2 className="font-semibold text-base text-navy-900">{t("profile_audit_title")}</h2>
          <p className="text-xs text-slate-500 mt-0.5 mb-3">
            {t("profile_audit_sub")}
          </p>
          {auditLogs.length === 0 ? (
            <p className="text-xs text-slate-500">{t("profile_audit_empty")}</p>
          ) : (
            <ul className="divide-y divide-slate-100 text-xs">
              {auditLogs.slice(0, 6).map((log) => (
                <li key={log.id} className="py-2 flex items-center justify-between gap-3">
                  <span className="font-medium text-navy-900">{log.action.replaceAll("_", " ")}</span>
                  <span className="text-slate-500 font-mono">
                    {log.outcome} · {new Date(log.created_at).toLocaleString()}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h3 className="font-semibold text-sm text-red-800">{t("profile_delete_title")}</h3>
            <p className="text-xs text-slate-600 mt-0.5">
              {t("profile_delete_sub")}
            </p>
          </div>
          <button
            type="button"
            onClick={handleDeleteAccount}
            className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded border border-red-300 bg-white text-xs font-semibold text-red-700 hover:bg-red-50 shrink-0"
          >
            <Trash2 className="w-3.5 h-3.5" />
            {t("profile_delete_btn")}
          </button>
        </div>
      </section>
    </div>
  );
}
