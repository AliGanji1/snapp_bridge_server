import { ArrowRight, LogOut, Settings } from 'lucide-react';
import { Link, Navigate, NavLink, Outlet, Route, Routes } from 'react-router-dom';
import { AuthenticationProvider, useAuthentication } from './api/auth';
import { Brand } from './components/ui';
import fa from './locales/fa.json';
import { CreateSessionPage } from './pages/CreateSessionPage';
import { LoginPage } from './pages/LoginPage';
import { SessionsPage } from './pages/SessionsPage';
import { SettingsPage } from './pages/SettingsPage';

function AdminLayout() {
  const { authentication, signOut } = useAuthentication();
  if (!authentication) return <Navigate to="/login" replace />;

  return (
    <>
      <a href="#main-content" className="skip-link">{fa.common.skipLink}</a>
      <header className="app-header">
        <div className="shell app-header-inner">
          <Link to="/" className="brand-link" aria-label={fa.brand.sessionsLink}><Brand subtitle /></Link>
          <div className="app-header-actions">
            <NavLink to="/settings" className="button button-secondary">
              <Settings size={18} aria-hidden="true" /> {fa.settings.title}
            </NavLink>
            <button type="button" className="button button-danger" onClick={signOut}>
              <LogOut size={18} aria-hidden="true" /> {fa.common.logout}
            </button>
          </div>
        </div>
      </header>
      <main id="main-content" className="shell app-main" tabIndex={-1}><Outlet /></main>
    </>
  );
}

function LoginRoute() {
  const { authentication } = useAuthentication();
  return authentication ? <Navigate to="/" replace /> : <LoginPage />;
}

function MissingPage() {
  return (
    <div className="state-panel surface">
      <h1>{fa.common.missingPage}</h1>
      <Link className="button button-secondary" to="/"><ArrowRight size={17} aria-hidden="true" /> {fa.common.backToSessions}</Link>
    </div>
  );
}

export function App() {
  return (
    <AuthenticationProvider>
      <Routes>
        <Route path="/login" element={<LoginRoute />} />
        <Route element={<AdminLayout />}>
          <Route index element={<SessionsPage />} />
          <Route path="/sessions/new" element={<CreateSessionPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/settings/password" element={<Navigate to="/settings" replace />} />
          <Route path="*" element={<MissingPage />} />
        </Route>
      </Routes>
    </AuthenticationProvider>
  );
}
