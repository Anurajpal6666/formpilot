import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Download, Edit3, Eye, EyeOff, FileJson, FileText, Info } from "lucide-react";
import { api } from "../api";
import { StatusBadge } from "../components/StatusBadge";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { useLanguage } from "../i18n";
import type { ApplicationDetail } from "../types";

interface FillReport {
  original_preserved: boolean;
  source_file: string;
  original_page_count: number;
  output_page_count: number;
  page_dimensions_preserved: boolean;
  placed_count: number;
  widget_count: number;
  unchanged_count: number;
  unplaced_fields: { field_id: string; label: string; page_number: number; reason: string }[];
  overflow_warnings: { field_id: string; label: string; page_number: number; reason: string }[];
  limitation_message: string | null;
}

export function PreviewPage() {
  const { id } = useParams<{ id: string }>();
  const { t, tField } = useLanguage();
  const [app, setApp] = useState<ApplicationDetail | null>(null);
  const [fillReport, setFillReport] = useState<FillReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [showSensitive, setShowSensitive] = useState(false);

  useEffect(() => {
    if (!id) return;
    Promise.all([api.getApplication(id), api.getFillReport(id).catch(() => null)])
      .then(([appRes, repRes]) => {
        setApp(appRes);
        setFillReport(repRes);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load application preview."))
      .finally(() => setLoading(false));
  }, [id]);

  if (loading) {
    return <div className="max-w-4xl mx-auto px-4 py-12 text-sm text-slate-500">{t("prev_loading")}</div>;
  }
  if (!app) {
    return <div className="max-w-4xl mx-auto px-4 py-12 text-sm text-red-700">{error || t("common_not_found")}</div>;
  }

  const hasBlockingIssues = !app.verification || !app.verification.ready_for_preview;

  // Group answers by page number
  const byPage = new Map<number, typeof app.questions>();
  app.questions.forEach((q) => {
    const arr = byPage.get(q.page_number) || [];
    arr.push(q);
    byPage.set(q.page_number, arr);
  });

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      <WorkflowStepper appId={app.id} currentStep="preview" />

      {hasBlockingIssues && (
        <div className="mb-5 p-4 rounded-xl bg-amber-50 border border-amber-200 flex items-start justify-between gap-3">
          <div className="flex items-start gap-2.5 text-sm text-amber-900">
            <AlertTriangle className="w-5 h-5 text-amber-700 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold">{t("prev_not_verified_title")}</p>
              <p className="text-xs text-amber-800 mt-0.5">{t("prev_not_verified_sub")}</p>
            </div>
          </div>
          <Link
            to={`/applications/${app.id}/verify`}
            className="px-3 py-1.5 rounded-lg bg-white border border-amber-300 text-xs font-semibold text-amber-900 hover:bg-amber-100 shrink-0"
          >
            {t("prev_go_verify")}
          </Link>
        </div>
      )}

      {/* Original Form Preservation Audit Banner */}
      {fillReport && (
        fillReport.original_preserved ? (
          <div className="mb-5 p-4 rounded bg-emerald-50 border border-emerald-300 text-emerald-950 text-xs space-y-1.5">
            <div className="flex items-center gap-2 font-semibold text-sm text-emerald-900">
              <CheckCircle2 className="w-4 h-4 text-emerald-700 shrink-0" />
              <span>
                Original Form Layout Preserved ({fillReport.output_page_count} {t("analysis_page")} · {fillReport.placed_count + fillReport.unchanged_count} {t("form_fields_count")} filled in place)
              </span>
            </div>
            {(fillReport.unplaced_fields.length > 0 || fillReport.overflow_warnings.length > 0) && (
              <p className="text-amber-900 bg-amber-50 border border-amber-200 rounded px-2.5 py-1.5">
                {fillReport.unplaced_fields.length > 0 && (
                  <span>
                    {fillReport.unplaced_fields.length} field(s) had no detected box on the original page ({fillReport.unplaced_fields.map((u) => tField(u.label)).join(", ")}).{" "}
                  </span>
                )}
                {fillReport.overflow_warnings.length > 0 && (
                  <span>
                    {fillReport.overflow_warnings.length} long answer(s) were scaled to fit ({fillReport.overflow_warnings.map((o) => tField(o.label)).join(", ")}).
                  </span>
                )}
              </p>
            )}
          </div>
        ) : (
          <div className="mb-5 p-4 rounded bg-amber-50 border border-amber-300 text-amber-950 text-xs flex items-start gap-2.5">
            <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
            <span>{fillReport.limitation_message}</span>
          </div>
        )
      )}

      {/* Official Portal Submission Notice */}
      <div className="mb-6 p-4 rounded-xl bg-brand-50 border border-brand-100 flex items-start gap-3">
        <Info className="w-5 h-5 text-brand-700 shrink-0 mt-0.5" />
        <div className="text-sm text-navy-900">
          <p className="font-semibold text-brand-700">{t("prev_portal_title")}</p>
          <p className="text-xs text-slate-700 mt-1 leading-relaxed">{t("prev_portal_sub")}</p>
        </div>
      </div>

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6">
        <div>
          <h1 className="text-2xl font-bold text-navy-900">{app.title}</h1>
          <p className="text-xs text-slate-500 mt-1 font-mono">
            {t("analysis_source")}: {app.filename} · {app.progress.answered_fields}/{app.progress.total_fields} {t("prev_completed")}
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap shrink-0">
          <button
            type="button"
            onClick={() => setShowSensitive((v) => !v)}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white border border-slate-300 text-xs sm:text-sm font-medium text-navy-800 hover:bg-slate-50 whitespace-nowrap"
          >
            {showSensitive ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
            {showSensitive ? t("prev_mask_ids") : t("prev_show_ids")}
          </button>
          <Link
            to={`/applications/${app.id}/fill`}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white border border-slate-300 text-xs sm:text-sm font-medium text-navy-800 hover:bg-slate-50 whitespace-nowrap"
          >
            <Edit3 className="w-4 h-4" />
            {t("prev_edit")}
          </Link>
          <a
            href={`/api/applications/${encodeURIComponent(app.id)}/download/json`}
            download
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded bg-white border border-slate-300 text-xs sm:text-sm font-medium text-navy-800 hover:bg-slate-50 whitespace-nowrap"
          >
            <FileJson className="w-4 h-4" />
            JSON
          </a>
          <a
            href={`/api/applications/${encodeURIComponent(app.id)}/download/summary`}
            download
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded bg-white border border-slate-300 text-xs sm:text-sm font-medium text-navy-800 hover:bg-slate-50 whitespace-nowrap"
          >
            <FileText className="w-4 h-4" />
            Summary PDF
          </a>
          {(!fillReport || fillReport.original_preserved) && (
            <a
              href={`/api/applications/${encodeURIComponent(app.id)}/download/pdf`}
              download
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded bg-brand-600 text-white text-xs sm:text-sm font-semibold hover:bg-brand-700 whitespace-nowrap"
            >
              <Download className="w-4 h-4" />
              {t("prev_download_pdf")}
            </a>
          )}
        </div>
      </div>

      {/* Formatted Completed Answers */}
      <div className="space-y-5">
        {Array.from(byPage.entries())
          .sort((a, b) => a[0] - b[0])
          .map(([pageNum, questions]) => (
            <section key={pageNum} className="bg-white border border-slate-300 rounded overflow-hidden">
              <div className="px-5 py-3 border-b border-slate-300 bg-navy-900 text-white flex items-center justify-between">
                <h2 className="font-semibold text-sm">{t("analysis_page")} {pageNum}</h2>
                <span className="text-xs text-slate-300">{questions.length} {t("form_fields_count")}</span>
              </div>
              <dl className="divide-y divide-slate-200">
                {questions.map((q) => (
                  <div
                    key={q.field_id}
                    className="px-5 py-3.5 grid grid-cols-1 sm:grid-cols-3 gap-2 items-start"
                  >
                    <dt className="text-xs font-medium text-slate-600 flex items-center gap-2 flex-wrap">
                      <span>{tField(q.original_label)}</span>
                      <StatusBadge status={q.required_status} />
                    </dt>
                    <dd className="sm:col-span-2 text-sm text-navy-900 font-medium break-words">
                      {q.current_value ? (
                        q.is_sensitive && !showSensitive ? (
                          <span className="font-mono">{q.masked_value}</span>
                        ) : (
                          q.current_value
                        )
                      ) : (
                        <span className="text-slate-400 italic font-normal">{t("prev_left_blank")}</span>
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
      </div>
    </div>
  );
}
