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
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();

  // Close the mobile drawer on navigation.
  function closeMenu() {
    setMenuOpen(false);
  }

  return (
    <div className="flex h-full">
      <Sidebar open={menuOpen} onClose={closeMenu} />

      <div className="flex min-w-0 flex-1 flex-col">
        <Header onMenu={() => setMenuOpen(true)} />
        <main key={location.pathname} className="flex-1 overflow-y-auto p-4 sm:p-6">
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/files" element={<Files />} />
            <Route path="/activity" element={<Activity />} />
            <Route path="/operations" element={<Operations />} />
            <Route path="/knowledge" element={<Knowledge />} />
            <Route path="*" element={<Dashboard />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      {/* HashRouter so the built app works from any static host without rewrites. */}
      <HashRouter>
        <Shell />
      </HashRouter>
    </ThemeProvider>
  );
}
