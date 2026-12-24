import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  FileCheck2,
  Save,
  UserCheck,
} from "lucide-react";
import { api } from "../api";
import { ReadAloudButton } from "../components/ReadAloudButton";
import { StatusBadge } from "../components/StatusBadge";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { useLanguage } from "../i18n";
import type { ApplicationDetail, SmartQuestion } from "../types";

export function SmartFormPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { t, tField } = useLanguage();

  const [app, setApp] = useState<ApplicationDetail | null>(null);
  const [draft, setDraft] = useState<Record<string, { value: string; confirmed: boolean }>>({});
  const [dirty, setDirty] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState("");
  const [error, setError] = useState("");
  const [onlyMissing, setOnlyMissing] = useState(false);
  const [revealedFields, setRevealedFields] = useState<Record<string, boolean>>({});
  const [finalConfirmed, setFinalConfirmed] = useState(false);
  const autoSaveTimer = useRef<number | null>(null);

  useEffect(() => {
    if (!id) return;
    setLoading(true);
    api
      .getApplication(id)
      .then((res) => {
        setApp(res);
        const init: Record<string, { value: string; confirmed: boolean }> = {};
        res.questions.forEach((q) => {
          init[q.field_id] = { value: q.current_value, confirmed: q.confirmed };
        });
        setDraft(init);
        setDirty(false);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load form."))
      .finally(() => setLoading(false));
  }, [id]);

  // Debounced auto-save so user answers are never lost
  useEffect(() => {
    if (!dirty || !id || loading) return;
    if (autoSaveTimer.current) window.clearTimeout(autoSaveTimer.current);
    autoSaveTimer.current = window.setTimeout(async () => {
      setSaving(true);
      try {
        await api.saveAnswers(id, draft);
        setDirty(false);
        setSavedMsg(t("common_saved_all"));
      } catch {
        // Explicit Save button still shows errors
      } finally {
        setSaving(false);
      }
    }, 1200);

    return () => {
      if (autoSaveTimer.current) window.clearTimeout(autoSaveTimer.current);
    };
  }, [draft, dirty, id, loading]);

  const updateAnswer = (fieldId: string, value: string, confirmed = true) => {
    setSavedMsg("");
    setDirty(true);
    setFinalConfirmed(false);
    setDraft((prev) => ({
      ...prev,
      [fieldId]: { value, confirmed },
    }));
  };

  const toggleConfirm = (fieldId: string, confirmed: boolean) => {
    setSavedMsg("");
    setDirty(true);
    setDraft((prev) => ({
      ...prev,
      [fieldId]: { value: prev[fieldId]?.value ?? "", confirmed },
    }));
  };

  const handleAutoFillAll = async () => {
    if (!id) return;
    setSaving(true);
    setError("");
    try {
      const updated = await api.autoFillAllMatched(id);
      setApp(updated);
      const nextDraft: Record<string, { value: string; confirmed: boolean }> = {};
      updated.questions.forEach((q) => {
        nextDraft[q.field_id] = { value: q.current_value, confirmed: q.confirmed };
      });
      setDraft(nextDraft);
      setDirty(false);
      setSavedMsg(`Auto-filled ${updated.auto_filled_count} matched field(s) from your documents and account.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not auto-fill fields.");
    } finally {
      setSaving(false);
    }
  };

  const handleSaveToAccount = async () => {
    if (!id) return;
    setSaving(true);
    setError("");
    try {
      await api.saveAnswers(id, draft);
      const res = await api.saveAnswersToAccount(id);
      setDirty(false);
      setSavedMsg(`Saved ${res.saved_count} reusable detail(s) to your account for future forms.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save details to account.");
    } finally {
      setSaving(false);
    }
  };

  const handleApplyMapping = async (fieldId: string) => {
    if (!id) return;
    setSaving(true);
    setError("");
    try {
      const updated = await api.applyMappedField(id, fieldId);
      setApp(updated);
      const q = updated.questions.find((item) => item.field_id === fieldId);
      if (q) {
        setDraft((prev) => ({
          ...prev,
          [fieldId]: { value: q.current_value, confirmed: true },
        }));
      }
      setDirty(false);
      setSavedMsg("Confirmed extracted document value.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not apply mapped value.");
    } finally {
      setSaving(false);
    }
  };

  const handleSave = async (andProceed = false) => {
    if (!id) return;
    if (andProceed && !finalConfirmed) {
      setError(t("common_confirm_err"));
      return;
    }
    if (autoSaveTimer.current) window.clearTimeout(autoSaveTimer.current);
    setSaving(true);
    setError("");
    try {
      const updated = await api.saveAnswers(id, draft);
      setApp(updated);
      setDirty(false);
      setSavedMsg("Progress saved.");
      if (andProceed) {
        navigate(`/applications/${id}/verify`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save progress.");
    } finally {
      setSaving(false);
    }
  };

  const { totalCount, answeredCount, progressPct, groupedByPage, autoFillableCount } = useMemo(() => {
    if (!app) {
      return {
        totalCount: 0,
        answeredCount: 0,
        progressPct: 0,
        groupedByPage: [] as [number, SmartQuestion[]][],
        autoFillableCount: 0,
      };
    }
    const total = app.questions.length;
    const answered = app.questions.filter((q) => (draft[q.field_id]?.value ?? "").trim() !== "").length;
    const pct = total ? Math.round((answered / total) * 100) : 0;
    const fillable = app.questions.filter((q) => {
      const val = (draft[q.field_id]?.value ?? "").trim();
      return !val && Boolean(q.mapped_suggestion || q.profile_suggestion);
    }).length;
    const visible = app.questions.filter((q) => {
      if (!onlyMissing) return true;
      const val = (draft[q.field_id]?.value ?? "").trim();
      const conf = draft[q.field_id]?.confirmed ?? false;
      return !val || !conf;
    });
    const map = new Map<number, SmartQuestion[]>();
    visible.forEach((q) => {
      const arr = map.get(q.page_number) || [];
      arr.push(q);
      map.set(q.page_number, arr);
    });
    return {
      totalCount: total,
      answeredCount: answered,
      progressPct: pct,
      groupedByPage: Array.from(map.entries()).sort((a, b) => a[0] - b[0]),
      autoFillableCount: fillable,
    };
  }, [app, draft, onlyMissing]);

  if (loading) {
    return <div className="max-w-5xl mx-auto px-4 py-12 text-sm text-slate-500">{t("form_loading")}</div>;
  }
  if (!app) {
    return <div className="max-w-5xl mx-auto px-4 py-12 text-sm text-red-700">{error || t("common_not_found")}</div>;
  }

  const renderInput = (q: SmartQuestion) => {
    const val = draft[q.field_id]?.value ?? "";
    const isMissingReq = q.required_status === "required" && !val.trim();

    if (q.field_type === "checkbox") {
      const checked = val.toLowerCase() === "checked" || val.toLowerCase() === "true";
      return (
        <label className="inline-flex items-center gap-2.5 cursor-pointer select-none py-2">
          <input
            type="checkbox"
            checked={checked}
            onChange={(e) => updateAnswer(q.field_id, e.target.checked ? "Checked" : "Unchecked", true)}
            className="w-4 h-4 rounded border-slate-300 text-brand-600"
          />
          <span className="text-sm font-medium text-navy-900">
            {checked ? t("common_checked_yes") : t("common_unchecked_no")}
          </span>
        </label>
      );
    }

    if (q.input_kind === "select" && q.options.length > 0) {
      const opts = q.options.includes(val) || !val ? q.options : [val, ...q.options];
      return (
        <select
          id={q.field_id}
          value={val}
          onChange={(e) => updateAnswer(q.field_id, e.target.value, true)}
          className={`w-full px-3.5 py-2.5 rounded-lg border text-sm bg-white ${
            isMissingReq ? "border-red-400 bg-red-50/30" : "border-slate-300"
          }`}
        >
          <option value="">{t("form_select_ph")}</option>
          {opts.map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
      );
    }

    if (q.field_type === "textarea") {
      return (
        <textarea
          id={q.field_id}
          rows={3}
          value={val}
          onChange={(e) => updateAnswer(q.field_id, e.target.value, true)}
          className={`w-full px-3.5 py-2 rounded-lg border text-sm ${
            isMissingReq ? "border-red-400 bg-red-50/30" : "border-slate-300"
          }`}
        />
      );
    }

    const htmlType =
      q.is_sensitive && !revealedFields[q.field_id]
        ? "password"
        : q.field_type === "date"
        ? "date"
        : q.field_type === "email"
        ? "email"
        : "text";

    return (
      <div className="relative">
        <input
          id={q.field_id}
          type={htmlType}
          inputMode={q.field_type === "number" ? "decimal" : undefined}
          value={val}
          onChange={(e) => updateAnswer(q.field_id, e.target.value, true)}
          placeholder={q.required_status === "required" ? t("form_req_ph") : t("form_opt_ph")}
          className={`w-full px-3.5 py-2.5 rounded-lg border text-sm ${
            q.is_sensitive ? "pr-10 font-mono" : ""
          } ${isMissingReq ? "border-red-400 bg-red-50/30" : "border-slate-300"}`}
        />
        {q.is_sensitive && (
          <button
            type="button"
            onClick={() => setRevealedFields((prev) => ({ ...prev, [q.field_id]: !prev[q.field_id] }))}
            aria-label={revealedFields[q.field_id] ? "Mask sensitive value" : "Reveal sensitive value"}
            className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-slate-400 hover:text-navy-900"
          >
            {revealedFields[q.field_id] ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
          </button>
        )}
      </div>
    );
  };

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      <WorkflowStepper appId={app.id} currentStep="fill" />

      {/* Complete Form Header & Progress */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 mb-5">
        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3 mb-3">
          <div>
            <h1 className="text-2xl font-bold text-navy-900">{t("form_title")}: {app.title}</h1>
            <p className="text-sm text-slate-600 mt-0.5">
              {t("form_sub")}
              {saving ? ` · ${t("analysis_saving")}` : savedMsg ? ` · ${savedMsg}` : ""}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <ReadAloudButton
              text={`Complete Form Review for ${app.title}. Review all ${totalCount} fields below, fill any red missing fields, confirm uncertain values, then check the confirmation box at the bottom.`}
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-slate-600 mb-1.5">
          <span>
            {answeredCount}/{totalCount} {t("form_fields_filled")} ({progressPct}%)
          </span>
          <label className="inline-flex items-center gap-2 font-medium text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={onlyMissing}
              onChange={(e) => setOnlyMissing(e.target.checked)}
              className="rounded border-slate-300"
            />
            {t("form_only_missing")}
          </label>
        </div>
        <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
          <div className="h-full bg-brand-600 transition-all duration-200" style={{ width: `${progressPct}%` }} />
        </div>

        {autoFillableCount > 0 && (
          <div className="mt-4 p-3.5 rounded-lg bg-brand-50 border border-brand-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <p className="text-sm text-navy-900">
              <strong className="text-brand-700">{autoFillableCount}</strong> {t("form_autofill_msg")}
            </p>
            <button
              type="button"
              disabled={saving}
              onClick={handleAutoFillAll}
              className="px-4 py-2 rounded-lg bg-brand-600 text-white text-xs font-semibold hover:bg-brand-700 shrink-0"
            >
              {t("form_autofill_btn")} ({autoFillableCount})
            </button>
          </div>
        )}
      </div>

      {/* Live Missing-Information Banner */}
      {app.checklist && app.checklist.missing_count > 0 && (
        <div className="mb-5 p-4 rounded bg-amber-50 border border-amber-300 text-amber-950 flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-amber-700 shrink-0 mt-0.5" />
          <div className="text-sm">
            <p className="font-semibold">
              {t("checklist_still_needs")}:{" "}
              {app.checklist.items
                .filter((i) => i.status === "missing")
                .map((i) => tField(i.label.replace("*", "").trim()))
                .join(", ")}
              . {t("checklist_provide_missing")}
            </p>
          </div>
        </div>
      )}

      {error && (
        <div className="mb-5 p-3.5 rounded-lg bg-red-50 border border-red-200 text-red-800 text-sm flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Complete Organized Form Sheet (Grouped by Page / Section in a Clean 2-Column Grid) */}
      {totalCount === 0 ? (
        <div className="bg-white border border-slate-300 rounded p-8 text-center">
          <p className="font-semibold text-navy-900">{t("common_no_fields")}</p>
          <Link
            to={`/applications/${app.id}/analysis`}
            className="mt-4 inline-flex items-center gap-2 px-4 py-2 rounded bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700"
          >
            {t("common_back_analysis")}
          </Link>
        </div>
      ) : (
        <div className="space-y-6">
          {groupedByPage.map(([pageNum, questions]) => (
            <section key={pageNum} className="bg-white border border-slate-300 rounded overflow-hidden">
              <div className="px-5 py-3 border-b border-slate-300 bg-navy-900 text-white flex items-center justify-between">
                <h2 className="font-semibold text-sm">
                  {t("form_section_page")} {pageNum}
                </h2>
                <span className="text-xs text-slate-300">{questions.length} {t("form_fields_count")}</span>
              </div>

              <div className="p-5 grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-5">
                {questions.map((q) => {
                  const entry = draft[q.field_id] || { value: "", confirmed: false };
                  const isMissingReq = q.required_status === "required" && !entry.value.trim();
                  const isUncertain = q.needs_ocr_confirmation && !entry.confirmed;
                  const fullWidth =
                    q.field_type === "address" || q.field_type === "textarea" || q.original_label.length > 48;
                  const suggestion = q.profile_suggestion;
                  const canApplyProfile = suggestion && suggestion.value !== entry.value;
                  const showOriginalOcr =
                    q.extracted_text && (isUncertain || q.confidence_score < 0.8 || entry.value !== q.extracted_text);

                  return (
                    <div
                      key={q.field_id}
                      className={`${fullWidth ? "md:col-span-2" : ""} ${
                        isUncertain ? "p-3 rounded-lg bg-amber-50/50 border border-amber-200" : ""
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 mb-1.5">
                        <label htmlFor={q.field_id} className="font-semibold text-sm text-navy-900">
                          {tField(q.original_label)}
                        </label>
                        <StatusBadge status={isMissingReq ? "flagged_missing" : q.required_status} />
                      </div>

                      {renderInput(q)}

                      {showOriginalOcr && (
                        <p className="mt-1.5 text-xs text-slate-600 font-mono">
                          {t("form_orig_ocr")} ({Math.round(q.confidence_score * 100)}%):{" "}
                          <strong className="text-navy-900">{q.extracted_text}</strong>
                        </p>
                      )}

                      {q.mapped_suggestion && q.mapped_suggestion.value !== entry.value && (
                        <div className="mt-2 p-2.5 rounded bg-brand-50 border border-brand-100 flex items-center justify-between gap-2">
                          <span className="text-xs text-navy-900 inline-flex items-center gap-1.5 min-w-0">
                            <FileCheck2 className="w-3.5 h-3.5 text-brand-600 shrink-0" />
                            <span className="truncate">
                              {t("form_from_doc")} <strong>{q.mapped_suggestion.source_doc_name}</strong>:{" "}
                              <span className="font-mono">{q.mapped_suggestion.masked_value}</span>
                            </span>
                          </span>
                          <button
                            type="button"
                            disabled={saving}
                            onClick={() => handleApplyMapping(q.field_id)}
                            className="px-2.5 py-1 rounded bg-brand-600 text-white text-xs font-semibold hover:bg-brand-700 shrink-0"
                          >
                            {t("form_confirm_use")}
                          </button>
                        </div>
                      )}

                      {canApplyProfile && !q.mapped_suggestion && (
                        <div className="mt-2 p-2 rounded bg-slate-50 border border-slate-200 flex items-center justify-between gap-2">
                          <span className="text-xs text-slate-700 truncate">
                            {t("form_saved_prof")}: <strong>{suggestion.value}</strong>
                          </span>
                          <button
                            type="button"
                            onClick={() => updateAnswer(q.field_id, suggestion.value, true)}
                            className="px-2.5 py-1 rounded bg-white border border-slate-300 text-xs font-semibold text-brand-700 hover:bg-brand-50 shrink-0"
                          >
                            {t("form_use_saved")}
                          </button>
                        </div>
                      )}

                      {isUncertain && (
                        <div className="mt-2 flex items-center justify-between gap-2">
                          <span className="text-xs text-amber-900">{t("form_confirm_prompt")}</span>
                          <button
                            type="button"
                            onClick={() => toggleConfirm(q.field_id, true)}
                            className="px-2.5 py-1 rounded bg-white border border-amber-300 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                          >
                            {t("analysis_confirm")}
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>
          ))}
        </div>
      )}

      {/* Explicit Final User Confirmation Before Generating Final Application */}
      <div className="mt-6 bg-white border border-slate-200 rounded-xl p-5">
        <label className="flex items-start gap-3 cursor-pointer">
          <input
            type="checkbox"
            checked={finalConfirmed}
            onChange={(e) => {
              setFinalConfirmed(e.target.checked);
              if (e.target.checked) setError("");
            }}
            className="mt-1 w-4 h-4 rounded border-slate-300 text-brand-600"
          />
          <span className="text-sm text-navy-900 leading-relaxed">
            <strong>{t("form_final_confirm_bold")}</strong> {t("form_final_confirm_rest")}
          </span>
        </label>

        <div className="mt-5 pt-4 border-t border-slate-200 flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={saving}
              onClick={() => handleSave(false)}
              className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-white border border-slate-300 text-sm font-semibold text-navy-800 hover:bg-slate-50"
            >
              <Save className="w-4 h-4" />
              {saving ? t("analysis_saving") : t("form_save_progress")}
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={handleSaveToAccount}
              className="inline-flex items-center justify-center gap-2 px-3.5 py-2.5 rounded-lg bg-white border border-slate-300 text-sm font-medium text-brand-700 hover:bg-brand-50"
            >
              <UserCheck className="w-4 h-4" />
              {t("form_save_account")}
            </button>
          </div>

          <button
            type="button"
            disabled={saving || !finalConfirmed}
            onClick={() => handleSave(true)}
            className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700 disabled:opacity-40"
          >
            <CheckCircle2 className="w-4 h-4" />
            {t("form_verify_generate")}
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
