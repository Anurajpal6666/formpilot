import { Link } from "react-router-dom";
import { ArrowRight, CheckCircle2, Lock, ShieldCheck } from "lucide-react";
import { useAuth } from "../AuthContext";
import { useLanguage } from "../i18n";
import { ReadAloudButton } from "../components/ReadAloudButton";

const STEP_KEYS = [
  { num: "1", t: "landing_s1_t", d: "landing_s1_d" },
  { num: "2", t: "landing_s2_t", d: "landing_s2_d" },
  { num: "3", t: "landing_s3_t", d: "landing_s3_d" },
  { num: "4", t: "landing_s4_t", d: "landing_s4_d" },
  { num: "5", t: "landing_s5_t", d: "landing_s5_d" },
];

export function LandingPage() {
  const { user } = useAuth();
  const { t } = useLanguage();

  return (
    <div>
      {/* Official Citizen Service Hero Banner */}
      <section className="bg-white border-b-2 border-slate-300">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-12 sm:py-16">
          <div className="border-l-4 border-brand-600 pl-5">
            <div className="flex items-start justify-between gap-4">
              <h1 className="text-3xl sm:text-4xl font-bold tracking-tight text-navy-900 leading-tight max-w-3xl">
                {t("hero_title")}
              </h1>
              <ReadAloudButton text={`${t("hero_title")} ${t("hero_sub")}`} />
            </div>
            <p className="mt-3 text-base sm:text-lg text-slate-700 leading-relaxed max-w-2xl">
              {t("hero_sub")}
            </p>
            <div className="mt-7 flex flex-wrap items-center gap-3">
              <Link
                to={user ? "/upload" : "/login?next=/upload"}
                className="inline-flex items-center gap-2 px-6 py-3 rounded bg-brand-600 text-white font-semibold text-base hover:bg-brand-700 transition-colors"
              >
                {t("hero_cta")}
                <ArrowRight className="w-4 h-4" />
              </Link>
              <Link
                to={user ? "/dashboard" : "/login"}
                className="inline-flex items-center gap-2 px-5 py-3 rounded bg-white text-navy-900 font-semibold text-base border-2 border-navy-900 hover:bg-slate-100 transition-colors"
              >
                {user ? t("nav_dashboard") : t("hero_demo")}
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Official Citizen Services Directory */}
      <section className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 pt-10 pb-4">
        <h2 className="text-xl font-bold text-navy-900 pb-3 border-b-2 border-navy-900 mb-5">
          {t("svc_title")}
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {[
            { t: "svc_1_t", d: "svc_1_d" },
            { t: "svc_2_t", d: "svc_2_d" },
            { t: "svc_3_t", d: "svc_3_d" },
            { t: "svc_4_t", d: "svc_4_d" },
          ].map((svc) => (
            <Link
              key={svc.t}
              to={user ? "/upload" : "/login?next=/upload"}
              className="bg-white border border-slate-300 border-l-4 border-l-brand-600 rounded p-4 hover:bg-brand-50/40 transition-colors flex items-start justify-between gap-3"
            >
              <div>
                <h3 className="font-bold text-sm text-navy-900">{t(svc.t)}</h3>
                <p className="text-xs text-slate-700 mt-1 leading-relaxed">{t(svc.d)}</p>
              </div>
              <ArrowRight className="w-4 h-4 text-brand-600 shrink-0 mt-0.5" />
            </Link>
          ))}
        </div>
      </section>

      {/* Structured Numbered Official Procedure */}
      <section id="how-it-works" className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-10">
        <h2 className="text-xl font-bold text-navy-900 pb-3 border-b-2 border-navy-900 mb-6">
          {t("landing_how_title")}
        </h2>
        <div className="bg-white border border-slate-300 rounded divide-y sm:divide-y-0 sm:divide-x divide-slate-200 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5">
          {STEP_KEYS.map((s) => (
            <div key={s.num} className="p-5">
              <span className="inline-flex items-center justify-center w-7 h-7 rounded bg-navy-900 text-white text-xs font-bold mb-3">
                {s.num}
              </span>
              <h3 className="font-bold text-sm text-navy-900">{t(s.t)}</h3>
              <p className="text-xs text-slate-700 mt-1.5 leading-relaxed">{t(s.d)}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Official Security & Verification Guarantees */}
      <section id="security" className="bg-white border-t border-slate-300">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-12">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            <div className="border-t-2 border-brand-600 pt-4 flex items-start gap-3">
              <CheckCircle2 className="w-5 h-5 text-brand-600 shrink-0 mt-0.5" />
              <div>
                <h3 className="font-bold text-sm text-navy-900">{t("landing_sec1_t")}</h3>
                <p className="text-xs text-slate-700 mt-1 leading-relaxed">{t("landing_sec1_d")}</p>
              </div>
            </div>
            <div className="border-t-2 border-brand-600 pt-4 flex items-start gap-3">
              <Lock className="w-5 h-5 text-brand-600 shrink-0 mt-0.5" />
              <div>
                <h3 className="font-bold text-sm text-navy-900">{t("landing_sec2_t")}</h3>
                <p className="text-xs text-slate-700 mt-1 leading-relaxed">{t("landing_sec2_d")}</p>
              </div>
            </div>
            <div className="border-t-2 border-brand-600 pt-4 flex items-start gap-3">
              <ShieldCheck className="w-5 h-5 text-brand-600 shrink-0 mt-0.5" />
              <div>
                <h3 className="font-bold text-sm text-navy-900">{t("landing_sec3_t")}</h3>
                <p className="text-xs text-slate-700 mt-1 leading-relaxed">{t("landing_sec3_d")}</p>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
