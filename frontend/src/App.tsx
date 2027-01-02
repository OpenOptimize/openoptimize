import { createBrowserRouter, Navigate, RouterProvider, useLocation } from 'react-router'
import { SessionGate } from './lib/session'
import { Shell } from './components/Shell'
import { Setup, SignIn } from './screens/Auth'
import { Briefs } from './screens/Briefs'
import { MyBriefs } from './screens/MyBriefs'
import { NewBrief } from './screens/NewBrief'
import { NotFound } from './screens/NotFound'
import { BriefEditor } from './screens/BriefEditor'
import { Shared } from './screens/Shared'
import { SharedLinks } from './screens/SharedLinks'
import { StopEmails } from './screens/StopEmails'
import { View } from './screens/View'
import { Groups } from './screens/Groups'
import { HowScoresWork } from './screens/HowScoresWork'
import { Alerts, AllAlerts } from './screens/Alerts'
import { AllSites } from './screens/AllSites'
import { Indexing } from './screens/Indexing'
import { WebVitals } from './screens/WebVitals'
import { Opportunities } from './screens/Opportunities'
import { Report } from './screens/Report'
import { Reports } from './screens/Reports'
import { Changes } from './screens/Changes'
import { Overview } from './screens/Overview'
import { Crawlers } from '@/screens/Crawlers'
import { SearchConsole } from './screens/SearchConsole'
import { EditSiteReport, ReadSiteReport, SiteReports } from './screens/SiteReports'
import { Analytics } from './screens/Analytics'
import { Bing } from './screens/Bing'
import { AcrossSitesScreen } from '@/screens/AcrossSites'
import { SiteMoveScreen } from '@/screens/SiteMove'
import { SitePages } from './screens/SitePages'
import { Settings } from './screens/Settings'
import { Account } from './screens/Account'
import { AcceptInvite, ResetPassword } from './screens/Join'

/** An address from before Settings had sections: sent on to its new place, keeping its query. */
function Moved({ to }: { to: string }) {
  const { search, hash } = useLocation()
  return <Navigate to={`${to}${search}${hash}`} replace />
}

function Signed() {
  return (
    <SessionGate setup={(done) => <Setup done={done} />} signIn={(done) => <SignIn done={done} />}>
      <Shell />
    </SessionGate>
  )
}

const router = createBrowserRouter([
  // A shared link stands alone: no sign-in, no menu, nothing else from the workspace.
  { path: '/s/:token', element: <Shared /> },
  { path: '/view/:token', element: <View /> },
  { path: '/stop-emails', element: <StopEmails /> },
  { path: '/invite/:token', element: <AcceptInvite /> },
  { path: '/reset/:token', element: <ResetPassword /> },
  {
    path: '/',
    element: <Signed />,
    children: [
      { index: true, element: <Navigate to="/briefs" replace /> },
      { path: 'briefs', element: <Briefs /> },
      { path: 'briefs/new', element: <NewBrief /> },
      { path: 'briefs/:id', element: <BriefEditor /> },
      { path: 'my-briefs', element: <MyBriefs /> },
      { path: 'links', element: <SharedLinks /> },
      { path: 'how-scores-work', element: <HowScoresWork /> },
      { path: 'sites', element: <AllSites /> },
      { path: 'alerts', element: <AllAlerts /> },
      { path: 'across', element: <AcrossSitesScreen /> },
      { path: 'moves/:id', element: <SiteMoveScreen /> },
      { path: 'sites/:id', element: <Navigate to="overview" replace /> },
      { path: 'sites/:id/overview', element: <Overview /> },
      { path: 'sites/:id/opportunities', element: <Opportunities /> },
      { path: 'sites/:id/groups', element: <Groups /> },
      { path: 'sites/:id/pages', element: <SitePages /> },
      { path: 'sites/:id/reports', element: <Reports /> },
      { path: 'sites/:id/reports/:key', element: <Report /> },
      { path: 'sites/:id/changes', element: <Changes /> },
      { path: 'sites/:id/alerts', element: <Alerts /> },
      { path: 'sites/:id/search-console', element: <SearchConsole /> },
      { path: 'sites/:id/site-reports', element: <SiteReports /> },
      { path: 'sites/:id/site-reports/new', element: <EditSiteReport /> },
      { path: 'sites/:id/site-reports/:report', element: <ReadSiteReport /> },
      { path: 'sites/:id/site-reports/:report/edit', element: <EditSiteReport /> },
      { path: 'sites/:id/crawlers', element: <Crawlers /> },
      { path: 'sites/:id/analytics', element: <Analytics /> },
      { path: 'sites/:id/analytics/not-found', element: <NotFound /> },
      { path: 'sites/:id/bing', element: <Bing /> },
      { path: 'sites/:id/indexing', element: <Indexing /> },
      { path: 'sites/:id/web-vitals', element: <WebVitals /> },
      { path: 'settings/publishing', element: <Moved to="/settings/integrations" /> },
      { path: 'settings/:section?', element: <Settings /> },
      { path: 'scoring', element: <Moved to="/how-scores-work" /> },
      { path: 'people', element: <Moved to="/settings/people" /> },
      { path: 'automation', element: <Moved to="/settings/api" /> },
      { path: 'usage', element: <Moved to="/settings/usage" /> },
      { path: 'account', element: <Account /> },
      { path: '*', element: <Navigate to="/briefs" replace /> },
    ],
  },
])

export default function App() {
  return <RouterProvider router={router} />
}
