import { useEffect, useState } from "react";
import { Volume2, VolumeX } from "lucide-react";
import { SPEECH_LOCALE, useLanguage } from "../i18n";

export function ReadAloudButton({ text }: { text: string }) {
  const { lang, t } = useLanguage();
  const [speaking, setSpeaking] = useState(false);

  useEffect(() => {
    return () => {
      if ("speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, []);

  if (typeof window === "undefined" || !("speechSynthesis" in window)) {
    return null;
  }

  const toggleSpeak = () => {
    if (speaking) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
      return;
    }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = SPEECH_LOCALE[lang];
    utter.rate = 0.95;
    utter.onend = () => setSpeaking(false);
    utter.onerror = () => setSpeaking(false);
    setSpeaking(true);
    window.speechSynthesis.speak(utter);
  };

  return (
    <button
      type="button"
      onClick={toggleSpeak}
      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-medium text-navy-800 hover:bg-slate-50 whitespace-nowrap shrink-0"
      title={speaking ? t("stop_listening") : t("listen")}
    >
      {speaking ? <VolumeX className="w-3.5 h-3.5 text-red-600" /> : <Volume2 className="w-3.5 h-3.5 text-brand-600" />}
      <span>{speaking ? t("stop_listening") : t("listen")}</span>
    </button>
  );
}
