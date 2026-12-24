import React, { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  Check,
  ChevronDown,
  ChevronUp,
  Edit3,
  FileText,
  Plus,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { api } from "../api";
import { ReadAloudButton } from "../components/ReadAloudButton";
import { StatusBadge } from "../components/StatusBadge";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { useLanguage } from "../i18n";
import type { ApplicationDetail, ExtractedField } from "../types";

const FIELD_TYPES = [
  "text",
  "date",
  "email",
  "phone",
  "number",
  "checkbox",
  "signature",
  "address",
  "id_number",
  "select",
  "textarea",
  "unknown",
];

function cleanDisplayLabel(raw: string): string {
  return raw
    .replace(/^\s*(?:\d{1,2}\s*[\.\)]|[a-g]\s*\))\s*/i, "")
    .replace(/\*/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function AnalysisPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { t, tField, tDoc } = useLanguage();

  const [app, setApp] = useState<ApplicationDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [showAdvanced, setShowAdvanced] = useState(false);

  const [pageNum, setPageNum] = useState(1);
  const [zoomed, setZoomed] = useState(false);
  const [filter, setFilter] = useState<"all" | "attention" | "required">("all");

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");
  const [editType, setEditType] = useState("text");
  const [editReq, setEditReq] = useState("uncertain");
  const [saving, setSaving] = useState(false);

  const [showAdd, setShowAdd] = useState(false);
  const [newLabel, setNewLabel] = useState("");
  const [newType, setNewType] = useState("text");
  const [newReq, setNewReq] = useState("required");
  const [newVal, setNewVal] = useState("");

  useEffect(() => {
    if (!id) return;
    setLoading(true);
    api
      .getApplication(id)
      .then((res) => setApp(res))
      .catch((err) => setError(err instanceof Error ? err.message : "We could not load this form."))
      .finally(() => setLoading(false));
  }, [id]);

  const startEdit = (f: ExtractedField) => {
    setEditingId(f.field_id);
    setEditText(f.extracted_text);
    setEditType(f.field_type);
    setEditReq(f.required_status);
  };

  const handleSaveEdit = async (e: React.FormEvent, fieldId: string) => {
    e.preventDefault();
    if (!id) return;
    setSaving(true);
    setError("");
    try {
      const updated = await api.correctField(id, fieldId, {
        extracted_text: editText,
        field_type: editType,
        required_status: editReq,
        review_status: "manually_corrected",
        note: "Edited during review",
      });
      setApp(updated);
      setEditingId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save correction.");
    } finally {
      setSaving(false);
    }
  };

  const handleConfirm = async (fieldId: string) => {
    if (!id) return;
    setSaving(true);
    setError("");
    try {
      const updated = await api.correctField(id, fieldId, {
        review_status: "verified",
        note: "Confirmed during review",
      });
      setApp(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not confirm field.");
    } finally {
      setSaving(false);
    }
  };

  const handleAddField = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!id || !newLabel.trim()) return;
    setSaving(true);
    try {
      const updated = await api.addManualField(id, {
        original_label: newLabel.trim(),
        field_type: newType,
        required_status: newReq,
        extracted_text: newVal,
        page_number: pageNum,
        note: "Added manually",
      });
      setApp(updated);
      setShowAdd(false);
      setNewLabel("");
      setNewVal("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add field.");
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return <div className="max-w-4xl mx-auto px-4 py-12 text-base text-slate-500">{t("analysis_loading")}</div>;
  }
  if (!app) {
    return <div className="max-w-4xl mx-auto px-4 py-12 text-base text-red-700">{error || t("common_not_found")}</div>;
  }

  const doc = app.document;
  const currentPage = doc.pages.find((p) => p.page_number === pageNum) || doc.pages[0];
  const requestedDocs = app.requirements?.requested_documents || [];
  const filledQuestions = app.questions.filter((q) => q.current_value.trim() !== "");
  const missingQuestions = app.questions.filter((q) => q.current_value.trim() === "");
  const attentionCount = doc.summary.flagged_count + doc.summary.needs_review_count;

  const visibleFields = doc.fields.filter((f) => {
    if (filter === "attention") {
      return f.review_status !== "verified" && f.review_status !== "manually_corrected";
    }
    if (filter === "required") return f.required_status === "required";
    return true;
  });

  const nextRoute = requestedDocs.length > 0 ? `/applications/${app.id}/documents` : `/applications/${app.id}/fill`;
  const nextLabel = requestedDocs.length > 0 ? t("analysis_next_docs") : t("analysis_next_form");

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      <WorkflowStepper appId={app.id} currentStep="analysis" />

      {/* Clean Editorial Header — No Colored Boxes */}
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4 mb-6">
        <div>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-navy-900">
            {t("understand_title")}
          </h1>
          <p className="text-sm sm:text-base text-slate-600 mt-1">{t("understand_sub")}</p>
        </div>
        <ReadAloudButton
          text={`${t("understand_title")}. ${t("understand_sub")} ${filledQuestions.length} ${t("understand_filled_title")}. ${
            requestedDocs.length > 0 ? `${requestedDocs.length} ${t("understand_docs_title")}.` : ""
          }`}
        />
      </div>

      {error && (
        <div className="mb-5 p-3.5 rounded-lg bg-red-50 border border-red-200 text-red-800 text-sm flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Single Clean Official Summary Sheet */}
      <div className="bg-white border border-slate-300 rounded divide-y divide-slate-200 mb-6 overflow-hidden">
        {/* Compact Official Navy Header Row */}
        <div className="px-6 py-3.5 flex flex-wrap items-center justify-between gap-4 bg-navy-900 text-white">
          <div className="flex items-center gap-2.5 text-sm font-semibold">
            <FileText className="w-4 h-4 text-slate-300" />
            <span>{app.title}</span>
            <span className="text-slate-400">·</span>
            <span className="text-slate-300 font-normal">
              {doc.summary.total_pages} {t("analysis_page")}
            </span>
          </div>
          <div className="flex items-center gap-5 text-sm">
            <span className="text-emerald-300 font-semibold">
              {filledQuestions.length} {t("st_verified")}
            </span>
            <span className="text-amber-300 font-semibold">
              {missingQuestions.length} {t("st_flagged_missing")}
            </span>
          </div>
        </div>

        {/* Section 1: Documents Needed (Clean Table-Style Rows, No Nested Cards) */}
        {requestedDocs.length > 0 && (
          <div className="p-6">
            <h2 className="text-base font-semibold text-navy-900">{t("understand_docs_title")}</h2>
            <p className="text-sm text-slate-500 mt-0.5 mb-4">{t("understand_docs_sub")}</p>

            <ul className="divide-y divide-slate-200 border-t border-b border-slate-200">
              {requestedDocs.map((rd) => {
                const docText = tDoc(rd.doc_type, rd);
                return (
                  <li key={rd.doc_type} className="py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div>
                      <p className="text-sm font-semibold text-navy-900">{docText.title}</p>
                      <p className="text-xs text-slate-600 mt-0.5">{docText.description}</p>
                    </div>
                    <span className="text-xs font-medium text-slate-500 shrink-0">
                      {rd.required ? t("st_required") : t("st_optional")}
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {/* Section 2: Clean 2-Column Field Overview (Plain Readable Lists, Zero Pill Clouds) */}
        <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-200">
          <div className="p-6">
            <h3 className="text-sm font-semibold text-navy-900 mb-3">
              {t("understand_filled_title")} ({filledQuestions.length})
            </h3>
            {filledQuestions.length === 0 ? (
              <p className="text-sm text-slate-500">—</p>
            ) : (
              <ul className="space-y-2 text-sm text-slate-700">
                {filledQuestions.slice(0, 6).map((q) => (
                  <li key={q.field_id} className="flex items-start gap-2">
                    <Check className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                    <span className="truncate">{tField(cleanDisplayLabel(q.original_label))}</span>
                  </li>
                ))}
                {filledQuestions.length > 6 && (
                  <li className="text-xs text-slate-500 pt-1">
                    +{filledQuestions.length - 6} {t("common_more")}
                  </li>
                )}
              </ul>
            )}
          </div>

          <div className="p-6">
            <h3 className="text-sm font-semibold text-navy-900 mb-3">
              {t("understand_missing_title")} ({missingQuestions.length})
            </h3>
            {missingQuestions.length === 0 ? (
              <p className="text-sm text-emerald-700">{t("ver_pass_title")}</p>
            ) : (
              <ul className="space-y-2 text-sm text-slate-700">
                {missingQuestions.slice(0, 6).map((q) => (
                  <li key={q.field_id} className="flex items-start gap-2">
                    <span className="w-1.5 h-1.5 rounded-full bg-slate-400 shrink-0 mt-2" />
                    <span className="truncate">{tField(cleanDisplayLabel(q.original_label))}</span>
                  </li>
                ))}
                {missingQuestions.length > 6 && (
                  <li className="text-xs text-slate-500 pt-1">
                    +{missingQuestions.length - 6} {t("common_more")}
                  </li>
                )}
              </ul>
            )}
          </div>
        </div>

        {/* Clean Action Footer */}
        <div className="px-6 py-4 bg-slate-50/70 rounded-b-xl flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            className="inline-flex items-center justify-center gap-1.5 text-sm font-medium text-slate-600 hover:text-navy-900"
          >
            {showAdvanced ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
            {showAdvanced ? t("understand_advanced_hide") : t("understand_advanced_show")}
          </button>

          <button
            type="button"
            onClick={() => navigate(nextRoute)}
            className="inline-flex items-center justify-center gap-2 px-6 py-3 rounded-lg bg-brand-600 text-white text-sm sm:text-base font-semibold hover:bg-brand-700"
          >
            {nextLabel}
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Collapsible Original Document Preview & OCR Inspector */}
      {showAdvanced && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          <div className="lg:col-span-5 bg-white border border-slate-200 rounded-xl overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-200 bg-slate-50 flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 flex-wrap">
                {doc.pages.map((p) => (
                  <button
                    key={p.page_number}
                    type="button"
                    onClick={() => setPageNum(p.page_number)}
                    className={`px-2.5 py-1 rounded-md text-xs font-semibold ${
                      p.page_number === pageNum
                        ? "bg-brand-600 text-white"
                        : "bg-white border border-slate-200 text-slate-600 hover:bg-slate-100"
                    }`}
                  >
                    {t("analysis_page")} {p.page_number}
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={() => setZoomed((z) => !z)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium text-slate-600 hover:bg-slate-200"
              >
                {zoomed ? <ZoomOut className="w-3.5 h-3.5" /> : <ZoomIn className="w-3.5 h-3.5" />}
                {zoomed ? t("analysis_fit") : t("analysis_zoom")}
              </button>
            </div>

            {currentPage && (
              <>
                <div className="bg-slate-100 p-4 max-h-[55vh] overflow-auto text-center">
                  {currentPage.preview_url ? (
                    <img
                      src={currentPage.preview_url}
                      alt={`Page ${currentPage.page_number}`}
                      className={`mx-auto rounded border border-slate-200 bg-white shadow-sm ${
                        zoomed ? "w-[150%] max-w-none" : "max-w-full"
                      }`}
                    />
                  ) : (
                    <p className="text-xs text-slate-500 py-12">{t("common_preview_unavail")}</p>
                  )}
                </div>

                <details className="border-t border-slate-200 px-4 py-3 text-xs">
                  <summary className="cursor-pointer font-semibold text-slate-700">
                    {t("analysis_raw_text")} ({currentPage.char_count} {t("common_chars")})
                  </summary>
                  <pre className="mt-2 p-3 rounded-lg bg-slate-50 border border-slate-200 font-mono text-[11px] max-h-48 overflow-auto whitespace-pre-wrap">
                    {currentPage.raw_text || "(No text extracted)"}
                  </pre>
                </details>
              </>
            )}
          </div>

          <div className="lg:col-span-7 space-y-3">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-1.5">
                {(
                  [
                    ["all", `${t("analysis_all_fields")} (${doc.fields.length})`],
                    ["attention", `${t("analysis_needs_review")} (${attentionCount})`],
                    ["required", `${t("analysis_required")} (${doc.summary.required_fields})`],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setFilter(key)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium border ${
                      filter === key
                        ? "bg-navy-900 text-white border-navy-900"
                        : "bg-white text-slate-600 border-slate-200 hover:bg-slate-100"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={() => setShowAdd(true)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white border border-slate-300 text-xs font-medium text-navy-800 hover:bg-slate-50"
              >
                <Plus className="w-3.5 h-3.5" />
                {t("analysis_add_btn")}
              </button>
            </div>

            <div className="bg-white border border-slate-200 rounded-xl divide-y divide-slate-200">
              {visibleFields.map((f) => {
                const isEditing = editingId === f.field_id;
                const needsConfirm =
                  f.review_status !== "verified" && f.review_status !== "manually_corrected";

                return (
                  <div key={f.field_id} className="p-4">
                    <div className="flex items-start justify-between gap-3 mb-1.5">
                      <div>
                        <p className="font-semibold text-sm text-navy-900">{tField(f.original_label)}</p>
                        <p className="text-xs text-slate-500">
                          {t("analysis_page")} {f.page_number} · {f.field_type}
                        </p>
                      </div>
                      <StatusBadge status={f.review_status} />
                    </div>

                    <div className="flex items-center justify-between gap-2 text-sm">
                      {f.extracted_text ? (
                        <span className="text-navy-900 break-words">{f.extracted_text}</span>
                      ) : (
                        <span className="text-slate-400 italic text-xs">{t("analysis_blank")}</span>
                      )}
                      <div className="flex items-center gap-1.5 shrink-0">
                        {needsConfirm && (
                          <button
                            type="button"
                            disabled={saving}
                            onClick={() => handleConfirm(f.field_id)}
                            className="px-2.5 py-1 rounded border border-slate-300 text-xs font-medium text-navy-800 hover:bg-slate-50"
                          >
                            {t("analysis_confirm")}
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => (isEditing ? setEditingId(null) : startEdit(f))}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-300 text-xs font-medium text-navy-800 hover:bg-slate-50"
                        >
                          <Edit3 className="w-3 h-3" />
                          {isEditing ? t("analysis_close") : t("analysis_edit")}
                        </button>
                      </div>
                    </div>

                    {isEditing && (
                      <form
                        onSubmit={(e) => handleSaveEdit(e, f.field_id)}
                        className="mt-3 pt-3 border-t border-slate-200 space-y-2.5"
                      >
                        <input
                          type="text"
                          value={editText}
                          onChange={(e) => setEditText(e.target.value)}
                          className="w-full px-3 py-1.5 rounded-lg border border-slate-300 text-sm"
                        />
                        <div className="grid grid-cols-2 gap-2.5">
                          <select
                            value={editType}
                            onChange={(e) => setEditType(e.target.value)}
                            className="w-full px-3 py-1.5 rounded-lg border border-slate-300 text-sm bg-white"
                          >
                            {FIELD_TYPES.map((ft) => (
                              <option key={ft} value={ft}>
                                {ft}
                              </option>
                            ))}
                          </select>
                          <select
                            value={editReq}
                            onChange={(e) => setEditReq(e.target.value)}
                            className="w-full px-3 py-1.5 rounded-lg border border-slate-300 text-sm bg-white"
                          >
                            <option value="required">{t("st_required")}</option>
                            <option value="optional">{t("st_optional")}</option>
                            <option value="uncertain">{t("st_uncertain")}</option>
                          </select>
                        </div>
                        <div className="flex justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-medium"
                          >
                            {t("analysis_cancel")}
                          </button>
                          <button
                            type="submit"
                            disabled={saving}
                            className="px-3.5 py-1.5 rounded-lg bg-brand-600 text-white text-xs font-semibold"
                          >
                            {saving ? t("analysis_saving") : t("analysis_save_corr")}
                          </button>
                        </div>
                      </form>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {showAdd && (
        <div className="fixed inset-0 z-50 bg-navy-900/40 flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-xl max-w-md w-full p-6 shadow-xl">
            <h2 className="text-lg font-bold text-navy-900 mb-4">{t("analysis_add_modal_title")}</h2>
            <form onSubmit={handleAddField} className="space-y-3.5">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">{t("analysis_field_label")}</label>
                <input
                  type="text"
                  required
                  value={newLabel}
                  onChange={(e) => setNewLabel(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">{t("analysis_field_type")}</label>
                  <select
                    value={newType}
                    onChange={(e) => setNewType(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
                  >
                    {FIELD_TYPES.map((ft) => (
                      <option key={ft} value={ft}>
                        {ft}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">{t("analysis_requirement")}</label>
                  <select
                    value={newReq}
                    onChange={(e) => setNewReq(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
                  >
                    <option value="required">{t("st_required")}</option>
                    <option value="optional">{t("st_optional")}</option>
                    <option value="uncertain">{t("st_uncertain")}</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">{t("analysis_extracted_val")}</label>
                <input
                  type="text"
                  value={newVal}
                  onChange={(e) => setNewVal(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowAdd(false)}
                  className="px-3.5 py-2 rounded-lg border border-slate-300 text-sm font-medium"
                >
                  {t("analysis_cancel")}
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="px-4 py-2 rounded-lg bg-brand-600 text-white text-sm font-semibold"
                >
                  {t("analysis_add_submit")}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
