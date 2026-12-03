import { useState, useEffect, useRef, useCallback } from "react";
import {
  approveNote,
  createSession,
  getCurrentNote,
  getSession,
  getSessionTranscripts,
  getTemplate,
  mapNoteSources,
  notePdfUrl,
  saveNoteDraft,
  triggerContinuousDraft,
  updateSession,
} from "../api/client";
import PdfAssessmentForm from "../components/PdfAssessmentForm";
import TranscriptPanel from "../components/TranscriptPanel";
import PinDialog from "../components/PinDialog";
import ApprovedDialog from "../components/ApprovedDialog";
import Button from "../components/Button";

export default function ConsultationPage({
  sessionId: routeSessionId = null,
  initialTemplateId = "cardiology_initial_assessment",
  initialParams = {},
  onBackToDashboard,
  onSessionCreated,
}) {
  const [session, setSession] = useState(null);
  const [uhid, setUhid] = useState(initialParams.uhid || "");
  const [patientName, setPatientName] = useState(initialParams.patient_name || "");
  const [templateId, setTemplateId] = useState(initialParams.template_id || initialTemplateId);
  const [template, setTemplate] = useState(null);

  const [values, setValues] = useState({});
  const [jrValues, setJrValues] = useState({});
  const [diffs, setDiffs] = useState({});
  const [lockedFields, setLockedFields] = useState([]);
  const [sourceMap, setSourceMap] = useState({});
  const [ambiguities, setAmbiguities] = useState({});
  const [approvals, setApprovals] = useState({});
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
  const [error, setError] = useState(null);
  const [showPinDialog, setShowPinDialog] = useState(false);
  const [approvedInfo, setApprovedInfo] = useState(null);

  const valuesRef = useRef(values);
  valuesRef.current = values;
  const pendingEditsRef = useRef(new Set());
  const saveTimerRef = useRef(null);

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
          setDiffs(noteRes.diffs || {});
          setApprovals(noteRes.approvals || {});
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
        username: initialParams.username || "Dr. Sumathi S",
        role: initialParams.role || "SENIOR_DOCTOR",
        template_id: templateId,
        department: initialParams.department || "Cardiology",
        patient_name: patientName.trim() || null,
      });
      setSession(created);
      onSessionCreated?.(created.id);
      return created.id;
    } catch (e) {
      setError(e.message || "Failed to create consultation session");
      return null;
    }
  }, [session, uhid, patientName, templateId, initialParams, onSessionCreated]);

  const applyDraftResponse = useCallback((res) => {
    if (!res) return;
    if (res.field_values) setValues(res.field_values);
    if (res.jr_field_values) setJrValues(res.jr_field_values);
    if (res.locked_fields) setLockedFields(res.locked_fields);
    if (res.source_map) setSourceMap(res.source_map);
    if (res.ambiguities) setAmbiguities(res.ambiguities);
    if (res.diffs) setDiffs(res.diffs);
  }, []);

  const runContinuousDraft = useCallback(
    async (role, linesOverride = null) => {
      const sid = session?.id;
      if (!sid) return;
      const lines = linesOverride || segmentsRef.current[role] || [];
      if (!lines || lines.length === 0) return;

      setDraftStatus("Updating draft…");
      try {
        const res = await triggerContinuousDraft(sid, role, lines);
        applyDraftResponse(res);
        setDraftStatus("Draft synced");
      } catch (e) {
        console.warn("Continuous draft error:", e);
        setDraftStatus("Draft sync error");
      }
    },
    [session, applyDraftResponse]
  );

  // Continuous draft timer every 12 seconds while recording
  useEffect(() => {
    if (!activeRecordingRole || !session?.id) return;
    const interval = setInterval(() => {
      runContinuousDraft(activeRecordingRole);
    }, 12000);
    return () => clearInterval(interval);
  }, [activeRecordingRole, session, runContinuousDraft]);

  const handleRecordingStateChange = useCallback((role, isActive) => {
    setActiveRecordingRole((prev) => {
      if (isActive) return role;
      return prev === role ? null : prev;
    });
  }, []);

  const handleSegmentsChange = useCallback((role, nextSegments) => {
    setSegmentsByRole((prev) => ({ ...prev, [role]: nextSegments }));
  }, []);

  const handleStopComplete = useCallback(
    (role, finalSegments) => {
      runContinuousDraft(role, finalSegments);
    },
    [runContinuousDraft]
  );

  // Debounced auto-save for manual edits + lock protection
  const handleFieldChange = useCallback(
    (key, nextValue) => {
      const nextValues = { ...valuesRef.current, [key]: nextValue };
      setValues(nextValues);
      pendingEditsRef.current.add(key);
      setLockedFields((prev) => (prev.includes(key) ? prev : [...prev, key]));
      setDraftStatus("Saving edit…");

      clearTimeout(saveTimerRef.current);
      saveTimerRef.current = setTimeout(async () => {
        const sid = await ensureSession();
        if (!sid) {
          setDraftStatus("Enter UHID to save");
          return;
        }
        const edited = Array.from(pendingEditsRef.current);
        pendingEditsRef.current.clear();
        try {
          const res = await saveNoteDraft(sid, valuesRef.current, {}, {}, {}, uhid.trim() || null, {
            role: activeRecordingRole || "senior_doctor",
            editedFields: edited,
          });
          applyDraftResponse(res);
          setDraftStatus("Draft saved");
        } catch (e) {
          setDraftStatus("Save failed");
          setError(e.message);
        }
      }, 750);
    },
    [ensureSession, uhid, activeRecordingRole, applyDraftResponse]
  );

  const handleRevertField = useCallback(
    async (key) => {
      if (!session?.id) return;
      setDraftStatus("Reverting…");
      try {
        const res = await saveNoteDraft(session.id, valuesRef.current, {}, {}, {}, uhid.trim() || null, {
          revertField: key,
        });
        applyDraftResponse(res);
        setDraftStatus("Reverted to Jr.");
      } catch (e) {
        setError(e.message);
      }
    },
    [session, uhid, applyDraftResponse]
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
      const res = await approveNote(sid, valuesRef.current, pin, uhid.trim() || null);
      setApprovals(res.approvals || {});
      setShowPinDialog(false);
      setApprovedInfo({
        pdfUrl: notePdfUrl(uhid.trim(), templateId, patientName.trim()),
      });
    } catch (e) {
      setError(e.message || "Approval failed");
    }
  };

  const isReassessment = templateId === "neurology_reassessment_opd";
  const isApproved = Object.keys(approvals || {}).some((r) => r !== "NURSE");

  return (
    <div className="min-h-screen bg-gray-100 text-gray-900 flex flex-col">
      {/* Top Bar */}
      <header className="sticky top-0 z-30 border-b border-gray-200 bg-white px-4 py-2.5 shadow-2xs">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={onBackToDashboard}
              className="rounded-lg border border-gray-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-gray-700 hover:bg-gray-50"
            >
              ← Dashboard
            </button>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold border ${
                isReassessment
                  ? "bg-amber-50 text-amber-800 border-amber-200"
                  : "bg-indigo-50 text-indigo-800 border-indigo-200"
              }`}
            >
              {isReassessment ? "Reassessment" : "Initial Assessment"}
            </span>
            <span className="text-[11px] text-gray-500 font-medium">{draftStatus}</span>
          </div>

          <div className="flex items-center gap-2">
            {isApproved && uhid.trim() && (
              <a
                href={notePdfUrl(uhid.trim(), templateId, patientName.trim())}
                target="_blank"
                rel="noreferrer"
                className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-700 hover:bg-emerald-100"
              >
                Download PDF
              </a>
            )}
            <Button variant="primary" size="sm" onClick={() => setShowPinDialog(true)}>
              {isApproved ? "Re-Approve & Sign" : "Approve & Sign PDF"}
            </Button>
          </div>
        </div>
      </header>

      {error && (
        <div className="mx-auto mt-2 w-full max-w-[1600px] px-4">
          <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 flex justify-between">
            <span>{error}</span>
            <button type="button" onClick={() => setError(null)} className="font-bold">×</button>
          </div>
        </div>
      )}

      {/* Main Split Workspace: Left = A4 PDF Form, Right = 3 Verbatim Transcripts */}
      <main className="mx-auto w-full max-w-[1600px] flex-1 p-4 grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_410px] gap-4 items-start">
        {/* Left: Editable A4 PDF Layout */}
        <section className="min-w-0">
          <PdfAssessmentForm
            template={template}
            uhid={uhid}
            onUhidChange={setUhid}
            patientName={patientName}
            onPatientNameChange={setPatientName}
            values={values}
            jrValues={jrValues}
            diffs={diffs}
            lockedFields={lockedFields}
            sourceMap={sourceMap}
            ambiguities={ambiguities}
            onFieldChange={handleFieldChange}
            onRevertField={handleRevertField}
            onInspectField={handleInspectField}
            juniorDoctorName={juniorDoctor?.name}
          />
        </section>

        {/* Right: 3 Verbatim Transcript Panels */}
        <aside className="space-y-3 lg:sticky lg:top-16 lg:max-h-[calc(100vh-5rem)] lg:overflow-y-auto lg:pr-1">
          <div className="rounded-lg border border-gray-200 bg-white px-3 py-2 text-[11px] text-gray-600">
            <strong>Verbatim Transcripts</strong> — Place cursor on any field, vital, or Jr/Sr difference on the left to highlight its source here.
          </div>

          <TranscriptPanel
            role="nurse"
            title="1. Nurse Transcript"
            badgeColor="indigo"
            sessionId={session?.id}
            onEnsureSession={ensureSession}
            segments={segmentsByRole.nurse}
            onSegmentsChange={handleSegmentsChange}
            onRecordingStateChange={handleRecordingStateChange}
            onStopComplete={handleStopComplete}
            highlightedSegmentIds={highlightedSegmentIds}
            hasAudio={Boolean(session?.nurse_audio_path)}
          />

          <TranscriptPanel
            role="junior_doctor"
            title="2. Jr. Doctor Transcript"
            badgeColor="amber"
            sessionId={session?.id}
            onEnsureSession={ensureSession}
            segments={segmentsByRole.junior_doctor}
            onSegmentsChange={handleSegmentsChange}
            onRecordingStateChange={handleRecordingStateChange}
            onStopComplete={handleStopComplete}
            highlightedSegmentIds={highlightedSegmentIds}
            hasAudio={Boolean(session?.junior_audio_path)}
          />

          <TranscriptPanel
            role="senior_doctor"
            title="3. Sr. Doctor Transcript"
            badgeColor="emerald"
            sessionId={session?.id}
            onEnsureSession={ensureSession}
            segments={segmentsByRole.senior_doctor}
            onSegmentsChange={handleSegmentsChange}
            onRecordingStateChange={handleRecordingStateChange}
            onStopComplete={handleStopComplete}
            highlightedSegmentIds={highlightedSegmentIds}
            hasAudio={Boolean(session?.audio_path)}
          />
        </aside>
      </main>

      <PinDialog
        open={showPinDialog}
        busy={false}
        error={error}
        onSubmit={handleApprove}
        onCancel={() => setShowPinDialog(false)}
      />

      <ApprovedDialog
        open={Boolean(approvedInfo)}
        patientName={patientName}
        uhid={uhid}
        pdfUrl={approvedInfo?.pdfUrl}
        onGoBack={onBackToDashboard}
        onClose={() => setApprovedInfo(null)}
      />
    </div>
  );
}
