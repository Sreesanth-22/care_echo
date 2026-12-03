import { useState, useEffect, useCallback } from "react";
import DashboardPage from "./pages/DashboardPage";
import ConsultationPage from "./pages/ConsultationPage";

function parseRoute() {
  const path = window.location.pathname || "/";
  const params = new URLSearchParams(window.location.search);

  // EMR deep-link support on /?uhid=...&template=...
  const emrUhid = params.get("uhid");
  const emrTemplate = params.get("template");
  if (path === "/" && emrUhid && emrTemplate) {
    return {
      page: "consultation",
      sessionId: null,
      templateId: emrTemplate,
      initialParams: {
        uhid: emrUhid,
        template_id: emrTemplate,
        username: params.get("username") || "Dr. Sumathi S",
        role: params.get("role") || "SENIOR_DOCTOR",
        department: params.get("dept") || "Cardiology",
        patient_name: params.get("name") || "",
      },
    };
  }

  if (path.startsWith("/consultation/")) {
    const seg = path.replace("/consultation/", "").split("/")[0];
    if (seg === "new" || !seg) {
      return {
        page: "consultation",
        sessionId: null,
        templateId: params.get("template") || "cardiology_initial_assessment",
        initialParams: {
          uhid: params.get("uhid") || "",
          patient_name: params.get("name") || "",
          template_id: params.get("template") || "cardiology_initial_assessment",
        },
      };
    }
    return {
      page: "consultation",
      sessionId: seg,
      templateId: params.get("template") || "cardiology_initial_assessment",
      initialParams: {},
    };
  }

  return { page: "dashboard" };
}

export default function App() {
  const [route, setRoute] = useState(parseRoute);

  useEffect(() => {
    const onPop = () => setRoute(parseRoute());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const navigate = useCallback((url) => {
    window.history.pushState({}, "", url);
    setRoute(parseRoute());
  }, []);

  const handleAddPatient = (templateId = "cardiology_initial_assessment") => {
    navigate(`/consultation/new?template=${encodeURIComponent(templateId)}`);
  };

  const handleOpenSession = (session) => {
    navigate(`/consultation/${encodeURIComponent(session.id)}`);
  };

  const handleBackToDashboard = () => {
    navigate("/");
  };

  const handleSessionCreated = useCallback((newSessionId) => {
    window.history.replaceState({}, "", `/consultation/${encodeURIComponent(newSessionId)}`);
  }, []);

  if (route.page === "consultation") {
    return (
      <ConsultationPage
        sessionId={route.sessionId}
        initialTemplateId={route.templateId}
        initialParams={route.initialParams}
        onBackToDashboard={handleBackToDashboard}
        onSessionCreated={handleSessionCreated}
      />
    );
  }

  return (
    <DashboardPage
      onAddPatient={handleAddPatient}
      onOpenSession={handleOpenSession}
    />
  );
}
