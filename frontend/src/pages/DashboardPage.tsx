import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  FileText,
  FileUp,
  Plus,
  Trash2,
  UserCheck,
} from "lucide-react";
import { api } from "../api";
import { StatusBadge } from "../components/StatusBadge";
import { useLanguage } from "../i18n";
import type { DashboardPayload } from "../types";

export function DashboardPage() {
  const navigate = useNavigate();
  const { t } = useLanguage();
  const [data, setData] = useState<DashboardPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.getDashboard();
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load dashboard.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleDelete = async (id: string, title: string) => {
    if (!window.confirm(`Delete "${title}"?`)) return;
    try {
      await api.deleteApplication(id);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete application.");
    }
  };

  const getResumePath = (status: string, id: string) => {
    if (status === "ready_for_submission") return `/applications/${id}/preview`;
    if (status === "in_progress") return `/applications/${id}/fill`;
    return `/applications/${id}/analysis`;
  };

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-5 border-b-2 border-navy-900 mb-6">
        <div>
          <h1 className="text-2xl font-bold text-navy-900">{t("dash_title")}</h1>
          <p className="text-sm text-slate-700 mt-1">{t("dash_sub")}</p>
        </div>
        <Link
          to="/upload"
          className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700 shrink-0"
        >
          <Plus className="w-4 h-4" />
          {t("dash_upload_btn")}
        </Link>
      </div>

      {error && (
        <div className="mb-5 p-3.5 rounded bg-red-50 border-l-4 border-red-700 text-red-900 text-sm flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </span>
          <button
            type="button"
            onClick={load}
            className="px-3 py-1 rounded bg-white border border-red-300 text-xs font-semibold text-red-800 hover:bg-red-100 shrink-0"
          >
            {t("common_retry")}
          </button>
        </div>
      )}

      <div className="bg-white border border-slate-300 rounded overflow-hidden mb-6">
        <div className="px-5 py-3.5 border-b border-slate-300 bg-navy-900 text-white flex items-center justify-between">
          <h2 className="font-semibold text-sm">
            {t("dash_recent")} ({loading ? "…" : data?.recent_applications.length ?? 0})
          </h2>
          {data && data.stats.ready_for_submission > 0 && (
            <span className="text-xs text-emerald-200 font-medium">
              {data.stats.ready_for_submission} {t("dash_ready_download")}
            </span>
          )}
        </div>

        {loading ? (
          <div className="p-8 text-center text-sm text-slate-600">{t("dash_loading")}</div>
        ) : !data?.recent_applications.length ? (
          <div className="p-10 text-center">
            <FileUp className="w-8 h-8 text-slate-400 mx-auto mb-3" />
            <p className="font-semibold text-navy-900">{t("dash_empty_title")}</p>
            <p className="text-sm text-slate-600 mt-1 mb-4">{t("dash_empty_sub")}</p>
            <Link
              to="/upload"
              className="inline-flex items-center gap-2 px-4 py-2 rounded bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700"
            >
              {t("dash_empty_btn")}
            </Link>
          </div>
        ) : (
          <div className="divide-y divide-slate-200">
            {data.recent_applications.map((app) => {
              const pct = app.total_fields ? Math.round((app.answered_fields / app.total_fields) * 100) : 0;
              return (
                <div
                  key={app.id}
                  className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 hover:bg-slate-50 transition-colors"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2.5 flex-wrap">
                      <FileText className="w-4 h-4 text-brand-600 shrink-0" />
                      <h3 className="font-semibold text-sm text-navy-900 truncate">{app.title}</h3>
                      <StatusBadge status={app.status} />
                    </div>
                    <div className="mt-2 flex items-center gap-3 text-xs text-slate-600">
                      <span>
                        {app.answered_fields}/{app.total_fields} {t("dash_answered")} ({pct}%)
                      </span>
                      {app.flagged_count > 0 && (
                        <span className="text-red-700 font-semibold">
                          · {app.flagged_count} {t("dash_need_attention")}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => navigate(getResumePath(app.status, app.id))}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded bg-white border border-navy-900 text-xs font-semibold text-navy-900 hover:bg-navy-900 hover:text-white transition-colors"
                    >
                      {t("dash_continue")}
                      <ArrowRight className="w-3.5 h-3.5" />
                    </button>
                    <button
                      onClick={() => handleDelete(app.id, app.title)}
                      aria-label={`Delete ${app.title}`}
                      className="p-2 rounded text-slate-500 hover:text-red-700 hover:bg-red-50"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="bg-white border border-slate-300 rounded p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-start gap-3">
          <UserCheck className="w-5 h-5 text-brand-600 shrink-0 mt-0.5" />
          <div>
            <h2 className="font-bold text-sm text-navy-900">
              {t("dash_saved_title")} ({data?.stats.saved_profile_items ?? 0} {t("dash_saved_items")})
            </h2>
            <p className="text-xs text-slate-600 mt-0.5">{t("dash_saved_sub")}</p>
          </div>
        </div>
        <Link
          to="/profile"
          className="px-4 py-2 rounded bg-white border border-slate-400 text-xs font-semibold text-navy-900 hover:bg-slate-100 shrink-0 text-center"
        >
          {t("dash_manage_profile")}
        </Link>
      </div>
    </div>
  );
}
