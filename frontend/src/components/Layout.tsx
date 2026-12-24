import React, { useEffect, useState } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { FileCheck2, Menu, X, LogOut, User as UserIcon, Landmark } from "lucide-react";
import { useAuth } from "../AuthContext";
import { useLanguage, type Lang } from "../i18n";

const LANG_OPTIONS: [Lang, string][] = [
  ["en", "EN"],
  ["bn", "বাংলা"],
  ["hi", "हिन्दी"],
];

const TEXT_SCALES = [94, 100, 112] as const;

export function Layout({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const { lang, setLang, t } = useLanguage();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [textScale, setTextScale] = useState<number>(() => {
    const saved = Number(localStorage.getItem("formpilot_text_scale"));
    return TEXT_SCALES.includes(saved as 94 | 100 | 112) ? saved : 100;
  });

  useEffect(() => {
    document.documentElement.style.fontSize = `${textScale}%`;
    localStorage.setItem("formpilot_text_scale", String(textScale));
  }, [textScale]);

  const handleLogout = async () => {
    await logout();
    setMobileOpen(false);
    navigate("/");
  };

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `px-3.5 py-2 rounded text-sm font-semibold transition-colors whitespace-nowrap border-b-2 ${
      isActive
        ? "border-amber-400 text-white bg-white/10"
        : "border-transparent text-slate-200 hover:text-white hover:bg-white/10"
    }`;

  const renderLangSwitcher = () => (
    <div
      className="inline-flex items-center bg-navy-900 border border-white/20 rounded p-0.5 text-xs shrink-0"
      role="group"
      aria-label="Language"
    >
      {LANG_OPTIONS.map(([code, lbl]) => (
        <button
          key={code}
          type="button"
          onClick={() => setLang(code)}
          className={`px-2.5 py-1 rounded font-semibold transition-colors whitespace-nowrap ${
            lang === code
              ? "bg-white text-navy-900"
              : "text-slate-200 hover:text-white"
          }`}
        >
          {lbl}
        </button>
      ))}
    </div>
  );

  return (
    <div className="min-h-screen flex flex-col bg-[#F3F5F8] text-navy-900">
      <header className="sticky top-0 z-40 shadow-sm">
        {/* Official Citizen Portal Accessibility & Language Utility Strip */}
        <div className="bg-navy-950 text-slate-200 border-b border-white/10">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-9 flex items-center justify-between gap-3 text-xs">
            <div className="flex items-center gap-3 min-w-0">
              <a
                href="#main-content"
                className="hidden sm:inline-block text-slate-300 hover:text-white underline underline-offset-2 shrink-0"
              >
                {t("skip_to_content")}
              </a>
              <span className="hidden sm:inline text-white/30">|</span>
              <span className="truncate font-medium tracking-wide text-slate-200">
                {t("portal_tagline")}
              </span>
            </div>
            <div className="flex items-center gap-2.5 shrink-0">
              {/* Elderly-Friendly Text Size Controls (A- / A / A+) */}
              <div
                className="hidden sm:inline-flex items-center bg-navy-900 border border-white/20 rounded p-0.5 text-[11px]"
                role="group"
                aria-label="Text size"
              >
                {[
                  [94, "A-"],
                  [100, "A"],
                  [112, "A+"],
                ].map(([val, lbl]) => (
                  <button
                    key={String(val)}
                    type="button"
                    onClick={() => setTextScale(Number(val))}
                    className={`px-1.5 py-0.5 rounded font-bold transition-colors ${
                      textScale === val ? "bg-white text-navy-900" : "text-slate-200 hover:text-white"
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              {renderLangSwitcher()}
            </div>
          </div>
        </div>

        {/* Main Official Deep-Navy Header */}
        <div className="bg-navy-900 text-white">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
            <Link to="/" className="flex items-center gap-3 shrink-0">
              <span className="w-10 h-10 rounded bg-white text-navy-900 flex items-center justify-center border border-slate-200">
                <Landmark className="w-5 h-5 text-navy-900" />
              </span>
              <div className="leading-tight">
                <span className="font-bold text-lg tracking-tight text-white flex items-center gap-1.5">
                  FormPilot
                  <FileCheck2 className="w-4 h-4 text-amber-400" />
                </span>
                <span className="text-[11px] text-slate-300 hidden sm:block">
                  {t("portal_tagline")}
                </span>
              </div>
            </Link>

            <nav className="hidden md:flex items-center gap-1" aria-label="Main navigation">
              {user ? (
                <>
                  <NavLink to="/dashboard" className={navLinkClass}>
                    {t("nav_dashboard")}
                  </NavLink>
                  <NavLink to="/upload" className={navLinkClass}>
                    {t("nav_upload")}
                  </NavLink>
                  <NavLink to="/profile" className={navLinkClass}>
                    {t("nav_profile")}
                  </NavLink>
                </>
              ) : (
                <>
                  <a href="/#how-it-works" className="px-3.5 py-2 text-sm font-semibold text-slate-200 hover:text-white whitespace-nowrap">
                    {t("nav_how_it_works")}
                  </a>
                  <a href="/#security" className="px-3.5 py-2 text-sm font-semibold text-slate-200 hover:text-white whitespace-nowrap">
                    {t("nav_security")}
                  </a>
                </>
              )}
            </nav>

            <div className="hidden md:flex items-center gap-2.5">
              {user ? (
                <>
                  <Link
                    to="/profile"
                    className="inline-flex items-center gap-2 px-3 py-1.5 rounded bg-white/10 border border-white/20 text-sm text-white hover:bg-white/20 transition-colors"
                  >
                    <UserIcon className="w-4 h-4 text-slate-200" />
                    <span className="max-w-[140px] truncate font-medium">{user.full_name}</span>
                  </Link>
                  <button
                    onClick={handleLogout}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded text-sm font-semibold text-slate-200 hover:text-white hover:bg-white/10 whitespace-nowrap"
                  >
                    <LogOut className="w-4 h-4" />
                    {t("nav_signout")}
                  </button>
                </>
              ) : (
                <>
                  <Link
                    to="/login"
                    className="px-3.5 py-2 rounded text-sm font-semibold text-slate-200 hover:text-white hover:bg-white/10 whitespace-nowrap"
                  >
                    {t("nav_signin")}
                  </Link>
                  <Link
                    to="/upload"
                    className="px-4 py-2 rounded text-sm font-semibold bg-white text-navy-900 hover:bg-slate-100 transition-colors whitespace-nowrap"
                  >
                    {t("nav_start")}
                  </Link>
                </>
              )}
            </div>

            <div className="md:hidden flex items-center gap-2">
              <button
                className="p-2 rounded text-slate-200 hover:bg-white/10"
                aria-label="Toggle menu"
                onClick={() => setMobileOpen((v) => !v)}
              >
                {mobileOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
              </button>
            </div>
          </div>
        </div>

        {/* Subtle 3px Official Civic Accent Bar */}
        <div className="h-1 w-full grid grid-cols-3" aria-hidden="true">
          <div className="bg-[#D97706]" />
          <div className="bg-white" />
          <div className="bg-[#15803D]" />
        </div>

        {mobileOpen && (
          <div className="md:hidden border-b border-slate-300 bg-white px-4 py-3 space-y-1 shadow-md">
            {user ? (
              <>
                <NavLink to="/dashboard" className="block px-3 py-2 rounded text-sm font-semibold text-navy-900 hover:bg-slate-100" onClick={() => setMobileOpen(false)}>
                  {t("nav_dashboard")}
                </NavLink>
                <NavLink to="/upload" className="block px-3 py-2 rounded text-sm font-semibold text-navy-900 hover:bg-slate-100" onClick={() => setMobileOpen(false)}>
                  {t("nav_upload")}
                </NavLink>
                <NavLink to="/profile" className="block px-3 py-2 rounded text-sm font-semibold text-navy-900 hover:bg-slate-100" onClick={() => setMobileOpen(false)}>
                  {t("nav_profile")}
                </NavLink>
                <button
                  onClick={handleLogout}
                  className="w-full text-left px-3 py-2 rounded text-sm font-semibold text-red-700 hover:bg-red-50"
                >
                  {t("nav_signout")} ({user.email})
                </button>
              </>
            ) : (
              <>
                <Link to="/login" className="block px-3 py-2 rounded text-sm font-semibold text-navy-900 hover:bg-slate-100" onClick={() => setMobileOpen(false)}>
                  {t("nav_signin")}
                </Link>
                <Link to="/upload" className="block px-3 py-2 rounded text-sm font-semibold bg-brand-600 text-white text-center" onClick={() => setMobileOpen(false)}>
                  {t("nav_start")}
                </Link>
              </>
            )}
          </div>
        )}
      </header>

      <main id="main-content" className="flex-1 pb-12">{children}</main>
    </div>
  );
}
