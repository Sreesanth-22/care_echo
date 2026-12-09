/** Role metadata and status tones shared by the consultation screen. */

export const ROLES = {
  nurse: {
    key: "nurse",
    label: "Nurse",
    short: "N",
    color: "var(--role-nurse)",
    surface: "var(--role-nurse-surface)",
    border: "var(--role-nurse-border)",
    hint: "Vitals and allergies",
  },
  junior_doctor: {
    key: "junior_doctor",
    label: "Jr. Doctor",
    short: "Jr",
    color: "var(--role-junior)",
    surface: "var(--role-junior-surface)",
    border: "var(--role-junior-border)",
    hint: "History, findings and plan",
  },
  senior_doctor: {
    key: "senior_doctor",
    label: "Sr. Doctor",
    short: "Sr",
    color: "var(--role-senior)",
    surface: "var(--role-senior-surface)",
    border: "var(--role-senior-border)",
    hint: "Review, changes and sign-off",
  },
};

export const ROLE_ORDER = ["nurse", "junior_doctor", "senior_doctor"];

/** Map the free-text save/draft status to a tone the header can show. */
export function statusTone(text = "") {
  const t = text.toLowerCase();
  if (/fail|error/.test(t)) return "error";
  if (/enter uhid|behind|unsaved|unfinished/.test(t)) return "warn";
  if (/saving|updating|generating|mapping|reverting|…/.test(t)) return "busy";
  if (/saved|synced|reverted/.test(t)) return "ok";
  return "idle";
}

