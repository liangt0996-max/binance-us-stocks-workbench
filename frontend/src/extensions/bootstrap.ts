import type { FrontendExtensionModule } from './types'
import { loadFrontendExtensions } from './registry'

const allModules = import.meta.glob<FrontendExtensionModule>(
  '../custom/*/extension.tsx',
)

// 屏蔽原 A 股专属扩展页面 (连板梯队 / 集合竞价 / A股异动 / A股概念与行业板块 / 龙虎榜复盘)
const DISABLED_CN_EXTENSIONS = new Set([
  'limit-ladder',
  'auction-scan',
  'abnormal',
  'concept-analysis',
  'industry-analysis',
  'review',
])

const modules = Object.fromEntries(
  Object.entries(allModules).filter(([path]) => {
    const match = path.match(/\.\.\/custom\/([^/]+)\/extension\.tsx$/)
    return !match || !DISABLED_CN_EXTENSIONS.has(match[1])
  }),
)

export async function initializeFrontendExtensions() {
  await loadFrontendExtensions(modules)
}
