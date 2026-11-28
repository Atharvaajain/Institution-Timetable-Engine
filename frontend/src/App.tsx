import type React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import AppShell from "./components/AppShell";
import { useAuth } from "./lib/auth";
import { TermProvider } from "./lib/term";
import Dashboard from "./pages/Dashboard";
import Generate from "./pages/Generate";
import Login from "./pages/Login";
import Resource, { RESOURCES } from "./pages/resources";
import Timetables from "./pages/Timetables";
import TimetableView from "./pages/TimetableView";

function Protected() {
  const { user, loading } = useAuth();
  if (loading) return <div className="grid min-h-screen place-items-center text-sm text-muted">Loading…</div>;
  return user ? <TermProvider><AppShell /></TermProvider> : <Navigate to="/login" replace />;
}

function AdminOnly({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  return user?.role === "ADMIN" ? <>{children}</> : <Navigate to="/" replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Login mode="register" />} />
      <Route element={<Protected />}>
        <Route index element={<Dashboard />} />
        <Route path="/timetables" element={<AdminOnly><Timetables /></AdminOnly>} />
        <Route path="/timetables/:id" element={<TimetableView />} />
        <Route path="/generate" element={<AdminOnly><Generate /></AdminOnly>} />
        {(Object.keys(RESOURCES) as (keyof typeof RESOURCES)[]).map((name) => (
          <Route key={name} path={`/${name}`} element={<AdminOnly><Resource name={name} /></AdminOnly>} />
        ))}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
