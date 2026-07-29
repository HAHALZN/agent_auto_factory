import type { BusinessBlockDetail } from './types'

export interface CapabilityDetailNavigation {
  actionLabel: '返回' | '关闭'
  actionAriaLabel: '返回流程块说明' | '关闭能力说明'
  returnBlock: BusinessBlockDetail | null
}

export function capabilityDetailNavigation(
  returnBlock: BusinessBlockDetail | null,
): CapabilityDetailNavigation {
  return returnBlock
    ? {
        actionLabel: '返回',
        actionAriaLabel: '返回流程块说明',
        returnBlock,
      }
    : {
        actionLabel: '关闭',
        actionAriaLabel: '关闭能力说明',
        returnBlock: null,
      }
}
