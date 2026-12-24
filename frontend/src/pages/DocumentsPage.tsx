import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileUp,
  Loader2,
  Lock,
  Play,
  Trash2,
} from "lucide-react";
import { api } from "../api";
import { ReadAloudButton } from "../components/ReadAloudButton";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { useLanguage } from "../i18n";
import type { ApplicationDetail, SupportingSample } from "../types";

export function DocumentsPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { t, tField, tDoc } = useLanguage();

  const [app, setApp] = useState<ApplicationDetail | null>(null);
  const [samples, setSamples] = useState<SupportingSample[]>([]);
  const [consents, setConsents] = useState<Record<string, boolean>>({});
  const [uploadingType, setUploadingType] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!id) return;
    setLoading(true);
    Promise.all([api.getApplication(id), api.getSupportingSamples().catch(() => [])])
      .then(([appRes, sampleRes]) => {
        setApp(appRes);
        setSamples(sampleRes);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load document requirements."))
      .finally(() => setLoading(false));
  }, [id]);

  const handleFileUpload = async (docType: string, file: File | null) => {
    if (!id || !file) return;
    if (!consents[docType]) {
      setError(t("common_consent_err"));
      return;
    }
    setError("");
    setUploadingType(docType);
    try {
      const updated = await api.uploadSupportingDocument(id, docType, file, true);
      setApp(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to process supporting document.");
    } finally {
      setUploadingType(null);
    }
  };

  const handleSampleUpload = async (docType: string, sampleName: string) => {
    if (!id) return;
    if (!consents[docType]) {
      setError(t("common_consent_err"));
      return;
    }
    setError("");
    setUploadingType(docType);
    try {
      const updated = await api.uploadSupportingSample(id, sampleName, docType, true);
      setApp(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to process sample document.");
    } finally {
      setUploadingType(null);
    }
  };

  const handleDeleteDoc = async (supId: string) => {
    if (!id) return;
    setError("");
    try {
      const updated = await api.deleteSupportingDocument(id, supId);
      setApp(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete document.");
    }
  };

  if (loading) {
    return <div className="max-w-4xl mx-auto px-4 py-12 text-sm text-slate-500">{t("docs_loading")}</div>;
  }
  if (!app) {
    return <div className="max-w-4xl mx-auto px-4 py-12 text-sm text-red-700">{error || t("common_not_found")}</div>;
  }

  const requested = app.requirements?.requested_documents || [];
  const alreadyInProfile = app.requirements?.already_in_profile || [];
  const uploaded = app.supporting_documents || [];

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      <WorkflowStepper appId={app.id} currentStep="documents" />

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-5">
        <div>
          <h1 className="text-2xl font-bold text-navy-900">{t("docs_title")}</h1>
          <p className="text-sm text-slate-600 mt-1">{t("docs_sub")}</p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <ReadAloudButton text={`${t("docs_title")}. ${t("docs_sub")}`} />
          <button
            type="button"
            onClick={() => navigate(`/applications/${app.id}/fill`)}
            className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700"
          >
            {t("docs_continue")}
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </div>

      {alreadyInProfile.length > 0 && (
        <div className="mb-5 p-4 rounded bg-emerald-50 border border-emerald-200">
          <p className="text-xs font-semibold text-emerald-900 mb-2">
            {t("docs_already_title")} ({alreadyInProfile.length} {t("docs_fields_unit")} — {t("docs_already_note")}):
          </p>
          <div className="flex flex-wrap gap-1.5">
            {alreadyInProfile.map((item) => (
              <span
                key={item.field_id}
                className="px-2.5 py-0.5 rounded bg-white border border-emerald-200 text-xs font-medium text-emerald-800"
              >
                {tField(item.label.replace("*", "").trim())}
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="mb-6 p-4 rounded-xl bg-slate-100 border border-slate-200 flex items-start gap-3">
        <Lock className="w-5 h-5 text-brand-600 shrink-0 mt-0.5" />
        <p className="text-xs text-slate-700 leading-relaxed">
          <strong className="text-navy-900">{t("docs_privacy_bold")}</strong> {t("docs_privacy_text")}
        </p>
      </div>

      {error && (
        <div className="mb-5 p-3.5 rounded-lg bg-red-50 border border-red-200 text-red-800 text-sm flex items-start gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {requested.length === 0 ? (
        <div className="bg-white border border-slate-200 rounded-xl p-8 text-center">
          <CheckCircle2 className="w-8 h-8 text-emerald-600 mx-auto mb-3" />
          <h2 className="font-semibold text-navy-900">{t("docs_none_title")}</h2>
          <p className="text-sm text-slate-600 mt-1 mb-5">{t("docs_none_sub")}</p>
          <button
            type="button"
            onClick={() => navigate(`/applications/${app.id}/fill`)}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700"
          >
            {t("docs_continue")}
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      ) : (
        <div className="space-y-5">
          {requested.map((reqDoc) => {
            const existing = uploaded.filter((u) => u.requested_doc_type === reqDoc.doc_type);
            const matchingSample = samples.find((s) => s.doc_type === reqDoc.doc_type);
            const consented = !!consents[reqDoc.doc_type];
            const isBusy = uploadingType === reqDoc.doc_type;
            const docText = tDoc(reqDoc.doc_type, reqDoc);

            return (
              <section key={reqDoc.doc_type} className="bg-white border border-slate-300 rounded p-5">
                <div className="flex items-start justify-between gap-3 mb-2">
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <h2 className="font-bold text-base text-navy-900">{docText.title}</h2>
                      <span
                        className={`px-2 py-0.5 rounded text-xs font-semibold border ${
                          reqDoc.required
                            ? "bg-brand-50 text-brand-700 border-brand-100"
                            : "bg-slate-100 text-slate-600 border-slate-200"
                        }`}
                      >
                        {reqDoc.required ? t("docs_recommended") : t("st_optional")}
                      </span>
                    </div>
                    <p className="text-xs text-slate-700 mt-1">{docText.why_required || docText.description}</p>
                    {reqDoc.helps_fill_fields.length > 0 && (
                      <p className="text-xs text-slate-700 mt-1">
                        {t("docs_helps_fill")}:{" "}
                        <strong className="text-navy-900">
                          {reqDoc.helps_fill_fields.map((fl) => tField(fl)).join(", ")}
                        </strong>
                      </p>
                    )}
                    {docText.what_to_upload && (
                      <p className="text-xs text-slate-500 mt-1">{docText.what_to_upload}</p>
                    )}
                  </div>
                </div>

                {/* Explicit Consent Checkbox */}
                <label className="mt-3 p-3 rounded-lg bg-slate-50 border border-slate-200 flex items-start gap-2.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={consented}
                    onChange={(e) =>
                      setConsents((prev) => ({ ...prev, [reqDoc.doc_type]: e.target.checked }))
                    }
                    className="mt-0.5 rounded border-slate-300 text-brand-600"
                  />
                  <span className="text-xs text-slate-700">
                    {t("docs_consent_prefix")}
                  </span>
                </label>

                {/* Upload Controls */}
                <div className="mt-3 flex flex-wrap items-center gap-2.5">
                  <label
                    className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-lg text-xs font-semibold border transition-colors ${
                      consented && !isBusy
                        ? "bg-brand-600 text-white border-brand-600 hover:bg-brand-700 cursor-pointer"
                        : "bg-slate-100 text-slate-400 border-slate-200 cursor-not-allowed"
                    }`}
                  >
                    {isBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileUp className="w-3.5 h-3.5" />}
                    {isBusy ? t("docs_extracting") : `${t("docs_upload_btn")} ${docText.title}`}
                    <input
                      type="file"
                      accept=".pdf,.jpg,.jpeg,.png"
                      disabled={!consented || isBusy}
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0] || null;
                        e.target.value = "";
                        handleFileUpload(reqDoc.doc_type, f);
                      }}
                    />
                  </label>

                  {matchingSample && (
                    <button
                      type="button"
                      disabled={!consented || isBusy}
                      onClick={() => handleSampleUpload(reqDoc.doc_type, matchingSample.name)}
                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white border border-slate-300 text-xs font-semibold text-navy-800 hover:bg-slate-50 disabled:opacity-40"
                    >
                      <Play className="w-3 h-3 text-brand-600" />
                      {t("docs_dummy_btn")} {docText.title}
                    </button>
                  )}
                </div>

                {/* Uploaded & Extracted Preview */}
                {existing.length > 0 && (
                  <div className="mt-4 space-y-3">
                    {existing.map((sup) => (
                      <div
                        key={sup.id}
                        className="p-3.5 rounded-lg border border-emerald-200 bg-emerald-50/40"
                      >
                        <div className="flex items-center justify-between gap-2 mb-2">
                          <div className="flex items-center gap-2 min-w-0">
                            <CheckCircle2 className="w-4 h-4 text-emerald-700 shrink-0" />
                            <span className="text-xs font-semibold text-navy-900 truncate">{sup.filename}</span>
                            <span className="text-[11px] font-mono text-slate-500">
                              {t("docs_detected")}: {tDoc(sup.detected_doc_type).title} · {Math.round(sup.avg_confidence * 100)}% {t("common_conf")}
                            </span>
                          </div>
                          <button
                            type="button"
                            onClick={() => handleDeleteDoc(sup.id)}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs text-red-700 hover:bg-red-50"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                            {t("docs_delete")}
                          </button>
                        </div>

                        {sup.warnings.length > 0 && (
                          <div className="mb-2 p-2 rounded bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-start gap-1.5">
                            <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                            <span>{sup.warnings.join(" ")}</span>
                          </div>
                        )}

                        {sup.entities.length > 0 && (
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-2">
                            {sup.entities.map((ent) => (
                              <div
                                key={ent.canonical_key}
                                className="px-2.5 py-1.5 rounded bg-white border border-slate-200 text-xs"
                              >
                                <span className="text-slate-500 block">
                                  {tField(ent.label)} · {t("analysis_page")} {ent.page_number} ({Math.round(ent.confidence * 100)}%)
                                </span>
                                <span className="font-mono font-semibold text-navy-900">{ent.masked_value}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
