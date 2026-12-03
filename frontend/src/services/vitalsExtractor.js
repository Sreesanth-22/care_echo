/**
 * Client-side clinical vitals regex extractor.
 * Instantly extracts vitals from conversational or dictation transcripts,
 * serving both as an immediate response and robust fallback to LLM generation.
 */

export function extractVitalsFromTranscript(text) {
  if (!text || typeof text !== "string") return {};

  const clean = text.replace(/,/g, " ").replace(/\s+/g, " ");
  const vitals = {};

  // 1. Blood Pressure (e.g. 120/80, 135/85, 120 by 80)
  const bpMatch =
    clean.match(/\b(?:bp|blood\s*pressure)\D*(\d{2,3})\s*(?:[\/\-]|by|over)\s*(\d{2,3})\b/i) ||
    clean.match(/\b(9\d|1\d\d|2[0-4]\d)\s*[\/\-]\s*([5-9]\d|1[01]\d)\b/);
  if (bpMatch) {
    vitals.bp = `${bpMatch[1]}/${bpMatch[2]}`;
  }

  // 2. Pulse / Heart Rate (e.g. pulse 72, heart rate 80 bpm)
  const pulseMatch = clean.match(/\b(?:pulse(?:\s*rate)?|heart\s*rate|hr)\D*(\d{2,3})\b/i);
  if (pulseMatch) {
    const val = parseInt(pulseMatch[1], 10);
    if (val >= 40 && val <= 220) {
      vitals.pulse = String(val);
    }
  }

  // 3. Temperature (e.g. temp 98.6, temperature 99 F, 100.4)
  const tempMatch = clean.match(/\b(?:temp(?:erature)?)\D*(\d{2,3}(?:\.\d{1,2})?)\b/i);
  if (tempMatch) {
    const val = parseFloat(tempMatch[1]);
    if (val >= 90 && val <= 108) {
      vitals.temp = String(val);
    }
  }

  // 4. SpO2 / Oxygen Saturation (e.g. spo2 98%, saturation 99)
  const spo2Match = clean.match(/\b(?:spo2|oxygen|saturation|sat|o2)\D*(\d{2,3})\b/i);
  if (spo2Match) {
    const val = parseInt(spo2Match[1], 10);
    if (val >= 50 && val <= 100) {
      vitals.spo2 = String(val);
    }
  }

  // 5. Respiratory Rate (e.g. RR 18, respiratory rate 16)
  const rrMatch = clean.match(/\b(?:rr|respiratory\s*rate|respiration)\D*(\d{1,2})\b/i);
  if (rrMatch) {
    const val = parseInt(rrMatch[1], 10);
    if (val >= 8 && val <= 50) {
      vitals.rr = String(val);
    }
  }

  // 6. Height (e.g. height 165 cm, 172 cms)
  const heightMatch = clean.match(/\b(?:height|ht)\D*(\d{2,3}(?:\.\d{1,2})?)\b/i);
  if (heightMatch) {
    const val = parseFloat(heightMatch[1]);
    if (val >= 40 && val <= 250) {
      vitals.height = String(val);
    }
  }

  // 7. Weight (e.g. weight 68 kg, 72.5 kgs)
  const weightMatch = clean.match(/\b(?:weight|wt)\D*(\d{2,3}(?:\.\d{1,2})?)\b/i);
  if (weightMatch) {
    const val = parseFloat(weightMatch[1]);
    if (val >= 2 && val <= 300) {
      vitals.weight = String(val);
    }
  }

  // 8. Drug Allergies
  const allergyMatch = clean.match(/\b(?:allergy|allergic)\D*(?:to)?\s*([a-zA-Z\s]{3,30})/i);
  if (allergyMatch) {
    const matched = allergyMatch[1].trim();
    if (!/none|nil|no|denies/i.test(matched)) {
      vitals.drug_allergy = { answer: "YES", text: matched };
    } else {
      vitals.drug_allergy = { answer: "NO", text: "No known drug allergies" };
    }
  }

  return vitals;
}
