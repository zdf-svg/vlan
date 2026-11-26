export type DeviceState = 'reachable' | 'unreachable' | 'stale' | 'unknown'
export type DeviceStatus = {
  state: DeviceState
  label: string
  source: string | null
  observedAt: string | null
  observationId: string | null
}

export const statusStyles: Record<DeviceState, { label: string; color: string; background: string }> = {
  reachable: { label: '可达', color: '#23734e', background: '#eaf5ed' },
  unreachable: { label: '不可达', color: '#ac3e39', background: '#fbecea' },
  stale: { label: '观测已过期', color: '#896024', background: '#faf1de' },
  unknown: { label: '未知', color: '#556873', background: '#edf1f3' },
}

const unknownStatus: DeviceStatus = {
  state: 'unknown', label: '暂无可用状态观测', source: null, observedAt: null, observationId: null,
}

export function deviceStatus(status?: DeviceStatus | null): DeviceStatus {
  return status ?? unknownStatus
}

const dateFormat = new Intl.DateTimeFormat('zh-CN', {
  dateStyle: 'short', timeStyle: 'short', hourCycle: 'h23', timeZone: 'Asia/Shanghai',
})

export function observationTime(value?: string | null) {
  if (!value) return '观测时间未知'
  const timestamp = Date.parse(value)
  return Number.isNaN(timestamp) ? value : dateFormat.format(timestamp)
}
