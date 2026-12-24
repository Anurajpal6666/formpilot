import { Link } from "react-router-dom";
import { Check } from "lucide-react";
import { useLanguage } from "../i18n";

interface WorkflowStepperProps {
  appId: string;
  currentStep: "analysis" | "documents" | "fill" | "verify" | "preview";
}

const STEPS = [
  { key: "upload", labelKey: "step_upload", path: () => "/upload" },
  { key: "analysis", labelKey: "step_understand", path: (id: string) => `/applications/${id}/analysis` },
  { key: "documents", labelKey: "step_documents", path: (id: string) => `/applications/${id}/documents` },
  { key: "fill", labelKey: "step_answer", path: (id: string) => `/applications/${id}/fill` },
  { key: "verify", labelKey: "step_verify", path: (id: string) => `/applications/${id}/verify` },
  { key: "preview", labelKey: "step_result", path: (id: string) => `/applications/${id}/preview` },
] as const;

export function WorkflowStepper({ appId, currentStep }: WorkflowStepperProps) {
  const { t } = useLanguage();
  const currentIdx = STEPS.findIndex((s) => s.key === currentStep);

  return (
    <nav aria-label="Application steps" className="bg-white border border-slate-300 rounded mb-6">
      <ol className="flex items-center justify-between divide-x divide-slate-200 overflow-x-auto">
        {STEPS.map((step, idx) => {
          const isCompleted = idx < currentIdx;
          const isCurrent = idx === currentIdx;
          return (
            <li key={step.key} className="flex-1 min-w-fit">
              <Link
                to={step.path(appId)}
                className={`flex items-center justify-center gap-2 px-3 py-3 text-xs font-semibold transition-colors whitespace-nowrap border-b-2 ${
                  isCurrent
                    ? "bg-brand-50 text-brand-700 border-brand-600"
                    : isCompleted
                    ? "text-navy-900 border-emerald-600 hover:bg-slate-50"
                    : "text-slate-500 border-transparent hover:bg-slate-50"
                }`}
              >
                <span
                  className={`w-5 h-5 rounded-full flex items-center justify-center text-[11px] font-bold ${
                    isCompleted
                      ? "bg-emerald-700 text-white"
                      : isCurrent
                      ? "bg-brand-600 text-white"
                      : "bg-slate-200 text-slate-600"
                  }`}
                >
                  {isCompleted ? <Check className="w-3 h-3" /> : idx + 1}
                </span>
                <span>{t(step.labelKey)}</span>
              </Link>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
