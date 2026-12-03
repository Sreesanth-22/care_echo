import { useState, useEffect } from "react";
import { listSessions, getNoteStatus, notePdfUrl, sessionAudioUrl } from "../api/client";
import Button from "../components/Button";

export default function DashboardPage({ onAddPatient, onOpenSession }) {
  const [sessions, setSessions] = useState([]);
  const [statuses, setStatuses] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [playingAudio, setPlayingAudio] = useState(null);

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listSessions();
      setSessions(data || []);

      // Fetch note status for each unique (uhid, template_id)
      const pairs = (data || []).map((s) => ({ uhid: s.uhid, template_id: s.template_id }));
      const statusMap = {};
      await Promise.all(
        pairs.map(async ({ uhid, template_id }) => {
          const key = `${uhid}_${template_id}`;
          if (!statusMap[key]) {
            try {
              const res = await getNoteStatus(uhid, template_id);
              statusMap[key] = res;
            } catch {
              statusMap[key] = { exists: false, approved: false, nurse_done: false };
            }
          }
        })
      );
      setStatuses(statusMap);
    } catch (e) {
      setError(e.message || "Failed to load consultations");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const filteredSessions = sessions.filter((s) => {
    const q = search.toLowerCase();
    return (
      !search ||
      s.uhid.toLowerCase().includes(q) ||
      (s.patient_name && s.patient_name.toLowerCase().includes(q)) ||
      (s.department && s.department.toLowerCase().includes(q)) ||
      (s.username && s.username.toLowerCase().includes(q))
    );
  });

  const totalSessions = sessions.length;
  const withAudio = sessions.filter((s) => s.audio_path || s.nurse_audio_path).length;
  const approvedCount = Object.values(statuses).filter((st) => st.approved).length;

  return (
    <div className="min-h-screen bg-gray-50 text-gray-800">
      {/* Top Navigation */}
      <header className="border-b border-gray-200 bg-white shadow-xs sticky top-0 z-30">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-white font-bold shadow-sm text-sm">
              CE
            </div>
            <div>
              <h1 className="text-sm font-bold text-gray-900 leading-tight">
                Care Echo — Ambient Clinical Scribe
              </h1>
              <p className="text-[11px] text-gray-500">KG Hospital, Coimbatore • Outpatient Department (OPD)</p>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => onAddPatient("cardiology_initial_assessment")}
              className="flex items-center gap-1.5 shadow-sm font-semibold border border-indigo-200 text-indigo-700 bg-indigo-50 hover:bg-indigo-100"
            >
              <svg width="15" height="15" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 4v16m8-8H4" />
              </svg>
              Add Initial Assessment
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => onAddPatient("neurology_reassessment_opd")}
              className="flex items-center gap-1.5 shadow-sm font-semibold"
            >
              <svg width="15" height="15" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 4v16m8-8H4" />
              </svg>
              Add Reassessment
            </Button>
          </div>
        </div>
      </header>

      {/* Main Content Area */}
      <main className="mx-auto max-w-7xl px-6 py-6 space-y-5">
        {/* KPI Summary Cards */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-xs">
            <span className="text-[11px] font-semibold text-gray-500 uppercase tracking-wider">Total Consultations</span>
            <div className="mt-1.5 flex items-baseline justify-between">
              <span className="text-2xl font-bold text-gray-900">{totalSessions}</span>
              <span className="text-xs text-indigo-600 font-medium bg-indigo-50 px-2 py-0.5 rounded-full">Active Visits</span>
            </div>
          </div>

          <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-xs">
            <span className="text-[11px] font-semibold text-gray-500 uppercase tracking-wider">Audio Encounters</span>
            <div className="mt-1.5 flex items-baseline justify-between">
              <span className="text-2xl font-bold text-gray-900">{withAudio}</span>
              <span className="text-xs text-emerald-600 font-medium bg-emerald-50 px-2 py-0.5 rounded-full">Archived</span>
            </div>
          </div>

          <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-xs">
            <span className="text-[11px] font-semibold text-gray-500 uppercase tracking-wider">Finalized Clinical Notes</span>
            <div className="mt-1.5 flex items-baseline justify-between">
              <span className="text-2xl font-bold text-gray-900">{approvedCount}</span>
              <span className="text-xs text-blue-600 font-medium bg-blue-50 px-2 py-0.5 rounded-full">Signed & Certified</span>
            </div>
          </div>
        </div>

        {/* Dashboard Table Card */}
        <div className="rounded-xl border border-gray-200 bg-white shadow-xs overflow-hidden">
          {/* Table Header and Search */}
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-gray-200 px-5 py-3.5 bg-gray-50/60">
            <div>
              <h2 className="text-sm font-bold text-gray-900">Patient Consultations</h2>
              <p className="text-[11px] text-gray-500">Clinical notes, audio encounters, and signed reports</p>
            </div>

            <div className="flex items-center gap-2.5">
              <div className="relative">
                <input
                  type="text"
                  placeholder="Search by UHID, patient name, department..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-72 rounded-lg border border-gray-300 bg-white py-1.5 pl-8 pr-3 text-xs focus:border-indigo-500 focus:outline-none"
                />
                <svg
                  className="absolute left-2.5 top-2 h-3.5 w-3.5 text-gray-400"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth="2"
                >
                  <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                </svg>
              </div>

              <button
                onClick={loadData}
                disabled={loading}
                title="Refresh table"
                className="rounded-lg border border-gray-300 p-1.5 text-gray-600 hover:bg-gray-100 transition shadow-2xs"
              >
                <svg width="15" height="15" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
                </svg>
              </button>
            </div>
          </div>

          {error && <div className="p-4 bg-red-50 text-xs text-red-700">{error}</div>}

          {/* Table */}
          {loading ? (
            <div className="flex h-48 items-center justify-center text-sm text-gray-400">
              Loading consultations…
            </div>
          ) : filteredSessions.length === 0 ? (
            <div className="flex h-64 flex-col items-center justify-center p-6 text-center text-gray-400">
              <div className="rounded-full bg-gray-100 p-3 mb-2">
                <svg width="24" height="24" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
              </div>
              <p className="text-sm font-medium text-gray-600">No patient records found</p>
              <p className="text-xs text-gray-400 mt-1">Click "+ Add Patient" above to start a new consultation.</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-gray-200 bg-gray-50/80 text-gray-600 font-semibold uppercase tracking-wider">
                  <tr>
                    <th className="py-3 px-4">Patient (UHID)</th>
                    <th className="py-3 px-4">Specialty & Protocol</th>
                    <th className="py-3 px-4">Encounter Date</th>
                    <th className="py-3 px-4">Audio Encounters</th>
                    <th className="py-3 px-4">Clinical Status</th>
                    <th className="py-3 px-4 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {filteredSessions.map((session) => {
                    const st = statuses[`${session.uhid}_${session.template_id}`] || {};
                    const hasDocAudio = Boolean(session.audio_path);
                    const hasNurseAudio = Boolean(session.nurse_audio_path);
                    const pdfLink = notePdfUrl(session.uhid, session.template_id, session.patient_name);
                    const protocolLabel =
                      session.template_id === "neurology_reassessment_opd"
                        ? "Reassessment OPD"
                        : "Initial Assessment";
                    const dateStr = session.created_at
                      ? new Date(session.created_at).toLocaleString([], {
                          month: "short",
                          day: "numeric",
                          hour: "2-digit",
                          minute: "2-digit",
                        })
                      : "—";

                    return (
                      <tr key={session.id} className="hover:bg-gray-50/70 transition">
                        {/* UHID & Patient Name */}
                        <td className="py-3 px-4">
                          <div className="font-bold text-gray-900 font-mono">{session.uhid}</div>
                          <div className="text-gray-600 font-medium">
                            {session.patient_name || "—"}
                          </div>
                        </td>

                        {/* Department & Protocol */}
                        <td className="py-3 px-4">
                          <div className="font-semibold text-gray-800">{session.department || "Cardiology"}</div>
                          <span
                            className={`mt-1 inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                              session.template_id === "neurology_reassessment_opd"
                                ? "bg-amber-50 text-amber-700 border border-amber-200"
                                : "bg-indigo-50 text-indigo-700 border border-indigo-200"
                            }`}
                          >
                            {protocolLabel}
                          </span>
                        </td>

                        {/* Date */}
                        <td className="py-3 px-4 whitespace-nowrap text-gray-600 font-medium">
                          {dateStr}
                        </td>

                        {/* Audio Recordings */}
                        <td className="py-3 px-4">
                          <div className="flex flex-col gap-1.5">
                            {hasDocAudio ? (
                              <div className="flex items-center gap-1.5">
                                <span className="inline-block h-2 w-2 rounded-full bg-emerald-500" />
                                <span className="text-[11px] font-semibold text-gray-700">Doctor:</span>
                                <audio
                                  controls
                                  preload="none"
                                  src={sessionAudioUrl(session.id, "doctor")}
                                  className="h-6 w-36"
                                />
                              </div>
                            ) : null}

                            {hasNurseAudio ? (
                              <div className="flex items-center gap-1.5">
                                <span className="inline-block h-2 w-2 rounded-full bg-indigo-500" />
                                <span className="text-[11px] font-semibold text-gray-700">Nurse:</span>
                                <audio
                                  controls
                                  preload="none"
                                  src={sessionAudioUrl(session.id, "nurse")}
                                  className="h-6 w-36"
                                />
                              </div>
                            ) : null}

                            {!hasDocAudio && !hasNurseAudio && (
                              <span className="text-[11px] text-gray-400">No audio</span>
                            )}
                          </div>
                        </td>

                        {/* Note & PDF Status */}
                        <td className="py-3 px-4">
                          <div className="flex flex-col gap-1 items-start">
                            {st.approved ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
                                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                                Signed & Certified
                              </span>
                            ) : st.exists ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 border border-amber-200 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                                Draft Saved
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-medium text-gray-600">
                                Pending Doctor Note
                              </span>
                            )}

                            {st.nurse_done && (
                              <span className="text-[10px] text-indigo-700 font-medium">
                                ✓ Nurse Vitals Logged
                              </span>
                            )}
                          </div>
                        </td>

                        {/* Actions */}
                        <td className="py-3 px-4 text-right whitespace-nowrap">
                          <div className="flex items-center justify-end gap-2">
                            {st.exists && (
                              <a
                                href={pdfLink}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1 rounded-lg border border-gray-300 bg-white px-2.5 py-1 text-xs font-semibold text-gray-700 shadow-2xs hover:bg-gray-50 transition"
                                title="View signed clinical report PDF"
                              >
                                <svg width="13" height="13" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                                  <path strokeLinecap="round" strokeLinejoin="round" d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                                  <path strokeLinecap="round" strokeLinejoin="round" d="M14 2v6h6M9 15h6M9 11h3" />
                                </svg>
                                PDF
                              </a>
                            )}

                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() => onOpenSession(session)}
                            >
                              Open Record
                            </Button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
