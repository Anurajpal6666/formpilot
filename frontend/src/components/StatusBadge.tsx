import { useLanguage } from "../i18n";

const STATUS_STYLE: Record<string, string> = {
  verified: "bg-emerald-50 text-emerald-800 border-emerald-200",
  manually_corrected: "bg-emerald-50 text-emerald-800 border-emerald-200",
  ready_for_submission: "bg-emerald-50 text-emerald-800 border-emerald-200",
  analyzed: "bg-brand-50 text-brand-700 border-brand-100",
  in_progress: "bg-amber-50 text-amber-800 border-amber-200",
  needs_review: "bg-amber-50 text-amber-800 border-amber-200",
  flagged_missing: "bg-red-50 text-red-800 border-red-200",
  flagged_unreadable: "bg-red-50 text-red-800 border-red-200",
  flagged_ambiguous: "bg-red-50 text-red-800 border-red-200",
  required: "bg-red-50 text-red-800 border-red-200",
  optional: "bg-slate-100 text-slate-700 border-slate-200",
  uncertain: "bg-amber-50 text-amber-800 border-amber-200",
};

export function StatusBadge({ status }: { status: string }) {
  const { t } = useLanguage();
  const cls = STATUS_STYLE[status] || "bg-slate-100 text-slate-700 border-slate-200";
  const key = `st_${status}`;
  const translated = t(key);
  const label = translated === key ? status.replaceAll("_", " ") : translated;
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold border whitespace-nowrap ${cls}`}
    >
      {label}
    </span>
  );
}
