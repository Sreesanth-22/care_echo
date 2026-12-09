const API_URL =
  import.meta.env.VITE_API_URL ??
  (typeof window !== "undefined" && window.location.port === "5173"
    ? `http://${window.location.hostname}:8001`
    : "");

export async function checkHealth() {
  const response = await fetch(`${API_URL}/health`);
  const data = await response.json();
  return data;
}

export async function createSession(params) {
  const response = await fetch(`${API_URL}/api/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      uhid: params.uhid,
      username: params.username,
      role: params.role,
      template_id: params.templateId || params.template_id,
      department: params.department,
      patient_name: params.patient_name || params.name,
      custom_field_name: params.custom_field_name,
      custom_field_value: params.custom_field_value,
    }),
  });
  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || "Failed to create session");
  }
  return response.json();
}

export async function listSessions() {
  const response = await fetch(`${API_URL}/api/sessions?limit=200`);
  if (!response.ok) {
    throw new Error("Failed to load sessions");
  }
  return response.json();
}

export async function getSession(sessionId) {
  const response = await fetch(`${API_URL}/api/sessions/${sessionId}`);
  return response.json();
}

export async function updateSession(sessionId, data) {
  const response = await fetch(`${API_URL}/api/sessions/${sessionId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const err = new Error(error.detail || "Failed to update session");
    err.status = response.status;
    throw err;
  }
  return response.json();
}

export async function getSessionTranscripts(sessionId) {
  const response = await fetch(`${API_URL}/api/sessions/${sessionId}/transcripts`);
  if (!response.ok) {
    throw new Error("Failed to load session transcripts");
  }
  return response.json();
}

export async function saveSessionAudio(
  sessionId,
  audioBlob,
  type = "doctor",
  username = "User",
  role = "DOCTOR",
  extra = {}
) {
  const formData = new FormData();
  formData.append("audio", audioBlob, `${sessionId}_${type}.wav`);
  formData.append("type", type);
  formData.append("username", username);
  formData.append("role", role);
  if (extra.language) formData.append("language", extra.language);
  if (extra.conversation_type) formData.append("conversation_type", extra.conversation_type);
  if (extra.audio_quality) formData.append("audio_quality", extra.audio_quality);
  if (extra.speaker_count) formData.append("speaker_count", extra.speaker_count);

  const response = await fetch(`${API_URL}/api/sessions/${sessionId}/audio`, {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || "Failed to save audio recording");
  }
  return response.json();
}

export function sessionAudioUrl(sessionId, type = "doctor") {
  return `${API_URL}/api/sessions/${sessionId}/audio?type=${type}`;
}

// baseCount: how many of the role's saved lines came from earlier recordings.
// The server keeps those and replaces only the lines of this recording.
export async function batchTranscribe(sessionId, audioBlob, type = "doctor", username = "User", role = "DOCTOR", baseCount = null, takeId = null) {
  const formData = new FormData();
  formData.append("session_id", sessionId);
  formData.append("audio", audioBlob, "recording.wav");
  formData.append("type", type);
  formData.append("username", username);
  formData.append("role", role);
  if (Number.isInteger(baseCount) && baseCount >= 0) formData.append("base_count", String(baseCount));
  if (takeId) formData.append("take", takeId);

  const response = await fetch(`${API_URL}/api/batch/transcribe`, {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || "Batch transcription failed");
  }

  return response.json();
}

export async function retranscribeStoredAudio(sessionId, type = "doctor", username = "User", role = "DOCTOR") {
  const formData = new FormData();
  formData.append("session_id", sessionId);
  formData.append("type", type);
  formData.append("username", username);
  formData.append("role", role);

  const response = await fetch(`${API_URL}/api/batch/retranscribe`, {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || `Re-transcription of stored audio failed (${response.status})`);
  }

  return response.json();
}

export async function getTemplate(templateId) {
  const response = await fetch(`${API_URL}/api/templates/${templateId}`);
  return response.json();
}

// Whether the consultation has a note, and whether a doctor signed it.
// Pass the session id so an older consultation finds its own note, not today's.
export async function getNoteStatus(uhid, templateId, sessionId = null) {
  const params = new URLSearchParams({ uhid, template_id: templateId });
  if (sessionId) params.set("session_id", sessionId);
  const response = await fetch(`${API_URL}/api/notes/status?${params}`);
  return response.json();
}

// Opened in a tab rather than fetched â€” the browser renders the PDF itself.
export function notePdfUrl(uhid, templateId, name, { age, sex, sessionId } = {}) {
  const params = new URLSearchParams({ uhid, template_id: templateId });
  if (sessionId) params.set("session_id", sessionId);
  if (name) params.set("name", name);
  if (age) params.set("age", age);
  if (sex) params.set("sex", sex);
  return `${API_URL}/api/notes/pdf?${params}`;
}

// Today's note as it stands â€” what the junior doctor captured. Blank when none.
export async function getCurrentNote(uhid, templateId, sessionId = null) {
  const params = new URLSearchParams({ uhid, template_id: templateId });
  if (sessionId) params.set("session_id", sessionId);
  const response = await fetch(`${API_URL}/api/notes/current?${params}`);
  return response.json();
}

export async function getNurseCaptured(uhid, templateId, sessionId = null) {
  const params = new URLSearchParams({ uhid, template_id: templateId });
  if (sessionId) params.set("session_id", sessionId);
  const response = await fetch(`${API_URL}/api/notes/nurse-captured?${params}`);
  return response.json();
}

export async function saveNoteDraft(
  sessionId,
  fieldValues,
  normalizedNotes = {},
  transcripts = {},
  translations = {},
  uhid = null,
  options = {}
) {
  const response = await fetch(`${API_URL}/api/notes/draft`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      field_values: fieldValues,
      uhid: uhid ?? null,
      role: options.role ?? null,
      edited_fields: options.editedFields ?? null,
      locked_fields: options.lockedFields ?? null,
      revert_field: options.revertField ?? null,
      junior_normalized_note: normalizedNotes.junior ?? null,
      senior_normalized_note: normalizedNotes.senior ?? null,
      nurse_transcript: transcripts.nurse ?? null,
      junior_transcript: transcripts.junior ?? null,
      senior_transcript: transcripts.senior ?? null,
      nurse_english_translation: translations.nurse ?? null,
      junior_english_translation: translations.junior ?? null,
      senior_english_translation: translations.senior ?? null,
    }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const err = new Error(error.detail || "Failed to save draft");
    err.status = response.status;
    throw err;
  }
  return response.json();
}

export async function triggerContinuousDraft(sessionId, role, transcriptLines = null) {
  const response = await fetch(`${API_URL}/api/notes/continuous-draft`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      role,
      transcript_lines: transcriptLines,
    }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || "Continuous draft failed");
  }
  return response.json();
}

export async function mapNoteSources(sessionId) {
  const response = await fetch(`${API_URL}/api/notes/map-sources`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || "Source mapping failed");
  }
  return response.json();
}

export async function searchFormulary(query, limit = 8) {
  const response = await fetch(
    `${API_URL}/api/notes/formulary/search?q=${encodeURIComponent(query)}&limit=${limit}`
  );
  if (!response.ok) return { results: [] };
  return response.json();
}

export async function translateTranscript(text) {
  const response = await fetch(`${API_URL}/api/sessions/translate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (!response.ok) {
    throw new Error("Failed to translate transcript");
  }
  return response.json();
}

export async function approveNote(sessionId, fieldValues, pin, uhid = null) {
  const response = await fetch(`${API_URL}/api/notes/approve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, field_values: fieldValues, pin, uhid: uhid ?? null }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const err = new Error(error.detail || "Approve failed");
    err.status = response.status;
    throw err;
  }
  return response.json();
}

// Re-sign: open a signed note for changes. Needs the signing PIN and a reason;
// the signed copy is kept on the server.
export async function reopenNote(sessionId, pin, reason) {
  const response = await fetch(`${API_URL}/api/notes/reopen`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, pin, reason }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const err = new Error(error.detail || "Could not reopen the note");
    err.status = response.status;
    throw err;
  }
  return response.json();
}

// Correction layer: what a clinician chose for an unclear term, for this visit.
// termId null + keep true keeps the words as said; both empty undoes the pick.
export async function pickTerm(sessionId, field, spanKey, termId = null, keep = false) {
  const response = await fetch(`${API_URL}/api/notes/term-pick`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, field, span_key: spanKey, term_id: termId, keep }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || "Could not save the term");
  }
  return response.json();
}

/** Pick which recording's value to keep for a field (choice = index), or type one (choice null). */
export async function pickConflict(sessionId, key, choice = null, value = null) {
  const response = await fetch(`${API_URL}/api/notes/conflict-pick`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, key, choice, value }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || "Could not save your choice");
  }
  return response.json();
}

/** Every take of a consultation for one role, with its transcript versions and audio files. */
export async function listTakes(sessionId, role) {
  const params = new URLSearchParams({ session_id: sessionId });
  if (role) params.set("role", role);
  const response = await fetch(`${API_URL}/api/recordings?${params}`);
  if (!response.ok) throw new Error("Could not load the recordings");
  return response.json();
}

export function takeAudioUrl(recordingId, n) {
  return `${API_URL}/api/recordings/${recordingId}/audio/${n}`;
}
