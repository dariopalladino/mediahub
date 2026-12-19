import { useState } from "react";
import { HashRouter, Route, Routes, useLocation } from "react-router-dom";
import { ThemeProvider } from "./theme-context";
import { Sidebar } from "./components/Sidebar";
import { Header } from "./components/Header";
import { Dashboard } from "./pages/Dashboard";
import { Files } from "./pages/Files";
import { Activity } from "./pages/Activity";
import { Operations } from "./pages/Operations";
import { Knowledge } from "./pages/Knowledge";

function Shell() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const location = useLocation();

  return (
    <div className="flex h-dvh overflow-hidden bg-page text-ink">
      <Sidebar mobileOpen={mobileOpen} onCloseMobile={() => setMobileOpen(false)} />

      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <Header mobileOpen={mobileOpen} onOpenMobile={() => setMobileOpen(true)} />
        <main key={location.pathname} className="flex-1 overflow-y-auto px-4 py-5 sm:px-6 sm:py-6">
          <div className="mx-auto max-w-7xl">
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/files" element={<Files />} />
              <Route path="/activity" element={<Activity />} />
              <Route path="/operations" element={<Operations />} />
              <Route path="/knowledge" element={<Knowledge />} />
              <Route path="*" element={<Dashboard />} />
            </Routes>
          </div>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <HashRouter>
        <Shell />
      </HashRouter>
    </ThemeProvider>
  );
}
