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
    const error = await response.json();
    throw new Error(error.detail || "Failed to update session");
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

export async function batchTranscribe(sessionId, audioBlob, type = "doctor", username = "User", role = "DOCTOR") {
  const formData = new FormData();
  formData.append("session_id", sessionId);
  formData.append("audio", audioBlob, "recording.wav");
  formData.append("type", type);
  formData.append("username", username);
  formData.append("role", role);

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

// `senior` is only passed by the senior doctor: the form as it is on screen and
// how many transcript lines earlier Generates already used.
// `pastedText` is a transcript the user pasted or edited instead of recording;
// the server then skips the session's own transcript and uses only this.
export async function generateNote(sessionId, onProgress, senior, pastedText, role) {
  const response = await fetch(`${API_URL}/api/notes/generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      ...(role && { role }),
      ...(senior && { field_values: senior.fieldValues, since: senior.since }),
      ...(pastedText && { transcript_text: pastedText }),
    }),
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || "Generation failed");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result = null;

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop();

    for (const line of lines) {
      if (!line.trim()) continue;
      const event = JSON.parse(line);

      onProgress?.(event);

      if (event.status === "error") {
        throw new Error(event.message);
      }
      if (event.step === "save" && event.status === "done") {
        result = event.result;
      }
    }
  }

  if (!result) {
    throw new Error("Note generation failed");
  }
  return result;
}

// Stage 1: Generate Medically Normalized Note from Doctor Transcript (token-optimized)
export async function generateNormalizedNote(sessionId, role, transcriptText = null) {
  const response = await fetch(`${API_URL}/api/notes/generate-normalized`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      role,
      ...(transcriptText && { transcript_text: transcriptText }),
    }),
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || "Failed to generate medically normalized note");
  }
  return response.json();
}

// Stage 2: Map Nurse vitals + Jr Note + Sr Note directly into Section 4 Form fields
export async function populateFormData(sessionId, seniorNote, juniorNote = null, currentValues = null) {
  const response = await fetch(`${API_URL}/api/notes/populate-form-data`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      senior_note: seniorNote,
      junior_note: juniorNote,
      current_values: currentValues,
    }),
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || "Failed to populate form data");
  }
  return response.json();
}

// Whether today's visit already has a note, and whether a doctor signed it.
export async function getNoteStatus(uhid, templateId) {
  const response = await fetch(
    `${API_URL}/api/notes/status?uhid=${encodeURIComponent(uhid)}&template_id=${encodeURIComponent(templateId)}`
  );
  return response.json();
}

// Opened in a tab rather than fetched â€” the browser renders the PDF itself.
export function notePdfUrl(uhid, templateId, name, { age, sex } = {}) {
  const params = new URLSearchParams({ uhid, template_id: templateId });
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

export async function getNurseCaptured(uhid, templateId) {
  const params = new URLSearchParams({ uhid, template_id: templateId });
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
    const error = await response.json();
    throw new Error(error.detail || "Failed to save draft");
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
    const error = await response.json();
    throw new Error(error.detail || "Approve failed");
  }
  return response.json();
}
