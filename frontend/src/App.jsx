import { useState, useEffect, useCallback } from "react";
import DashboardPage from "./pages/DashboardPage";
import ConsultationPage from "./pages/ConsultationPage";
import DepartmentsPage from "./pages/DepartmentsPage";
import { departmentById, departmentForTemplate } from "./config";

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
        username: params.get("username") || departmentForTemplate(emrTemplate).consultant,
        role: params.get("role") || "SENIOR_DOCTOR",
        department: params.get("dept") || departmentForTemplate(emrTemplate).name,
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
        templateId: params.get("template") || "neurology_initial_assessment",
        initialParams: {
          uhid: params.get("uhid") || "",
          patient_name: params.get("name") || "",
          template_id: params.get("template") || "neurology_initial_assessment",
        },
      };
    }
    return {
      page: "consultation",
      sessionId: seg,
      templateId: params.get("template") || "neurology_initial_assessment",
      initialParams: {},
    };
  }

  if (path.startsWith("/dept/")) {
    const dept = departmentById(path.replace("/dept/", "").split("/")[0]);
    if (dept) return { page: "dashboard", department: dept };
  }

  return { page: "departments" };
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

  const handleAddPatient = (templateId) => {
    navigate(`/consultation/new?template=${encodeURIComponent(templateId)}`);
  };

  const handleOpenDepartment = (dept) => {
    navigate(`/dept/${encodeURIComponent(dept.id)}`);
  };

  const handleOpenSession = (session) => {
    navigate(`/consultation/${encodeURIComponent(session.id)}`);
  };

  // Back from a consultation goes to that form's department dashboard.
  const handleBackToDashboard = (templateId) => {
    navigate(`/dept/${encodeURIComponent(departmentForTemplate(templateId || route.templateId).id)}`);
  };

  const handleBackToDepartments = () => {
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

  if (route.page === "dashboard") {
    return (
      <DashboardPage
        key={route.department.id}
        department={route.department}
        onAddPatient={handleAddPatient}
        onOpenSession={handleOpenSession}
        onBackToDepartments={handleBackToDepartments}
      />
    );
  }

  return <DepartmentsPage onOpenDepartment={handleOpenDepartment} />;
}
