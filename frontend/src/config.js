// UAT runs with one logged-in consultant per department. Until real login exists,
// the department's consultant is used wherever the app needs "the doctor": new
// consultations, the form header and (through the session) the PDF sign-off.
// VITE_DOCTOR_NAME still overrides the Neurology consultant.
export const DOCTOR_NAME = (import.meta.env.VITE_DOCTOR_NAME || "Dr. Rajkumar").trim();

// Departments shown on the landing page. Each one owns its initial assessment
// template (backend/data/templates/<id>_initial_assessment.json) and its
// consultant. Reassessment is one form shared by every department
// (reassessment_opd.json), opened as "<id>_reassessment_opd" so the backend
// titles and signs it for that department. `staff` names fill the
// "Nurse / Jr. Doctor" slots on the form until login tells us who recorded;
// leave a name empty to show "Not set".
export const DEPARTMENTS = [
  {
    id: "neurology",
    name: "Neurology",
    short: "Neu",
    blurb: "Headache, seizures, stroke, movement disorders",
    consultant: DOCTOR_NAME,
    staff: { nurse: "Sandhiya", junior_doctor: "Dr. Sarvesh" },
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
    staff: { nurse: "Ramya", junior_doctor: "Dr. Surya" },
    templates: {
      initial: "orthopedics_initial_assessment",
      reassessment: "orthopedics_reassessment_opd",
    },
  },
  {
    id: "cardiology",
    name: "Cardiology",
    short: "Car",
    blurb: "Chest pain, heart failure, hypertension, arrhythmia",
    consultant: "Dr. Raguram",
    staff: { nurse: "Vaishnavi", junior_doctor: "Dr. Kaviya" },
    templates: {
      initial: "cardiology_initial_assessment",
      reassessment: "cardiology_reassessment_opd",
    },
  },
  {
    id: "diabetology",
    name: "Diabetology",
    short: "Dia",
    blurb: "Type 1 and type 2 diabetes, insulin, diabetic foot",
    consultant: "Dr. Karthika",
    staff: { nurse: "Sahana", junior_doctor: "Dr. Swathi" },
    templates: {
      initial: "diabetology_initial_assessment",
      reassessment: "diabetology_reassessment_opd",
    },
  },
  {
    id: "ent",
    name: "ENT",
    short: "ENT",
    blurb: "Ear, nose and throat, hearing, sinus, voice",
    consultant: "Dr. Elango",
    staff: { nurse: "Vishnu Priya", junior_doctor: "Dr. Balakumar" },
    // ENT's paper form is the same for both visits: the backend serves the
    // ENT form for ent_reassessment_opd ("reassessment_form" in its template).
    templates: {
      initial: "ent_initial_assessment",
      reassessment: "ent_reassessment_opd",
    },
  },
  {
    id: "general_medicine",
    name: "General Medicine",
    short: "GM",
    blurb: "Fever, infections, diabetes, hypertension, general OPD",
    consultant: "Dr. Catherine",
    staff: { nurse: "Sara", junior_doctor: "Dr. Sri Priya" },
    templates: {
      initial: "general_medicine_initial_assessment",
      reassessment: "general_medicine_reassessment_opd",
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
