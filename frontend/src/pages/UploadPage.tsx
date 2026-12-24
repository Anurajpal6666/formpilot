import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertCircle, FileText, FileUp, Loader2, Play, X } from "lucide-react";
import { api } from "../api";
import { ReadAloudButton } from "../components/ReadAloudButton";
import { useLanguage } from "../i18n";
import type { SampleForm } from "../types";

const ALLOWED_TYPES = ["application/pdf", "image/jpeg", "image/png"];
const MAX_MB = 20;

export function UploadPage() {
  const navigate = useNavigate();
  const { t } = useLanguage();
  const inputRef = useRef<HTMLInputElement>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState("");
  const [samples, setSamples] = useState<SampleForm[]>([]);

  useEffect(() => {
    api.getSamples().then(setSamples).catch(() => setSamples([]));
  }, []);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const selectFile = (file: File | null) => {
    setError("");
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      setPreviewUrl(null);
    }
    if (!file) {
      setSelectedFile(null);
      return;
    }

    const ext = file.name.split(".").pop()?.toLowerCase() || "";
    if (!ALLOWED_TYPES.includes(file.type) && !["pdf", "jpg", "jpeg", "png"].includes(ext)) {
      setError("Please upload a PDF, JPG, or PNG file.");
      return;
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      setError(`File is too large (${(file.size / 1024 / 1024).toFixed(1)} MB). Max size is ${MAX_MB} MB.`);
      return;
    }

    setSelectedFile(file);
    if (!title) {
      setTitle(file.name.replace(/\.[^/.]+$/, "").replace(/[_-]+/g, " "));
    }
    if (file.type.startsWith("image/")) {
      setPreviewUrl(URL.createObjectURL(file));
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    if (e.dataTransfer.files.length > 0) {
      selectFile(e.dataTransfer.files[0]);
    }
  };

  const handleStartAnalysis = async () => {
    if (!selectedFile) return;
    setError("");
    setAnalyzing(true);
    setUploadProgress(10);
    try {
      const app = await api.uploadApplicationWithProgress(selectedFile, title, (pct) => {
        setUploadProgress(pct);
      });
      navigate(`/applications/${app.id}/analysis`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not analyze this document.");
      setAnalyzing(false);
      setUploadProgress(0);
    }
  };

  const handleRunSample = async (sampleName: string) => {
    setError("");
    setAnalyzing(true);
    setUploadProgress(40);
    try {
      const app = await api.createFromSample(sampleName);
      setUploadProgress(100);
      navigate(`/applications/${app.id}/analysis`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not analyze sample form.");
      setAnalyzing(false);
      setUploadProgress(0);
    }
  };

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      <div className="flex items-start justify-between gap-4 mb-6">
        <div>
          <p className="text-xs font-semibold text-brand-700 uppercase tracking-wide mb-1">{t("upload_step")}</p>
          <h1 className="text-2xl font-bold text-navy-900">{t("upload_title")}</h1>
          <p className="text-sm text-slate-600 mt-1">{t("upload_sub")}</p>
        </div>
        <ReadAloudButton text={`${t("upload_title")}. ${t("upload_sub")}`} />
      </div>

      {error && (
        <div className="mb-5 p-3.5 rounded-lg bg-red-50 border border-red-200 text-red-800 text-sm flex items-start gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="bg-white border border-slate-200 rounded-xl p-6 space-y-5">
        {!selectedFile ? (
          <div
            onClick={() => inputRef.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={handleDrop}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") inputRef.current?.click(); }}
            className={`border-2 border-dashed rounded-xl p-10 text-center cursor-pointer transition-colors ${
              dragOver
                ? "border-brand-600 bg-brand-50/50"
                : "border-slate-300 hover:border-brand-600 bg-slate-50/60"
            }`}
          >
            <input
              ref={inputRef}
              type="file"
              accept=".pdf,.jpg,.jpeg,.png"
              className="hidden"
              onChange={(e) => selectFile(e.target.files?.[0] || null)}
            />
            <div className="w-12 h-12 rounded-xl bg-white border border-slate-200 text-brand-600 flex items-center justify-center mx-auto mb-3">
              <FileUp className="w-6 h-6" />
            </div>
            <p className="font-semibold text-navy-900">{t("upload_drop")}</p>
            <p className="text-xs text-slate-500 mt-1">{t("upload_limits")}</p>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="border border-slate-200 rounded-xl p-4 bg-slate-50">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0">
                  <span className="w-10 h-10 rounded-lg bg-brand-50 text-brand-700 flex items-center justify-center shrink-0">
                    <FileText className="w-5 h-5" />
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-navy-900 truncate">{selectedFile.name}</p>
                    <p className="text-xs text-slate-500 font-mono">
                      {(selectedFile.size / 1024).toFixed(1)} KB
                    </p>
                  </div>
                </div>
                {!analyzing && (
                  <button
                    type="button"
                    onClick={() => selectFile(null)}
                    aria-label="Remove file"
                    className="p-1.5 rounded-md text-slate-500 hover:text-navy-900 hover:bg-slate-200"
                  >
                    <X className="w-4 h-4" />
                  </button>
                )}
              </div>

              {previewUrl && (
                <div className="mt-3 rounded-lg overflow-hidden border border-slate-200 bg-white max-h-64 flex justify-center">
                  <img src={previewUrl} alt="Form preview" className="max-h-64 object-contain" />
                </div>
              )}
            </div>

            <div>
              <label htmlFor="appTitle" className="block text-xs font-medium text-slate-700 mb-1">
                {t("upload_name_lbl")}
              </label>
              <input
                id="appTitle"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder={t("upload_name_ph")}
                className="w-full px-3.5 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
          </div>
        )}

        {analyzing && (
          <div className="space-y-2 p-4 rounded-lg bg-brand-50 border border-brand-100">
            <div className="flex items-center justify-between text-xs font-medium text-brand-700">
              <span className="inline-flex items-center gap-2">
                <Loader2 className="w-4 h-4 animate-spin" />
                {uploadProgress < 95 ? t("upload_uploading") : t("upload_reading")}
              </span>
              <span className="font-mono">{uploadProgress}%</span>
            </div>
            <div className="w-full h-2 bg-white rounded-full overflow-hidden border border-brand-100">
              <div
                className="h-full bg-brand-600 transition-all duration-300"
                style={{ width: `${uploadProgress}%` }}
              />
            </div>
          </div>
        )}

        <div className="flex justify-end">
          <button
            type="button"
            disabled={!selectedFile || analyzing}
            onClick={handleStartAnalysis}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-brand-600 text-white text-sm font-semibold hover:bg-brand-700 disabled:opacity-40"
          >
            {analyzing ? t("upload_analyzing") : t("upload_btn")}
          </button>
        </div>
      </div>

      {/* Quiet Sample Forms Bar */}
      {samples.length > 0 && (
        <div className="mt-6 bg-white border border-slate-200 rounded-xl p-5">
          <p className="text-xs font-semibold text-slate-600 uppercase tracking-wide mb-3">
            {t("upload_samples_title")}
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
            {samples.map((s) => (
              <button
                key={s.name}
                type="button"
                disabled={analyzing}
                onClick={() => handleRunSample(s.name)}
                className="p-3 rounded-lg border border-slate-200 bg-slate-50 hover:bg-slate-100 text-left flex items-center justify-between gap-2 disabled:opacity-50"
              >
                <div className="min-w-0">
                  <p className="text-xs font-semibold text-navy-900 truncate" title={s.name}>
                    {s.name.replace(/^\d+_/, "").replace(/\.[^/.]+$/, "").replaceAll("_", " ")}
                  </p>
                  <p className="text-[11px] font-mono text-slate-500">
                    {s.file_type.toUpperCase()} · {s.size_kb}
                  </p>
                </div>
                <Play className="w-3.5 h-3.5 text-brand-600 shrink-0" />
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
