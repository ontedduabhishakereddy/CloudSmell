import { lazy, Suspense, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import { AppShell } from "./components/layout/app-shell";
import { LoadingBlock } from "./components/states";

const ScanPage = lazy(() => import("./pages/scan"));
const FixPage = lazy(() => import("./pages/fix"));
const PublishPage = lazy(() => import("./pages/publish"));
const HistoryPage = lazy(() => import("./pages/history"));
const RulesPage = lazy(() => import("./pages/rules").then((m) => ({ default: m.RulesPage })));
const RuleDetailPage = lazy(() => import("./pages/rules").then((m) => ({ default: m.RuleDetailPage })));
const NotFoundPage = lazy(() => import("./pages/not-found"));
const LandingPage = lazy(() => import("./pages/landing"));

const page = (node: ReactNode) => <Suspense fallback={<LoadingBlock />}>{node}</Suspense>;

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        {/* Public landing page, outside the app shell (no sidebar). */}
        <Route index element={page(<LandingPage />)} />
        <Route element={<AppShell />}>
          <Route path="scan" element={page(<ScanPage />)} />
          {/* Fix and Pull request are steps of the Scan workflow, not separate tabs. */}
          <Route path="fix" element={page(<FixPage />)} />
          <Route path="publish" element={page(<PublishPage />)} />
          <Route path="history" element={page(<HistoryPage />)} />
          <Route path="rules" element={page(<RulesPage />)} />
          <Route path="rules/:id" element={page(<RuleDetailPage />)} />
          <Route path="guardrails" element={<Navigate to="/rules?tab=guardrails" replace />} />
          <Route path="*" element={page(<NotFoundPage />)} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
