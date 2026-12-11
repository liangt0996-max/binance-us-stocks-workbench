import { lazy } from 'react'
import { Radar } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const USScanner = lazy(() => import('./Page').then(m => ({ default: m.USScanner })))

const extension: FrontendExtension = {
  id: 'official.us-scanner',
  apiVersion: 1,
  routes: [{ id: 'us-scanner', path: '/us-scanner', component: USScanner }],
  navigation: [{ id: 'us-scanner', routeId: 'us-scanner', label: '异动与期权', icon: Radar }],
}

export default extension
