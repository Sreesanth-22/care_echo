import { useState, useEffect, useRef, useCallback, useMemo } from "react";
import {
  approveNote,
  reopenNote,
  createSession,
  getCurrentNote,
  getSession,
  getSessionTranscripts,
  getTemplate,
  mapNoteSources,
  notePdfUrl,
  pickTerm,
  pickConflict,
  saveNoteDraft,
  triggerContinuousDraft,
  updateSession,
} from "../api/client";
import PdfAssessmentForm from "../components/PdfAssessmentForm";
import { departmentForTemplate, isReassessmentTemplate } from "../config";
import TranscriptPanel from "../components/TranscriptPanel";
import PinDialog from "../components/PinDialog";
import ApprovedDialog from "../components/ApprovedDialog";
import { RoleBadge, Icon } from "../components/ui";
import { ROLES, ROLE_ORDER, statusTone } from "../components/roles";
import { computeReviewItems, focusReviewItem } from "../services/review";
import ConflictDialog from "../components/ConflictDialog";

// Draft updates are LLM calls (Groq on_demand allows ~7k input tokens/min), so run at
// most one every 60s while recording, and only when something new was said.
const DRAFT_INTERVAL_MS = 60000;
// After Stop no timer runs, so a draft call that fails (usually Groq's rate limit)
// is retried on its own, waiting longer each time, until every line is read.
const DRAFT_RETRY_DELAYS_MS = [10000, 20000, 40000, 60000, 60000];
// Pause between catch-up calls when the transcript is longer than one call can take.
const DRAFT_CATCH_UP_DELAY_MS = 5000;

export default function ConsultationPage({
  sessionId: routeSessionId = null,
  initialTemplateId = "neurology_initial_assessment",
  initialParams = {},
  onBackToDashboard,
  onSessionCreated,
}) {
  const [session, setSession] = useState(null);
  const [uhid, setUhid] = useState(initialParams.uhid || "");
  const [patientName, setPatientName] = useState(initialParams.patient_name || "");
  const [templateId, setTemplateId] = useState(initialParams.template_id || initialTemplateId);
  const [template, setTemplate] = useState(null);
  // The form's department decides the consultant and where "back" goes.
  const dept = departmentForTemplate(templateId);

  const [values, setValues] = useState({});
  const [jrValues, setJrValues] = useState({});
  const [diffs, setDiffs] = useState({});
  const [lockedFields, setLockedFields] = useState([]);
  const [sourceMap, setSourceMap] = useState({});
  const [ambiguities, setAmbiguities] = useState({});
  const [approvals, setApprovals] = useState({});
  const [noteStatus, setNoteStatus] = useState(null);
  const [juniorDoctor, setJuniorDoctor] = useState(null);

  // 3-role transcript segments (each segment has { segment_id, speaker, original, translated })
  const [segmentsByRole, setSegmentsByRole] = useState({
    nurse: [],
    junior_doctor: [],
    senior_doctor: [],
  });
  const segmentsRef = useRef(segmentsByRole);
  segmentsRef.current = segmentsByRole;

  const [activeRecordingRole, setActiveRecordingRole] = useState(null);
  const [highlightedSegmentIds, setHighlightedSegmentIds] = useState([]);
  const [draftStatus, setDraftStatus] = useState("Ready");
  // Transcript lines per role the draft has not read into the form yet (from the server).
  const [draftUnread, setDraftUnread] = useState({});
  const [termChips, setTermChips] = useState({});
  // Fields the recordings disagree on (open and resolved), and the one being picked.
  const [conflicts, setConflicts] = useState({});
  const [conflictKey, setConflictKey] = useState(null);
  const [conflictBusy, setConflictBusy] = useState(false);
  const [conflictError, setConflictError] = useState(null);
  const [error, setError] = useState(null);
  const [showPinDialog, setShowPinDialog] = useState(false);
  const [showReopenDialog, setShowReopenDialog] = useState(false);
  const [reopenBusy, setReopenBusy] = useState(false);
  const [reopenError, setReopenError] = useState(null);
  const [approvedInfo, setApprovedInfo] = useState(null);
  const [showDiffs, setShowDiffs] = useState(true);
  const [captureState, setCaptureState] = useState({});
  const [activeTab, setActiveTab] = useState(() => {
    const r = (initialParams.role || "").toLowerCase();
    if (r.includes("nurse")) return "nurse";
    if (r.includes("junior") || r === "jr_doctor") return "junior_doctor";
    if (r.includes("senior")) return "senior_doctor";
    return "nurse";
  });

  const valuesRef = useRef(values);
  valuesRef.current = values;
  const pendingEditsRef = useRef(new Set());
  const saveTimerRef = useRef(null);
  const savingEditsRef = useRef(new Set()); // edited keys whose save is still in flight
  const draftInFlightRef = useRef(false);
  const queuedDraftRef = useRef(null);
  const lastDraftSigRef = useRef({});
  const runDraftRef = useRef(null);
  const activeRecordingRoleRef = useRef(null);
  const draftRetryTimerRef = useRef(null);
  const draftRetryCountRef = useRef(0);
  const lastAutoFinishRef = useRef("");

  // Load template
  useEffect(() => {
    getTemplate(templateId).then(setTemplate).catch((e) => setError(e.message));
  }, [templateId]);

  // Load existing session + note + transcripts when opening /consultation/:sessionId
  useEffect(() => {
    if (!routeSessionId) return;
    let cancelled = false;
    (async () => {
      try {
        const s = await getSession(routeSessionId);
        if (cancelled) return;
        setSession(s);
        setUhid(s.uhid || "");
        setPatientName(s.patient_name || "");
        if (s.template_id) setTemplateId(s.template_id);

        const [noteRes, trRes] = await Promise.all([
          getCurrentNote(s.uhid, s.template_id, s.id).catch(() => null),
          getSessionTranscripts(s.id).catch(() => null),
        ]);
        if (cancelled) return;

        const existingFields = noteRes?.field_values || {};
        if (noteRes) {
          setValues(existingFields);
          setJrValues(noteRes.jr_field_values || {});
          setLockedFields(noteRes.locked_fields || []);
          setSourceMap(noteRes.source_map || {});
          setAmbiguities(noteRes.ambiguities || {});
          setTermChips(noteRes.term_chips || {});
          setConflicts(noteRes.conflicts || {});
          setDiffs(noteRes.diffs || {});
          setDraftUnread(noteRes.draft_unread || {});
          setApprovals(noteRes.approvals || {});
          setNoteStatus(noteRes.status || null);
          setJuniorDoctor(noteRes.junior_doctor || null);
        }

        if (trRes) {
          const withIds = (lines, role) =>
            (lines || []).map((l, idx) => ({
              segment_id: l.segment_id || `${role}_${idx}`,
              speaker: l.speaker || "",
              original: l.original || "",
              translated: l.translated || "",
            }));
          const loadedSegments = {
            nurse: withIds(trRes.nurse?.transcript_lines, "nurse"),
            junior_doctor: withIds(trRes.junior_doctor?.transcript_lines, "junior_doctor"),
            senior_doctor: withIds(trRes.senior_doctor?.transcript_lines, "senior_doctor"),
          };
          setSegmentsByRole(loadedSegments);

          const hasPopulatedFields = Object.entries(existingFields).some(
            ([k, v]) => !k.startsWith("__") && v !== null && v !== "" && !(Array.isArray(v) && v.length === 0)
          );

          // Backfill draft if this existing consultation has transcripts but no form values yet
          if (!hasPopulatedFields) {
            for (const roleKey of ["nurse", "junior_doctor", "senior_doctor"]) {
              if (loadedSegments[roleKey].length > 0 && !cancelled) {
                setDraftStatus("Generating draft from existing transcript…");
                try {
                  const res = await triggerContinuousDraft(s.id, roleKey, loadedSegments[roleKey]);
                  if (!cancelled) applyDraftResponse(res);
                } catch (err) {
                  console.warn(`Backfill draft failed (${roleKey}):`, err);
                }
              }
            }
            if (!cancelled) setDraftStatus("Draft synced");
          } else if (
            (Object.keys(noteRes?.source_map || {}).length === 0 ||
              (Object.keys(noteRes?.jr_field_values || {}).length === 0 &&
                loadedSegments.junior_doctor.length > 0)) &&
            (loadedSegments.nurse.length > 0 ||
              loadedSegments.junior_doctor.length > 0 ||
              loadedSegments.senior_doctor.length > 0)
          ) {
            // Existing saved consultation missing source_map or Jr. Doctor snapshot
            setDraftStatus("Mapping transcript sources & Jr/Sr diffs…");
            try {
              const mapRes = await mapNoteSources(s.id);
              if (!cancelled && mapRes) {
                if (mapRes.source_map) setSourceMap(mapRes.source_map);
                if (mapRes.jr_field_values) setJrValues(mapRes.jr_field_values);
                if (mapRes.diffs) setDiffs(mapRes.diffs);
              }
              if (!cancelled) setDraftStatus("Sources & diffs synced");
            } catch (err) {
              console.warn("Source/diff mapping failed:", err);
              if (!cancelled) setDraftStatus("Ready");
            }
          }
        }
      } catch (e) {
        if (!cancelled) setError(e.message || "Failed to load consultation");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [routeSessionId]);

  const ensureSession = useCallback(async () => {
    if (session?.id) return session.id;
    const cleanUhid = uhid.trim();
    if (!cleanUhid) return null;
    try {
      const created = await createSession({
        uhid: cleanUhid,
        username: initialParams.username || dept.consultant,
        role: initialParams.role || "SENIOR_DOCTOR",
        template_id: templateId,
        department: initialParams.department || template?.department || dept.name,
        patient_name: patientName.trim() || null,
      });
      setSession(created);
      onSessionCreated?.(created.id);
      return created.id;
    } catch (e) {
      setError(e.message || "Failed to create consultation session");
      return null;
    }
  }, [session, uhid, patientName, templateId, template, initialParams, onSessionCreated, dept]);

  const applyDraftResponse = useCallback((res) => {
    if (!res) return;
    if (res.field_values) {
      setValues((prev) => {
        const next = { ...res.field_values };
        // Keystrokes the server has not seen yet must survive a response computed before them.
        for (const k of [...pendingEditsRef.current, ...savingEditsRef.current]) {
          if (k in prev) next[k] = prev[k];
        }
        return next;
      });
    }
    if (res.jr_field_values) setJrValues(res.jr_field_values);
    if (res.locked_fields) setLockedFields(res.locked_fields);
    if (res.source_map) setSourceMap(res.source_map);
    if (res.ambiguities) setAmbiguities(res.ambiguities);
    if (res.diffs) setDiffs(res.diffs);
    if (res.term_chips) setTermChips(res.term_chips);
    if (res.conflicts) setConflicts(res.conflicts);
    if (res.draft_unread) setDraftUnread(res.draft_unread);
    if (res.draft_status === "signed") setNoteStatus("signed");
  }, []);

  /** Run the draft again for `role` later (one pending retry at a time). */
  const scheduleDraftRetry = useCallback((role, delayMs, opts = {}) => {
    clearTimeout(draftRetryTimerRef.current);
    draftRetryTimerRef.current = setTimeout(() => {
      draftRetryTimerRef.current = null;
      runDraftRef.current?.(role, null, { force: true, ...opts });
    }, delayMs);
  }, []);

  useEffect(() => () => clearTimeout(draftRetryTimerRef.current), []);

  const runContinuousDraft = useCallback(
    async (role, linesOverride = null, { force = false, fromServer = false } = {}) => {
      const sid = session?.id;
      if (!sid) return;
      // fromServer: let the backend use the transcript it saved (Finish draft on a
      // reopened visit), instead of the lines this screen holds.
      const lines = fromServer ? [] : linesOverride || segmentsRef.current[role] || [];
      if (!fromServer && lines.length === 0) return;

      // Nothing new since the last successful draft for this role: skip the LLM call.
      const last = lines[lines.length - 1] || {};
      const sig = `${lines.length}:${(last.translated || last.original || "").length}`;
      if (!force && lastDraftSigRef.current[role] === sig) return;

      // One draft at a time. A Stop (force) request waits its turn instead of being dropped.
      if (draftInFlightRef.current) {
        if (force) queuedDraftRef.current = { role, lines: fromServer ? null : lines, fromServer };
        return;
      }
      draftInFlightRef.current = true;
      setDraftStatus("Updating draft…");
      const opts = { fromServer };
      // While this role is recording the 60s timer keeps trying; after Stop nothing
      // would, so retry here until the draft has read every line.
      const retryUnlessRecording = (label) => {
        if (activeRecordingRoleRef.current === role) {
          setDraftStatus(`${label}, retrying…`);
          return;
        }
        const attempt = draftRetryCountRef.current;
        if (attempt >= DRAFT_RETRY_DELAYS_MS.length) {
          setDraftStatus("Draft unfinished. Press Finish draft.");
          return;
        }
        draftRetryCountRef.current = attempt + 1;
        const secs = Math.round(DRAFT_RETRY_DELAYS_MS[attempt] / 1000);
        setDraftStatus(`${label}, retrying in ${secs}s…`);
        scheduleDraftRetry(role, DRAFT_RETRY_DELAYS_MS[attempt], opts);
      };
      try {
        const res = await triggerContinuousDraft(sid, role, fromServer ? null : lines);
        applyDraftResponse(res);
        if (res?.draft_status === "incomplete") {
          // The server kept the draft and will re-read these lines; leave the
          // signature unset so the next attempt sends them again.
          retryUnlessRecording("Draft behind");
        } else if (res?.draft_behind) {
          // More unread lines than fit in one call: carry on after a short pause
          // (back-to-back calls are what trip Groq's per-minute limit).
          draftRetryCountRef.current = 0;
          setDraftStatus("Catching up on transcript…");
          scheduleDraftRetry(role, DRAFT_CATCH_UP_DELAY_MS, opts);
        } else {
          draftRetryCountRef.current = 0;
          if (!fromServer) lastDraftSigRef.current[role] = sig;
          setDraftStatus("Draft synced");
        }
      } catch (e) {
        console.warn("Continuous draft error:", e);
        retryUnlessRecording("Draft sync error");
      } finally {
        draftInFlightRef.current = false;
        const queued = queuedDraftRef.current;
        queuedDraftRef.current = null;
        if (queued) runDraftRef.current?.(queued.role, queued.lines, { force: true, fromServer: queued.fromServer });
      }
    },
    [session, applyDraftResponse, scheduleDraftRetry]
  );

  /** Finish draft: read the rest of every role's saved transcript into the form. */
  const finishDraft = useCallback(() => {
    const role = ROLE_ORDER.find((r) => (draftUnread[r] || 0) > 0);
    if (!role) return;
    clearTimeout(draftRetryTimerRef.current);
    draftRetryCountRef.current = 0;
    runContinuousDraft(role, null, { force: true, fromServer: true });
  }, [draftUnread, runContinuousDraft]);

  // When one role's draft finishes and another still has unread lines (Finish
  // draft on a visit with Jr. and Sr. recordings), carry on with the next role.
  useEffect(() => {
    if (activeRecordingRole || draftInFlightRef.current || draftRetryTimerRef.current) return;
    if (draftRetryCountRef.current >= DRAFT_RETRY_DELAYS_MS.length) return;
    if (draftStatus !== "Draft synced") return;
    const role = ROLE_ORDER.find((r) => (draftUnread[r] || 0) > 0);
    if (!role) return;
    // Never repeat a pass that left the same count behind (no endless loop).
    const key = `${role}:${draftUnread[role]}`;
    if (lastAutoFinishRef.current === key) return;
    lastAutoFinishRef.current = key;
    finishDraft();
  }, [draftUnread, draftStatus, activeRecordingRole, finishDraft]);

  useEffect(() => {
    runDraftRef.current = runContinuousDraft;
  }, [runContinuousDraft]);

  // Continuous draft timer while recording (see DRAFT_INTERVAL_MS)
  useEffect(() => {
    if (!activeRecordingRole || !session?.id) return;
    const interval = setInterval(() => {
      runContinuousDraft(activeRecordingRole);
    }, DRAFT_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [activeRecordingRole, session, runContinuousDraft]);

  const handleRecordingStateChange = useCallback((role, isActive) => {
    setActiveRecordingRole((prev) => {
      const next = isActive ? role : prev === role ? null : prev;
      activeRecordingRoleRef.current = next;
      return next;
    });
    if (isActive) {
      // A new recording takes over: drop any pending retry from an earlier Stop.
      clearTimeout(draftRetryTimerRef.current);
      draftRetryTimerRef.current = null;
      draftRetryCountRef.current = 0;
    }
  }, []);

  const handleSegmentsChange = useCallback((role, nextSegments) => {
    setSegmentsByRole((prev) => ({ ...prev, [role]: nextSegments }));
  }, []);

  const handleStopComplete = useCallback(
    (role, finalSegments) => {
      draftRetryCountRef.current = 0;
      runContinuousDraft(role, finalSegments, { force: true });
    },
    [runContinuousDraft]
  );

  // Debounced auto-save for manual edits + lock protection.
  // A failed save puts its fields back in the queue and retries with backoff,
  // so a network blip never silently drops what the doctor typed.
  const saveAttemptRef = useRef(0);
  const flushEditsRef = useRef(null);
  const identityTimerRef = useRef(null);
  const uhidRef = useRef(uhid);
  uhidRef.current = uhid;
  const patientNameRef = useRef(patientName);
  patientNameRef.current = patientName;
  const isSignedRef = useRef(false);
  isSignedRef.current = noteStatus === "signed";

  // The name is saved shortly after typing stops. The UHID is saved only when
  // the clinician finishes it (Enter or leaving the box): a UHID change moves the
  // visit, and can merge it into another note, so a half-typed UHID must never
  // reach the server.
  const flushIdentity = useCallback(async ({ uhid: withUhid = false } = {}) => {
    if (isSignedRef.current || !session?.id) return;
    const cleanUhid = uhidRef.current.trim();
    const cleanName = patientNameRef.current.trim();
    const body = {};
    if (withUhid && cleanUhid && cleanUhid !== (session.uhid || "")) body.uhid = cleanUhid;
    if (cleanName !== (session.patient_name || "")) body.patient_name = cleanName;
    if (Object.keys(body).length === 0) return;
    setDraftStatus(body.uhid ? "Moving visit to new UHID…" : "Saving patient info…");
    try {
      const updated = await updateSession(session.id, body);
      setSession((prev) => (prev ? { ...prev, ...updated } : prev));
      setDraftStatus("Draft saved");
    } catch (e) {
      if (body.uhid) setUhid(session.uhid || "");   // the visit stays where it was
      setError(e.message || "Could not save patient details");
      setDraftStatus("Save failed");
    }
  }, [session]);

  const handleUhidChange = useCallback((next) => {
    if (isSignedRef.current) return;
    setUhid(next);
  }, []);

  // Enter or leaving the UHID box.
  const handleUhidCommit = useCallback(() => {
    if (isSignedRef.current) return;
    const next = uhidRef.current.trim();
    if (!session?.id) {
      // No consultation yet: it is created with this UHID on the first save.
      if (next && pendingEditsRef.current.size > 0) flushEditsRef.current?.();
      return;
    }
    const current = session.uhid || "";
    if (next === current) return;
    if (!next) {
      setUhid(current);
      return;
    }
    const ok = window.confirm(
      `Move this visit from UHID ${current} to UHID ${next}?\n\n` +
        `If ${next} already has an open note for this form today, the two notes will be combined.`
    );
    if (!ok) {
      setUhid(current);
      return;
    }
    clearTimeout(identityTimerRef.current);
    flushIdentity({ uhid: true });
  }, [session, flushIdentity]);

  const handlePatientNameChange = useCallback(
    (next) => {
      if (isSignedRef.current) return;
      setPatientName(next);
      if (!session?.id) return;
      clearTimeout(identityTimerRef.current);
      identityTimerRef.current = setTimeout(() => flushIdentity(), 750);
    },
    [session, flushIdentity]
  );

  const flushEdits = useCallback(async () => {
    if (isSignedRef.current) {
      pendingEditsRef.current.clear();
      setDraftStatus("Signed (read-only)");
      return;
    }
    const sid = await ensureSession();
    if (!sid) {
      setDraftStatus("Enter UHID to save");
      return;
    }
    const edited = Array.from(pendingEditsRef.current);
    if (edited.length === 0) return;
    pendingEditsRef.current.clear();
    edited.forEach((k) => savingEditsRef.current.add(k));
    // Send only what was edited: the server owns every other field and may have
    // changed it (AI draft) since this form last synced.
    const patch = {};
    edited.forEach((k) => {
      patch[k] = valuesRef.current[k];
    });
    try {
      const res = await saveNoteDraft(sid, patch, {}, {}, {}, null, {
        role:
          activeRecordingRole ||
          (initialParams.role ? initialParams.role.toLowerCase() : "senior_doctor"),
        editedFields: edited,
      });
      saveAttemptRef.current = 0;
      applyDraftResponse(res);
      setDraftStatus(pendingEditsRef.current.size ? "Saving edit…" : "Draft saved");
    } catch (e) {
      const nonRetryable = e.status >= 400 && e.status < 500 && e.status !== 408 && e.status !== 429;
      if (nonRetryable) {
        saveAttemptRef.current = 0;
        clearTimeout(saveTimerRef.current);
        setError(e.message || "Could not save your edit");
        if (e.status === 409) {
          setNoteStatus("signed");
          setDraftStatus("Signed (read-only)");
        } else {
          setDraftStatus("Save failed");
        }
        return;
      }
      edited.forEach((k) => pendingEditsRef.current.add(k));
      saveAttemptRef.current += 1;
      if (saveAttemptRef.current === 1) setError(e.message || "Could not save your edit");
      const delay = Math.min(30000, 2000 * 2 ** (saveAttemptRef.current - 1));
      setDraftStatus("Unsaved changes, retrying…");
      clearTimeout(saveTimerRef.current);
      saveTimerRef.current = setTimeout(() => flushEditsRef.current?.(), delay);
    } finally {
      edited.forEach((k) => savingEditsRef.current.delete(k));
    }
  }, [ensureSession, activeRecordingRole, initialParams, applyDraftResponse]);
  flushEditsRef.current = flushEdits;

  const handleFieldChange = useCallback((key, nextValue) => {
    if (isSignedRef.current) return;
    const nextValues = { ...valuesRef.current, [key]: nextValue };
    setValues(nextValues);
    pendingEditsRef.current.add(key);
    setLockedFields((prev) => (prev.includes(key) ? prev : [...prev, key]));
    setDraftStatus(saveAttemptRef.current ? "Unsaved changes, retrying…" : "Saving edit…");

    clearTimeout(saveTimerRef.current);
    saveTimerRef.current = setTimeout(() => flushEditsRef.current?.(), 750);
  }, []);

  // Warn before closing the tab while an edit has not reached the server.
  useEffect(() => {
    const onBeforeUnload = (e) => {
      if (pendingEditsRef.current.size === 0 && savingEditsRef.current.size === 0) return;
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      clearTimeout(saveTimerRef.current);
      clearTimeout(identityTimerRef.current);
    };
  }, []);

  // Correction layer: a clinician's pick for an unclear term, saved for this visit.
  const handlePickTerm = useCallback(
    async (field, spanKey, termId, keep) => {
      if (isSignedRef.current || !session?.id) return;
      try {
        const res = await pickTerm(session.id, field, spanKey, termId, keep);
        setTermChips(res.term_chips || {});
      } catch (e) {
        setError(e.message);
      }
    },
    [session]
  );

  const handlePickConflict = useCallback(
    async (key, choice, typed) => {
      if (isSignedRef.current || !session?.id) return;
      setConflictBusy(true);
      setConflictError(null);
      try {
        const res = await pickConflict(session.id, key, choice, typed);
        applyDraftResponse(res);
        setConflictKey(null);
      } catch (e) {
        setConflictError(e.message);
      } finally {
        setConflictBusy(false);
      }
    },
    [session, applyDraftResponse]
  );

  const openConflictDialog = useCallback((key) => {
    setConflictError(null);
    setConflictKey(key);
  }, []);

  const handleRevertField = useCallback(
    async (key) => {
      if (isSignedRef.current || !session?.id) return;
      setDraftStatus("Reverting…");
      try {
        const res = await saveNoteDraft(session.id, {}, {}, {}, {}, null, {
          revertField: key,
        });
        applyDraftResponse(res);
        setDraftStatus("Reverted to Jr.");
      } catch (e) {
        setError(e.message);
      }
    },
    [session, applyDraftResponse]
  );

  // Cursor-to-transcript evidence mapping (works for vitals, notes, and diffs)
  const handleInspectField = useCallback(
    (key) => {
      const refs = sourceMap[key] || [];
      setHighlightedSegmentIds(refs.map((r) => r.segment_id).filter(Boolean));
    },
    [sourceMap]
  );

  const handleApprove = async (pin) => {
    setError(null);
    const sid = await ensureSession();
    if (!sid) {
      setError("UHID is required before approving.");
      return;
    }
    try {
      if (patientName.trim() && session?.patient_name !== patientName.trim()) {
        await updateSession(sid, { patient_name: patientName.trim() }).catch(() => {});
      }
      const res = await approveNote(sid, valuesRef.current, pin, null);
      setApprovals(res.approvals || {});
      setNoteStatus(res.status || "signed");
      setShowPinDialog(false);
      setApprovedInfo({
        pdfUrl: notePdfUrl(uhid.trim(), templateId, patientName.trim(), { sessionId: sid }),
      });
    } catch (e) {
      setError(e.message || "Approval failed");
    }
  };

  // Re-sign: reopen a signed note (PIN + reason). The signed copy stays on the
  // server; the note becomes "amended" and can be changed and signed again.
  const handleReopen = async (pin, reason) => {
    if (!session?.id) return;
    setReopenError(null);
    setReopenBusy(true);
    try {
      const res = await reopenNote(session.id, pin, reason);
      setNoteStatus(res.status || "amended");
      setShowReopenDialog(false);
      setDraftStatus("Reopened for changes");
    } catch (e) {
      setReopenError(e.message || "Could not reopen the note");
    } finally {
      setReopenBusy(false);
    }
  };

  const handleCaptureStateChange = useCallback((role, state) => {
    setCaptureState((prev) => {
      const old = prev[role] || {};
      if (old.isRecording === state.isRecording && old.isPaused === state.isPaused && old.isFinalizing === state.isFinalizing) {
        return prev;
      }
      return { ...prev, [role]: state };
    });
  }, []);

  // Explicit "show source" (click): highlight and switch to the role that said it.
  const handleShowSource = useCallback(
    (key) => {
      const ids = (sourceMap[key] || []).map((r) => r.segment_id).filter(Boolean);
      setHighlightedSegmentIds(ids);
      const idSet = new Set(ids);
      const owner = ROLE_ORDER.find((r) =>
        (segmentsRef.current[r] || []).some((seg, idx) => idSet.has(seg.segment_id || `${r}_${idx}`))
      );
      if (owner) setActiveTab(owner);
    },
    [sourceMap]
  );

  const reviewItems = useMemo(
    () => computeReviewItems({ template, values, ambiguities, lockedFields, termChips, conflicts }),
    [template, values, ambiguities, lockedFields, termChips, conflicts]
  );

  const isReassessment = isReassessmentTemplate(templateId);

  // Who is on this note, by role. Until login exists every recording is saved
  // under the consultant's name, so a Nurse / Jr. name that only repeats the
  // consultant is not shown; the department's configured staff name is used instead.
  const consultantName = template?.consultant || dept.consultant;
  // The session was saved under the consultant of its day, which may be an
  // earlier consultant's name: that name is not a Nurse / Jr. name either.
  const consultantNames = new Set([consultantName, session?.username].filter(Boolean).map((n) => n.trim()));
  const distinctName = (name) => (name && name.trim() && !consultantNames.has(name.trim()) ? name.trim() : "");
  const roleNames = {
    nurse: distinctName(approvals?.NURSE?.by) || dept.staff?.nurse || "",
    junior_doctor: distinctName(juniorDoctor?.name) || distinctName(approvals?.JUNIOR_DOCTOR?.by) || dept.staff?.junior_doctor || "",
    senior_doctor: approvals?.SENIOR_DOCTOR?.by || consultantName,
  };
  const isSigned = noteStatus === "signed";
  const isReopened = noteStatus === "amended";
  const isApproved = isSigned || (!isReopened && Object.keys(approvals || {}).some((r) => r !== "NURSE"));

  const recordingRole = ROLE_ORDER.find((r) => captureState[r]?.isRecording) || null;
  const finalizingRole = ROLE_ORDER.find((r) => captureState[r]?.isFinalizing) || null;
  const reviewCount = reviewItems.length;
  const diffCount = Object.keys(diffs || {}).length;
  const tone = statusTone(draftStatus);
  const unreadLines = ROLE_ORDER.reduce((n, r) => n + (draftUnread[r] || 0), 0);
  const draftBusy = /updating|catching up|retrying/i.test(draftStatus);
  const signBlockReason = recordingRole
    ? `Stop the ${ROLES[recordingRole].label.toLowerCase()} recording before signing.`
    : finalizingRole
    ? "Wait for the transcript to finish updating."
    : unreadLines > 0
    ? `${unreadLines} transcript ${unreadLines === 1 ? "line has" : "lines have"} not reached the form yet. Press Finish draft.`
    : reviewCount > 0
    ? `Review ${reviewCount} flagged ${reviewCount === 1 ? "item" : "items"} before signing.`
    : null;
  const pdfUrl = isApproved && uhid.trim() ? notePdfUrl(uhid.trim(), templateId, patientName.trim(), { sessionId: session?.id }) : null;

  const highlightSet = new Set(highlightedSegmentIds);
  const linkedCount = (role) =>
    (segmentsByRole[role] || []).filter((seg, idx) => highlightSet.has(seg.segment_id || `${role}_${idx}`)).length;

  const toneStyles = {
    ok: { color: "var(--success)", icon: <Icon.CheckCircle size={14} /> },
    busy: { color: "var(--primary)", icon: <Icon.Spinner size={13} /> },
    error: { color: "var(--danger)", icon: <Icon.Alert size={14} /> },
    warn: { color: "var(--warning)", icon: <Icon.Alert size={14} /> },
    idle: { color: "var(--text-secondary)", icon: <Icon.Clock size={14} /> },
  }[tone];

  const goToNextReview = () => {
    if (reviewItems.length === 0) return;
    focusReviewItem(reviewItems[0]);
    if (reviewItems[0].kind === "conflict") openConflictDialog(reviewItems[0].conflictKey);
  };

  const goToFirstDiff = () => {
    const key = Object.keys(diffs || {})[0];
    if (!key) return;
    if (!showDiffs) setShowDiffs(true);
    focusReviewItem({ fieldKey: key, kind: "field" });
  };

  return (
    <div className="flex min-h-screen flex-col bg-[var(--canvas)] text-[var(--text-primary)]">
      {/* ── Sticky patient header ─────────────────────────────── */}
      <header className="sticky top-0 z-30 border-b border-[var(--border-soft)] bg-white shadow-sm">
        <div className="mx-auto flex max-w-[1680px] flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5">
          <button
            type="button"
            onClick={() => onBackToDashboard?.(templateId)}
            aria-label="Back to dashboard"
            title="Back to dashboard"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-[var(--border-default)] bg-white text-[var(--text-secondary)] hover:bg-[var(--surface-soft)] hover:text-[var(--text-heading)]"
          >
            <Icon.ArrowLeft size={16} />
          </button>

          {/* Who */}
          <div className="flex min-w-0 flex-1 basis-[220px] items-center gap-3">
            <span className="hidden h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[var(--surface-soft)] text-[var(--primary)] sm:flex">
              <Icon.User size={17} />
            </span>
            <div className="min-w-0">
              <div className="flex min-w-0 items-center gap-2">
                <h1 className="truncate text-[16px] font-extrabold text-[var(--text-heading)]">
                  {patientName.trim() || (uhid.trim() ? "Unnamed patient" : "New consultation")}
                </h1>
                <span
                  className="shrink-0 rounded-full border px-2 py-0.5 text-[10.5px] font-bold"
                  style={
                    isReassessment
                      ? { background: "var(--role-junior-surface)", color: "var(--role-junior)", borderColor: "var(--role-junior-border)" }
                      : { background: "var(--surface-soft)", color: "var(--primary)", borderColor: "var(--border-default)" }
                  }
                >
                  {isReassessment ? "Reassessment" : "Initial assessment"}
                </span>
                {isApproved && (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-[var(--success-border)] bg-[var(--success-surface)] px-2 py-0.5 text-[10.5px] font-bold text-[var(--success)]">
                    <Icon.CheckCircle size={11} /> Signed
                  </span>
                )}
                {isReopened && (
                  <span
                    title="Reopened after signing. The signed copy is kept; sign again when the changes are done."
                    className="inline-flex shrink-0 items-center gap-1 rounded-full border border-[var(--warning-border)] bg-[var(--warning-surface-soft)] px-2 py-0.5 text-[10.5px] font-bold text-[var(--warning-dark)]"
                  >
                    Reopened · not re-signed
                  </span>
                )}
              </div>
              <div className="flex min-w-0 items-center gap-3 text-[12px] text-[var(--text-secondary)]">
                <span className="font-mono font-bold">{uhid.trim() || "UHID not entered"}</span>
                <span className="inline-flex items-center gap-1 font-semibold" style={{ color: toneStyles.color }} aria-live="polite">
                  {toneStyles.icon}
                  <span className="truncate">{draftStatus}</span>
                </span>
              </div>
            </div>
          </div>

          {/* Live state + review */}
          <div className="flex flex-wrap items-center gap-2">
            {recordingRole && (
              <button
                type="button"
                onClick={() => setActiveTab(recordingRole)}
                className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[12px] font-bold"
                style={{
                  background: captureState[recordingRole]?.isPaused ? "var(--canvas)" : "var(--recording-surface)",
                  color: captureState[recordingRole]?.isPaused ? "var(--text-secondary)" : "var(--recording)",
                }}
              >
                <span
                  className={`h-2 w-2 rounded-full ${captureState[recordingRole]?.isPaused ? "" : "rec-pulse"}`}
                  style={{ background: captureState[recordingRole]?.isPaused ? "var(--text-tertiary)" : "var(--recording)" }}
                />
                {captureState[recordingRole]?.isPaused ? "Paused" : "Recording"} · {ROLES[recordingRole].label}
              </button>
            )}

            {reviewCount > 0 ? (
              <button
                type="button"
                onClick={goToNextReview}
                title="Jump to the next item that needs review"
                className="inline-flex items-center gap-1.5 rounded-full bg-[var(--warning-border-strong)] px-3 py-1 text-[12px] font-extrabold text-[var(--warning-dark)] hover:brightness-95"
              >
                <Icon.Alert size={13} />
                {reviewCount} to review
                <Icon.ArrowDown size={12} />
              </button>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--success-surface)] px-3 py-1 text-[12px] font-bold text-[var(--success)]">
                <Icon.Check size={13} /> Nothing to review
              </span>
            )}

            {unreadLines > 0 && !recordingRole && !finalizingRole && !isApproved && (
              <button
                type="button"
                onClick={finishDraft}
                disabled={draftBusy}
                title="The end of the recording has not been read into the form yet. Read it now."
                className="inline-flex items-center gap-1.5 rounded-full bg-[var(--warning-border-strong)] px-3 py-1 text-[12px] font-extrabold text-[var(--warning-dark)] hover:brightness-95 disabled:opacity-60"
              >
                {draftBusy ? <Icon.Spinner size={13} /> : <Icon.Refresh size={13} />}
                Finish draft · {unreadLines} {unreadLines === 1 ? "line" : "lines"} left
              </button>
            )}

            {diffCount > 0 && (
              <button
                type="button"
                onClick={goToFirstDiff}
                className="inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[12px] font-bold text-white hover:brightness-110"
                style={{ background: "var(--role-senior)" }}
                title="Fields the Sr. Doctor changed from the Jr. Doctor's version"
              >
                {diffCount} Sr {diffCount === 1 ? "change" : "changes"}
              </button>
            )}
          </div>

          {/* Actions */}
          <div className="flex items-center gap-2">
            {pdfUrl && (
              <a
                href={pdfUrl}
                target="_blank"
                rel="noreferrer"
                className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-[var(--border-default)] bg-white px-3 text-[13px] font-bold text-[var(--danger)] hover:bg-[var(--surface-soft)]"
              >
                <Icon.Pdf size={15} /> PDF
              </a>
            )}
            {isSigned && (
              <button
                type="button"
                onClick={() => {
                  setReopenError(null);
                  setShowReopenDialog(true);
                }}
                title="Open this signed note for changes. The signed copy is kept, and the note must be signed again."
                className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-[var(--border-default)] bg-white px-4 text-[13.5px] font-bold text-[var(--text-heading)] hover:bg-[var(--surface-soft)]"
              >
                <Icon.Pen size={14} />
                Reopen to edit
              </button>
            )}
            {!isSigned && (
              <span title={signBlockReason || undefined}>
                <button
                  type="button"
                  onClick={() => (signBlockReason ? reviewCount > 0 && goToNextReview() : setShowPinDialog(true))}
                  aria-disabled={Boolean(signBlockReason)}
                  className={`inline-flex h-9 items-center gap-1.5 rounded-lg px-4 text-[13.5px] font-bold transition-colors ${
                    signBlockReason
                      ? "cursor-not-allowed bg-[var(--border-soft)] text-[var(--text-tertiary)]"
                      : "bg-[var(--primary)] text-white hover:bg-[var(--primary-dark)]"
                  }`}
                >
                  <Icon.Pen size={14} />
                  {isReopened ? "Re-sign note" : <>Approve &amp; sign</>}
                </button>
              </span>
            )}
          </div>
        </div>

        {signBlockReason && reviewCount > 0 && (
          <div className="border-t border-[var(--warning-border)] bg-[var(--warning-surface-soft)]">
            <div className="mx-auto flex max-w-[1680px] items-center justify-between gap-3 px-4 py-1.5 text-[12px] font-semibold text-[var(--warning-dark)]">
              <span>
                Signing is locked until every flagged item is confirmed or corrected. Next:{" "}
                <span className="font-bold">
                  {reviewItems[0].kind === "med_row"
                    ? `Medication row ${reviewItems[0].rowIndex + 1}`
                    : reviewItems[0].kind === "medications"
                    ? "Medications"
                    : reviewItems[0].label || reviewItems[0].fieldKey}
                </span>
              </span>
              <button type="button" onClick={goToNextReview} className="shrink-0 font-bold underline hover:no-underline">
                Go to it
              </button>
            </div>
          </div>
        )}
      </header>

      {error && (
        <div className="mx-auto mt-3 w-full max-w-[1680px] px-4">
          <div
            role="alert"
            className="flex items-start justify-between gap-3 rounded-lg border border-[var(--danger-border)] bg-[var(--danger-surface)] px-3 py-2 text-[13px] font-semibold text-[var(--danger)]"
          >
            <span className="flex items-start gap-2">
              <Icon.Alert size={15} className="mt-0.5 shrink-0" />
              {error}
            </span>
            <button type="button" onClick={() => setError(null)} aria-label="Dismiss error" className="rounded p-0.5 hover:bg-white">
              <Icon.X size={14} />
            </button>
          </div>
        </div>
      )}

      {/* ── Workspace: form left, capture right ───────────────── */}
      <main className="mx-auto grid w-full max-w-[1680px] flex-1 grid-cols-1 items-start gap-4 p-4 lg:grid-cols-[minmax(0,1fr)_420px]">
        <section className="min-w-0">
          <PdfAssessmentForm
            template={template}
            uhid={uhid}
            onUhidChange={handleUhidChange}
            onUhidCommit={handleUhidCommit}
            patientName={patientName}
            onPatientNameChange={handlePatientNameChange}
            values={values}
            jrValues={jrValues}
            diffs={diffs}
            lockedFields={lockedFields}
            sourceMap={sourceMap}
            ambiguities={ambiguities}
            termChips={termChips}
            onPickTerm={handlePickTerm}
            conflicts={conflicts}
            onOpenConflict={openConflictDialog}
            onFieldChange={handleFieldChange}
            onRevertField={handleRevertField}
            onInspectField={handleInspectField}
            onShowSource={handleShowSource}
            roleNames={roleNames}
            showDiffs={showDiffs}
            onShowDiffsChange={setShowDiffs}
            readOnly={isSigned}
          />
        </section>

        <aside
          className={`order-first flex h-[480px] flex-col overflow-hidden rounded-xl border border-[var(--border-soft)] bg-white shadow-sm lg:order-none lg:sticky ${
            signBlockReason && reviewCount > 0 ? "lg:top-[104px] lg:h-[calc(100vh-120px)]" : "lg:top-[76px] lg:h-[calc(100vh-92px)]"
          }`}
        >
          {/* Role tabs */}
          <div role="tablist" aria-label="Recording role" className="grid grid-cols-3 border-b border-[var(--border-soft)] bg-[var(--canvas)] p-1.5 gap-1">
            {ROLE_ORDER.map((r) => {
              const meta = ROLES[r];
              const selected = activeTab === r;
              const cs = captureState[r] || {};
              const lines = (segmentsByRole[r] || []).filter((s) => (s.original || "").trim()).length;
              const linked = linkedCount(r);
              return (
                <button
                  key={r}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  onClick={() => setActiveTab(r)}
                  className={`relative flex flex-col items-center gap-0.5 rounded-lg px-1 py-1.5 transition-colors ${
                    selected ? "bg-white shadow-sm" : "hover:bg-white/60"
                  }`}
                  style={selected ? { boxShadow: `inset 0 -3px 0 ${meta.color}, var(--shadow-resting)` } : undefined}
                >
                  <span className="flex items-center gap-1.5">
                    <RoleBadge role={r} />
                    <span className={`text-[12.5px] font-bold ${selected ? "text-[var(--text-heading)]" : "text-[var(--text-secondary)]"}`}>
                      {meta.label}
                    </span>
                  </span>
                  <span className="flex items-center gap-1 text-[10.5px] font-semibold text-[var(--text-tertiary)]">
                    {cs.isRecording ? (
                      <span className="inline-flex items-center gap-1" style={{ color: cs.isPaused ? "var(--text-secondary)" : "var(--recording)" }}>
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${cs.isPaused ? "" : "rec-pulse"}`}
                          style={{ background: cs.isPaused ? "var(--text-tertiary)" : "var(--recording)" }}
                        />
                        {cs.isPaused ? "Paused" : "Live"}
                      </span>
                    ) : cs.isFinalizing ? (
                      <span className="text-[var(--primary)]">Syncing…</span>
                    ) : (
                      <span>{lines ? `${lines} lines` : "Not recorded"}</span>
                    )}
                    {linked > 0 && (
                      <span className="inline-flex items-center gap-0.5 text-[var(--source-highlight-border)]">
                        · <Icon.Link size={9} />
                        {linked}
                      </span>
                    )}
                  </span>
                </button>
              );
            })}
          </div>

          {ROLE_ORDER.map((r) => (
            <TranscriptPanel
              key={r}
              role={r}
              active={activeTab === r}
              sessionId={session?.id}
              onEnsureSession={ensureSession}
              canRecord={Boolean(session?.id || uhid.trim()) && !isSigned}
              readOnly={isSigned}
              blockedBy={recordingRole && recordingRole !== r ? recordingRole : null}
              segments={segmentsByRole[r]}
              onSegmentsChange={handleSegmentsChange}
              onRecordingStateChange={handleRecordingStateChange}
              onCaptureStateChange={handleCaptureStateChange}
              onStopComplete={handleStopComplete}
              highlightedSegmentIds={highlightedSegmentIds}
              hasAudio={Boolean(
                r === "nurse" ? session?.nurse_audio_path : r === "junior_doctor" ? session?.junior_audio_path : session?.audio_path
              )}
            />
          ))}
        </aside>
      </main>

      <ConflictDialog
        open={Boolean(conflictKey && conflicts[conflictKey])}
        conflictKey={conflictKey}
        conflict={conflictKey ? conflicts[conflictKey] : null}
        label={
          (template?.sections || [])
            .flatMap((sec) => sec.fields || [])
            .find((f) => f.key === (conflicts[conflictKey]?.field || conflictKey))?.label || "Field"
        }
        busy={conflictBusy}
        error={conflictError}
        readOnly={isSigned}
        onPick={handlePickConflict}
        onCancel={() => setConflictKey(null)}
      />
      <PinDialog
        open={showPinDialog}
        busy={false}
        error={error}
        onSubmit={handleApprove}
        onCancel={() => setShowPinDialog(false)}
        {...(isReopened
          ? { title: "Re-sign this note", submitLabel: "Re-sign", message: "Enter your 4-digit PIN to sign the changed note. Both signed copies are kept." }
          : {})}
      />

      <PinDialog
        open={showReopenDialog}
        busy={reopenBusy}
        error={reopenError}
        onSubmit={handleReopen}
        onCancel={() => setShowReopenDialog(false)}
        askReason
        title="Reopen signed note"
        message="The signed copy is kept. After your changes, the note must be signed again."
        submitLabel="Reopen"
        busyLabel="Reopening…"
      />

      <ApprovedDialog
        open={Boolean(approvedInfo)}
        patientName={patientName}
        uhid={uhid}
        pdfUrl={approvedInfo?.pdfUrl}
        onGoBack={() => onBackToDashboard?.(templateId)}
        onClose={() => setApprovedInfo(null)}
      />
    </div>
  );
}
