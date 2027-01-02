import { useEffect, useState } from "react";
import { logout } from "./api";
import { AppShell } from "./components/AppShell";
import { MediaViewer } from "./components/MediaViewer";
import { AppSkeleton } from "./components/Skeleton";
import { useAuth } from "./hooks/useAuth";
import { useEventVerdicts } from "./hooks/useEventVerdicts";
import { useLiveSession } from "./hooks/useLiveSession";
import { useRecentEvents } from "./hooks/useRecentEvents";
import type { MediaItem } from "./lib/events";
import { liveStateOf } from "./lib/liveState";
import { pageFromHash, type Page } from "./lib/routes";
import { useTheme } from "./lib/theme";
import Analysis from "./pages/Analysis";
import Dashboard from "./pages/Dashboard/Dashboard-Admin";
import EventLog from "./pages/EventLog";
import Live from "./pages/Live";
import Login from "./pages/Login";
import Results from "./pages/Results";

/** Wires sign-in, routing and the state shared between pages. Each page lives in pages/. */
export default function App() {
  const [theme, toggleTheme] = useTheme();
  const { user, setUser, authChecked, quickEnabled } = useAuth();
  const [page, setPage] = useState<Page | null>(pageFromHash);
  const [viewer, setViewer] = useState<MediaItem | null>(null);
  const recent = useRecentEvents(user);
  const verdicts = useEventVerdicts();
  const session = useLiveSession(user, () => void recent.load());

  useEffect(() => {
    const onHash = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  async function handleLogout(): Promise<void> {
    session.reset();
    await logout();
    setUser(null);
    window.location.hash = "#/"; // the next sign-in starts on the home page
  }

  if (!authChecked) {
    return <AppSkeleton />;
  }

  if (!user) {
    return <Login quickEnabled={quickEnabled} theme={theme} onToggleTheme={toggleTheme} onLogin={setUser} />;
  }

  const isOwner = user.role === "owner";
  const home: Page = isOwner ? "dashboard" : "live";
  const view: Page = page && (isOwner || page === "analysis" || page === "results") ? page : home; // showcase saves no live logs (so no dashboard either), but can use Analysis/Results

  return (
    <>
      <AppShell
        user={user}
        view={view}
        liveState={liveStateOf(session)}
        theme={theme}
        onToggleTheme={toggleTheme}
        onLogout={() => void handleLogout()}
      >
        {!isOwner && (
          <p className="banner">
            Showcase demo: live analysis only — nothing is recorded or saved, and the session ends automatically after a few minutes.
          </p>
        )}
        {/* Every page stays mounted and is only hidden, so the camera, uploads and filters survive navigation. */}
        <Live
          active={view === "live"}
          isOwner={isOwner}
          session={session}
          events={recent.events}
          eventsLoading={recent.loading}
          eventsError={recent.error}
          verdicts={verdicts}
          viewingKey={viewer?.key}
          onView={setViewer}
        />
        {isOwner && <Dashboard active={view === "dashboard"} liveState={liveStateOf(session)} verdicts={verdicts} onView={setViewer} />}
        {isOwner && <EventLog active={view === "logs"} verdicts={verdicts} onView={setViewer} onDeleted={recent.remove} />}
        <div style={{ display: view === "analysis" ? "block" : "none" }}>
          <Analysis />
        </div>
        <div style={{ display: view === "results" ? "block" : "none" }}>
          <Results />
        </div>
      </AppShell>
      {viewer && <MediaViewer item={viewer} onChange={setViewer} onClose={() => setViewer(null)} />}
    </>
  );
}
