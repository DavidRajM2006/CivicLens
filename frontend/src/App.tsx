import { useState } from "react";
import { Navigate, NavLink, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { ErrorNote, Loading } from "./components/ui";
import { useAuth } from "./hooks/useAuth";
import AdminPage from "./pages/AdminPage";
import AnalyticsPage from "./pages/AnalyticsPage";
import ClusterPage from "./pages/ClusterPage";
import ClustersPage from "./pages/ClustersPage";
import LoginPage from "./pages/LoginPage";
import ReportPage from "./pages/ReportPage";
import ReportsPage from "./pages/ReportsPage";
import ReviewPage from "./pages/ReviewPage";
import SubmitPage from "./pages/SubmitPage";
import TriagePage from "./pages/TriagePage";

function Shell() {
  const { user, isStaff, isLoading, error, retry, signOut } = useAuth();
  const [signOutError, setSignOutError] = useState<unknown>(null);
  const location = useLocation();
  if (isLoading) return <Loading />;
  if (error) return <main className="page"><ErrorNote error={error} retry={retry} /></main>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  const links = isStaff
    ? [["/triage", "Triage"], ["/review", "Duplicates"], ["/clusters", "Clusters"], ["/reports", "Reports"],
       ["/analytics", "Analytics"], ...(user.role === "admin" ? [["/admin", "Admin"]] : [])]
    : [["/reports", "My reports"]];
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className="topbar">
        <NavLink to="/" className="brand">CivicLens</NavLink>
        <nav aria-label="Main">
          {links.map(([to, label]) => <NavLink key={to} to={to}>{label}</NavLink>)}
        </nav>
        <div className="account">
          <NavLink to="/submit" className="button primary small">New report</NavLink>
          <span className="who">{user.display_name}</span>
          <button type="button" className="small" onClick={() => signOut().catch(setSignOutError)}>Sign out</button>
        </div>
      </header>
      <main id="main" className="page" tabIndex={-1}>
        <ErrorNote error={signOutError} />
        <Outlet />
      </main>
      <Disclaimer />
    </>
  );
}

export const Disclaimer = () => (
  <footer className="disclaimer">
    CivicLens is not an official government complaint channel. Reports here are not sent to any municipality.
  </footer>
);

function Staff({ admin = false }: { admin?: boolean }) {
  const { user, isStaff } = useAuth();
  return (admin ? user?.role === "admin" : isStaff) ? <Outlet /> : <Navigate to="/reports" replace />;
}

function Home() {
  const { isStaff } = useAuth();
  return <Navigate to={isStaff ? "/triage" : "/reports"} replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<Shell />}>
        <Route index element={<Home />} />
        <Route path="/submit" element={<SubmitPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/reports/:id" element={<ReportPage />} />
        <Route element={<Staff />}>
          <Route path="/triage" element={<TriagePage />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/clusters" element={<ClustersPage />} />
          <Route path="/clusters/:id" element={<ClusterPage />} />
          <Route path="/analytics" element={<AnalyticsPage />} />
        </Route>
        <Route element={<Staff admin />}>
          <Route path="/admin" element={<AdminPage />} />
        </Route>
        <Route path="*" element={<h1>Page not found</h1>} />
      </Route>
    </Routes>
  );
}
