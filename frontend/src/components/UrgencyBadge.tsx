import { useTranslation } from "react-i18next";
import type { Urgency } from "../types";
import { AlertIcon, CheckIcon, ClockIcon } from "./Icons";

// Icon shape + words carry the meaning; colour is only reinforcement (works for colour-blind users).
const look: Record<Urgency, { cls: string; Icon: () => JSX.Element }> = {
  routine: { cls: "border-calm-700 bg-calm-100 text-calm-800", Icon: CheckIcon },
  soon: { cls: "border-amber-700 bg-amber-50 text-amber-900", Icon: ClockIcon },
  urgent: { cls: "border-red-700 bg-red-50 text-red-900", Icon: AlertIcon },
};

export function UrgencyBadge({ urgency }: { urgency: Urgency }) {
  const { t } = useTranslation();
  const { cls, Icon } = look[urgency];
  return (
    <div className={`flex items-center gap-3 rounded-xl border-2 px-4 py-3 ${cls}`}>
      <Icon />
      <div>
        <p className="font-bold">{t(`urgency.${urgency}`)}</p>
        <p className="text-sm">{t(`urgency.${urgency}Hint`)}</p>
      </div>
    </div>
  );
}
