import { useEffect } from 'react'
import { typeLabel } from './device-types'

export type Tier = 'edge' | 'core' | 'distribution' | 'access' | 'services' | 'unknown'
export type ConfigurationGroup = { id: string; label: string; tier: Tier }
export type DeviceGroup = ConfigurationGroup & { deviceIds: string[] }
export type DeviceArchitecture = {
  groups: DeviceGroup[]
  configurationGroups?: ConfigurationGroup[]
}

type DeviceIndex = ReadonlyMap<string, { label: string; deviceKind?: string | null; deviceKindLabel?: string | null }>

export const tiers: { id: Tier; label: string }[] = [
  { id: 'edge', label: '出口与安全' },
  { id: 'core', label: '核心骨干' },
  { id: 'distribution', label: '汇聚层' },
  { id: 'access', label: '接入层' },
  { id: 'services', label: '业务与服务' },
  { id: 'unknown', label: '待确认' },
]

function nodeDomId(id: string) {
  return `architecture-device-${id}`
}

export function DeviceOverview({ architecture, devices, selected, expanded, onExpand, onSelect, deviceOrder, typeLabels }: {
  architecture: DeviceArchitecture
  devices: DeviceIndex
  selected: string | null
  expanded: string | null | undefined
  onExpand: (id: string | null) => void
  onSelect: (id: string) => void
  deviceOrder: string[]
  typeLabels: ReadonlyMap<string, string>
}) {
  const selectedGroup = architecture.groups.find(group => group.deviceIds.includes(selected ?? ''))
  const openGroup = expanded === undefined ? selectedGroup?.id : expanded
  const total = new Set(architecture.groups.flatMap(group => group.deviceIds)).size

  useEffect(() => {
    if (selected) document.getElementById(nodeDomId(selected))?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [selected, openGroup, devices])

  function groupDevices(group: DeviceGroup) {
    return <ul className="topology-devices">
      {deviceOrder.filter(id => group.deviceIds.includes(id)).map(id => {
        const device = devices.get(id)
        return <li key={id}><button type="button" id={nodeDomId(id)} className="topology-device" data-device-id={id}
          aria-current={selected === id ? 'true' : undefined} onClick={() => onSelect(id)}>
          <span className="topology-icon" aria-hidden="true"><i /><i /></span>
          <span>{device?.label || '未登记设备'}<small className="topology-device-type">{device?.deviceKindLabel || typeLabel(device?.deviceKind, typeLabels)}</small></span>
        </button></li>
      })}
    </ul>
  }

  return <div className="topology-board">
    <div className="topology-summary">
      <div><h3>园区网络总览</h3><p>展开分区查看设备，选择设备可查看归属和详情。</p></div>
      <dl className="topology-totals">
        <div><dt>设备</dt><dd>{total}</dd></div>
      </dl>
    </div>
    {tiers.map(tier => {
      const groups = architecture.groups.filter(group => group.tier === tier.id)
      const alwaysOpen = tier.id === 'edge' || tier.id === 'core'
      const expandedGroup = groups.find(group => group.id === openGroup)
      if (!groups.length) return null
      return <section className={`topology-tier topology-tier--${tier.id}`} aria-labelledby={`tier-${tier.id}`} key={tier.id}>
        <h3 id={`tier-${tier.id}`}>{tier.label}</h3>
        <div className="topology-tier-content">
          {alwaysOpen ? groups.map(group => <div key={group.id}>{groupDevices(group)}</div>) : <>
            <div className="topology-groups">
              {groups.map(group => <button type="button" className="topology-group" key={group.id}
                id={`topology-group-${group.id}`} aria-expanded={openGroup === group.id}
                aria-controls={openGroup === group.id ? `topology-group-devices-${group.id}` : undefined}
                onClick={() => onExpand(openGroup === group.id ? null : group.id)}>
                <span className="topology-group-label">{group.label}</span>
                <span className="topology-group-count">{deviceOrder.filter(id => group.deviceIds.includes(id)).length} 台设备</span>
                <span className="topology-group-chevron" aria-hidden="true">›</span>
              </button>)}
            </div>
            {expandedGroup && <section className="topology-group-expanded" id={`topology-group-devices-${expandedGroup.id}`}
              aria-labelledby={`topology-group-${expandedGroup.id}`}>
              {deviceOrder.some(id => expandedGroup.deviceIds.includes(id)) ? groupDevices(expandedGroup) : <p className="topology-note">暂无匹配设备。</p>}
            </section>}
          </>}
        </div>
      </section>
    })}
    {!total && <p className="map-message" role="status">暂无设备。可在设备库新增设备。</p>}
  </div>
}

export function TopologyRecommendations() {
  return <div className="topology-board">
    <div className="topology-summary">
      <div><h3>优化建议</h3><p>评估候选方案。现网拓扑只呈现已有连接证据。</p></div>
    </div>
    <div className="topology-recommendations">
      <section><h3>核对核心与汇聚职责</h3>
        <p>确认双核心的互联、网关归属和故障切换方式。根据接入规模、端口容量和故障域，比较保留折叠核心与引入独立汇聚。</p>
      </section>
      <section><h3>排查关键道闸的单上联</h3>
        <p>按实际端口和光纤路由补齐证据，优先评估重要点位的冗余链路，并明确业务影响及回退方式。</p>
      </section>
    </div>
  </div>
}
