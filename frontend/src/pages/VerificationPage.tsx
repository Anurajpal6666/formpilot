import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { api } from "../api";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { useLanguage } from "../i18n";
import type { ApplicationDetail } from "../types";

export function VerificationPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { t, tField, tCheck } = useLanguage();

  const [app, setApp] = useState<ApplicationDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const runCheck = async () => {
    if (!id) return;
    setLoading(true);
    setError("");
    try {
      const updated = await api.verifyApplication(id);
      setApp(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Verification check failed.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    runCheck();
  }, [id]);

  if (loading) {
    return <div className="max-w-4xl mx-auto px-4 py-12 text-sm text-slate-500">{t("ver_loading")}</div>;
  }
  if (!app || !app.verification) {
    return <div className="max-w-4xl mx-auto px-4 py-12 text-sm text-red-700">{error || "Could not load verification."}</div>;
  }

  const v = app.verification;

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      <WorkflowStepper appId={app.id} currentStep="verify" />

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6">
        <div>
          <h1 className="text-2xl font-bold text-navy-900">{t("ver_title")}</h1>
          <p className="text-sm text-slate-600 mt-1">{t("ver_sub")}</p>
        </div>
        <button
          type="button"
          onClick={runCheck}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-white border border-slate-300 text-sm font-medium text-navy-800 hover:bg-slate-50 whitespace-nowrap shrink-0"
        >
          <RefreshCw className="w-4 h-4" />
          {t("ver_rerun")}
        </button>
      </div>

      {/* Overall Status Banner */}
      {v.ready_for_preview ? (
        <div className="mb-6 p-5 rounded-xl bg-emerald-50 border border-emerald-200 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <ShieldCheck className="w-6 h-6 text-emerald-700 shrink-0 mt-0.5" />
            <div>
              <h2 className="font-bold text-emerald-900">{t("ver_pass_title")}</h2>
              <p className="text-sm text-emerald-800 mt-0.5">{t("ver_pass_sub")}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => navigate(`/applications/${app.id}/preview`)}
            className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-emerald-700 text-white text-sm font-semibold hover:bg-emerald-800 shrink-0"
          >
            {t("ver_preview_btn")}
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      ) : (
        <div className="mb-6 p-5 rounded-xl bg-red-50 border border-red-200 flex items-start gap-3">
          <AlertCircle className="w-6 h-6 text-red-700 shrink-0 mt-0.5" />
          <div>
            <h2 className="font-bold text-red-900">
              {v.blocking_count} {t("ver_fail_title")}
            </h2>
            <p className="text-sm text-red-800 mt-0.5">{t("ver_fail_sub")}</p>
          </div>
        </div>
      )}

      {/* 5 Check Categories Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5 mb-7">
        {v.checks.map((c) => (
          <div key={c.key} className="bg-white border border-slate-200 rounded-xl p-4 flex items-start gap-3">
            {c.status === "pass" ? (
              <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
            ) : c.status === "warning" ? (
              <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
            ) : (
              <AlertCircle className="w-5 h-5 text-red-600 shrink-0 mt-0.5" />
            )}
            <div>
              <p className="text-sm font-semibold text-navy-900">{tCheck(c.key, c.title)}</p>
              <p className="text-xs text-slate-500 mt-0.5">
                {c.count === 0 ? t("ver_no_issues") : `${c.count} ${t("ver_flagged")}`}
              </p>
            </div>
          </div>
        ))}
      </div>

      {/* Detailed Issue List */}
      {v.issues.length > 0 && (
        <div className="bg-white border border-slate-200 rounded-xl overflow-hidden mb-7">
          <div className="px-5 py-3.5 border-b border-slate-300 bg-navy-900 text-white">
            <h2 className="font-semibold text-sm">{t("ver_items_review")} ({v.issues.length})</h2>
          </div>
          <div className="divide-y divide-slate-200">
            {v.issues.map((issue, idx) => (
              <div key={`${issue.field_id}-${idx}`} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-start gap-2.5">
                  {issue.severity === "error" ? (
                    <AlertCircle className="w-4 h-4 text-red-600 mt-0.5 shrink-0" />
                  ) : (
                    <AlertTriangle className="w-4 h-4 text-amber-600 mt-0.5 shrink-0" />
                  )}
                  <div>
                    <p className="text-sm font-semibold text-navy-900">
                      {tField(issue.label)}{" "}
                      <span className="text-xs font-mono font-normal text-slate-500">· {t("analysis_page")} {issue.page_number}</span>
                    </p>
                    <p className="text-xs text-slate-600 mt-0.5">{issue.message}</p>
                  </div>
                </div>
                <Link
                  to={
                    issue.fix_route === "analysis"
                      ? `/applications/${app.id}/analysis`
                      : `/applications/${app.id}/fill`
                  }
                  className="px-3 py-1.5 rounded-lg bg-white border border-slate-300 text-xs font-semibold text-navy-800 hover:bg-slate-100 shrink-0 text-center"
                >
                  {issue.fix_route === "analysis" ? t("ver_fix_analysis") : t("ver_fix_form")}
                </Link>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="flex items-center justify-between gap-3">
        <Link
          to={`/applications/${app.id}/fill`}
          className="px-4 py-2.5 rounded-lg bg-white border border-slate-300 text-sm font-semibold text-navy-800 hover:bg-slate-50"
        >
          {t("ver_back_form")}
        </Link>
        <button
          type="button"
          disabled={!v.ready_for_preview}
          onClick={() => navigate(`/applications/${app.id}/preview`)}
          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700 disabled:opacity-40"
        >
          {t("ver_preview_btn")}
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}
