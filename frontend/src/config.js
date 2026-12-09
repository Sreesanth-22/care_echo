// UAT runs with one logged-in consultant per department. Until real login exists,
// the department's consultant is used wherever the app needs "the doctor": new
// consultations, the form header and (through the session) the PDF sign-off.
// VITE_DOCTOR_NAME still overrides the Neurology consultant.
export const DOCTOR_NAME = (import.meta.env.VITE_DOCTOR_NAME || "Dr. Sumathi").trim();

// Departments shown on the landing page. Each one owns its form templates
// (backend/data/templates/<id>.json) and its consultant. `staff` names fill the
// "Nurse / Jr. Doctor" slots on the form until login tells us who recorded;
// leave a name empty to show "Not set".
export const DEPARTMENTS = [
  {
    id: "neurology",
    name: "Neurology",
    short: "Neu",
    blurb: "Headache, seizures, stroke, movement disorders",
    consultant: DOCTOR_NAME,
    staff: { nurse: "", junior_doctor: "" },
    templates: {
      initial: "neurology_initial_assessment",
      reassessment: "neurology_reassessment_opd",
    },
  },
  {
    id: "nephrology",
    name: "Nephrology",
    short: "Nep",
    blurb: "CKD, dialysis, kidney transplant, stones",
    consultant: "Dr. Latha",
    staff: { nurse: "Radha", junior_doctor: "Dr. Ravi" },
    templates: {
      initial: "nephrology_initial_assessment",
      reassessment: "nephrology_reassessment_opd",
    },
  },
  {
    id: "orthopedics",
    name: "Orthopedics",
    short: "Ort",
    blurb: "Fractures, joint pain, spine, sports injuries",
    consultant: "Dr. Ramesh",
    staff: { nurse: "Ramya", junior_doctor: "Dr. Kalyan" },
    templates: {
      initial: "orthopedics_initial_assessment",
      reassessment: "orthopedics_reassessment_opd",
    },
  },
];

export function departmentById(id) {
  return DEPARTMENTS.find((d) => d.id === String(id || "").toLowerCase()) || null;
}

/** The department a template belongs to (template ids start with the department id). */
export function departmentForTemplate(templateId) {
  const id = String(templateId || "");
  return DEPARTMENTS.find((d) => Object.values(d.templates).includes(id) || id.startsWith(`${d.id}_`)) || DEPARTMENTS[0];
}

/** The department a saved session belongs to: its department name, else its template. */
export function departmentForSession(session) {
  const byName = DEPARTMENTS.find((d) => d.name.toLowerCase() === String(session?.department || "").toLowerCase());
  return byName || departmentForTemplate(session?.template_id);
}

export function isReassessmentTemplate(templateId) {
  return /reassessment/i.test(String(templateId || ""));
}
