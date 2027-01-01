import { useState } from "react";
import type { FormEvent } from "react";
import { login, quickLogin } from "../api";
import { Brand } from "../components/Brand";
import { Icon } from "../components/Icon";
import { ThemeToggle } from "../components/ThemeToggle";
import type { Theme } from "../lib/theme";
import type { User } from "../types";

export default function Login({
  quickEnabled,
  theme,
  onToggleTheme,
  onLogin,
}: {
  /** null until the server has answered. */
  quickEnabled: boolean | null;
  theme: Theme;
  onToggleTheme: () => void;
  onLogin: (user: User) => void;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [loggingIn, setLoggingIn] = useState(false);
  const [showPassword, setShowPassword] = useState(false);

  async function handleLogin(event: FormEvent): Promise<void> {
    event.preventDefault();
    setLoginError(null);
    setLoggingIn(true);
    try {
      onLogin(await login(username.trim(), password));
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoggingIn(false);
    }
  }

  async function handleQuickLogin(account: "owner" | "showcase"): Promise<void> {
    setLoginError(null);
    setLoggingIn(true);
    try {
      onLogin(await quickLogin(account));
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Quick login failed");
    } finally {
      setLoggingIn(false);
    }
  }

  return (
    <div className="login-shell">
      <aside className="login-brand">
        <Brand />
        <h2>See what your camera sees.</h2>
        <p>Live pose and behavior analysis, video processing, and a searchable event log — in one console.</p>
        <ul className="login-features">
          <li>
            <span className="feature-icon" aria-hidden="true"><Icon name="camera" /></span>
            <span><strong>Live analysis</strong>Webcam feed with pose overlay</span>
          </li>
          <li>
            <span className="feature-icon" aria-hidden="true"><Icon name="film" /></span>
            <span><strong>Video processing</strong>Upload videos for annotated replay</span>
          </li>
          <li>
            <span className="feature-icon" aria-hidden="true"><Icon name="bell" /></span>
            <span><strong>Event log</strong>Saved events with snapshots and clips</span>
          </li>
        </ul>
        <p className="login-brand-foot">Pose · Behavior · Events</p>
      </aside>
      <div className="login-main">
        <div className="login-theme">
          <ThemeToggle theme={theme} onToggle={onToggleTheme} />
        </div>
        <form className="login-card" onSubmit={handleLogin}>
          <div className="login-head">
            <span className="login-head-icon" aria-hidden="true"><Icon name="lock" size={20} /></span>
            <div>
              <h1>Sign in</h1>
              <p className="muted">Welcome back. Sign in to open the console.</p>
            </div>
          </div>
          {quickEnabled && (
            <>
              <div className="quick-login">
                <button type="button" disabled={loggingIn} onClick={() => void handleQuickLogin("owner")}>
                  <Icon name="user" />
                  Continue as owner
                </button>
                <button
                  type="button"
                  className="showcase-btn tone tone-violet"
                  disabled={loggingIn}
                  onClick={() => void handleQuickLogin("showcase")}
                >
                  <Icon name="eye" />
                  Continue as showcase
                </button>
              </div>
              <p className="muted divider">or sign in with password</p>
            </>
          )}
          {quickEnabled === false && (
            <p className="muted small">One-click login is off on the server (LCV_ALLOW_QUICK_LOGIN).</p>
          )}
          <label>
            Username
            <span className="input-wrap">
              <span className="input-icon" aria-hidden="true"><Icon name="user" size={17} /></span>
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                placeholder="Enter your username"
                required
              />
            </span>
          </label>
          <label>
            Password
            <span className="input-wrap">
              <span className="input-icon" aria-hidden="true"><Icon name="lock" size={17} /></span>
              <input
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                placeholder="Enter your password"
                required
              />
              <button
                type="button"
                className="input-action"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
              >
                <Icon name={showPassword ? "eyeOff" : "eye"} size={17} />
              </button>
            </span>
          </label>
          {loginError && (
            <p className="login-error" role="alert">
              <Icon name="info" size={17} />
              <span>{loginError}</span>
            </p>
          )}
          <button type="submit" disabled={loggingIn}>
            {!loggingIn && <Icon name="logIn" />}
            {loggingIn ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </div>
    </div>
  );
}
