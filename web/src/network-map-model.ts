import type { ElementDefinition, StylesheetStyle } from 'cytoscape'
import { deviceStatus, statusStyles } from './device-status'
import type { DeviceStatus } from './device-status'
import type { Ownership } from './device-editor'
import { tiers } from './topology'
import type { DeviceGroup } from './topology'
import { cableModes } from './network-design'
import type { NetworkDesign } from './network-design'

export type MapLink = {
  id: string; fromId: string; toId: string; type: 'ownership' | 'lldp' | 'visio_reference' | 'visio_inferred'
  label: string
}
export const linkLabels = {
  ownership: '台账归属', lldp: 'LLDP 邻接', visio_reference: '原图绑定', visio_inferred: '原图推断',
}
export const isVisioLink = (link: MapLink) => link.type === 'visio_reference' || link.type === 'visio_inferred'
export type Relationship = MapLink & { records: MapLink[]; summary?: boolean }

export function relationships(links: MapLink[]) {
  const pairs = new Map<string, Relationship>()
  const other: Relationship[] = []
  for (const link of links) {
    if (!isVisioLink(link)) {
      other.push({ ...link, records: [link] })
      continue
    }
    const key = JSON.stringify([link.fromId, link.toId].sort())
    const current = pairs.get(key)
    if (current) {
      current.records.push(link)
      if (link.type === 'visio_reference') current.type = link.type
    } else pairs.set(key, { ...link, id: `reference:${key}`, records: [link] })
  }
  return [...other, ...pairs.values()]
}
export type NetworkMapData = {
  groups: DeviceGroup[]
  devices: { id: string; label: string; ownership: Ownership; status: DeviceStatus; deviceKind: string | null; deviceKindLabel: string | null }[]
  links: MapLink[]
  pendingNeighborCount: number
  referenceSummary?: { bound: number; inferred: number; pending: number }
  referenceNotes?: { id: string; text: string }[]
}

const deviceHeight = 49
const gap = 13
const groupInset = 15
const groupHeaderHeight = 38

export const deviceKey = (id: string) => `device:${id}`

export function buildNetworkElements(data: NetworkMapData, width: number, open: ReadonlySet<string>, selected: string | null,
  options?: { design: NetworkDesign; editable: boolean; firstEndpoint: string | null }) {
  const inventory = new Map(data.devices.map(device => [device.id, device]))
  const groupIndex = new Map(data.groups.flatMap(group => group.deviceIds.map(id => [id, group] as const)))
  const elements: ElementDefinition[] = []
  const visible = new Set<string>()
  let y = 0

  for (const tier of tiers) {
    const groups = data.groups.filter(group => group.tier === tier.id && group.deviceIds.length)
    if (!groups.length) continue
    elements.push({
      data: { id: `tier:${tier.id}`, label: tier.label }, position: { x: 0, y }, classes: 'tier', grabbable: false,
    })
    y += 29

    const columns = Math.min(groups.length, width >= 680 ? 3 : width >= 305 ? 2 : 1)
    const groupWidth = Math.floor((width - gap * (columns - 1)) / columns)
    for (let start = 0; start < groups.length; start += columns) {
      let rowHeight = 0
      for (const [column, group] of groups.slice(start, start + columns).entries()) {
        const left = column * (groupWidth + gap)
        const devices = group.deviceIds.flatMap(id => inventory.get(id) ?? [])
        const expanded = open.has(group.id) && devices.length > 0
        const core = tier.id === 'core' && !options
        const deviceColumns = Math.max(1, Math.min(core ? 2 : Infinity, Math.floor((groupWidth - 2 * groupInset + gap) / (112 + gap))))
        const deviceWidth = Math.min(core ? 190 : Infinity, Math.floor((groupWidth - 2 * groupInset - (deviceColumns - 1) * gap) / deviceColumns))
        const rows = expanded ? Math.ceil(devices.length / deviceColumns) : 0
        const height = groupHeaderHeight + rows * (deviceHeight + gap)
        rowHeight = Math.max(rowHeight, height)
        const id = `group:${group.id}`
        const collapsedWidth = Math.min(groupWidth, 266)
        elements.push({
          data: { id, groupId: group.id, width: collapsedWidth,
            label: `${expanded ? '−' : '+'} ${!options && expanded && group.label === tier.label ? '' : `${group.label} · `}${devices.length} 台` },
          position: { x: left + collapsedWidth / 2, y: y + groupHeaderHeight / 2 },
          classes: `zone zone-${tier.id}`, grabbable: false,
        })

        if (!expanded) continue
        for (const [i, device] of devices.entries()) {
          const row = Math.floor(i / deviceColumns)
          const rowDevices = Math.min(deviceColumns, devices.length - row * deviceColumns)
          const rowWidth = rowDevices * deviceWidth + (rowDevices - 1) * gap
          const x = left + (groupWidth - rowWidth + deviceWidth) / 2 + (i % deviceColumns) * (deviceWidth + gap)
          const status = deviceStatus(device.status)
          const stateLabel = status.state === 'unknown' ? '' : statusStyles[status.state].label
          const subtitle = [device.deviceKindLabel, stateLabel].filter(Boolean).join(' · ')
          const active = device.id === selected ? ' active' : ''
          const endpoint = device.id === options?.firstEndpoint ? ' design-endpoint' : ''
          const savedPosition = options?.design.positions[device.id]
          elements.push({
            data: { id: deviceKey(device.id), parent: id, deviceId: device.id, width: deviceWidth, labelWidth: deviceWidth - 10,
              label: subtitle ? `${device.label}\n${subtitle}` : device.label, state: status.state },
            position: savedPosition ? { ...savedPosition } : { x, y: y + groupHeaderHeight + deviceHeight / 2 + row * (deviceHeight + gap) },
            classes: `device-node${core ? ' core-node' : ''}${active}${endpoint}`, grabbable: !!options?.editable,
          })
          visible.add(device.id)
        }
      }
      y += rowHeight + 15
    }
  }

  const relations = relationships(data.links)
  const summaries = new Map<string, Relationship>()
  let visibleLinks = 0
  for (const link of relations) {
    const fromVisible = visible.has(link.fromId)
    const toVisible = visible.has(link.toId)
    if (!fromVisible || !toVisible) {
      if (options || !isVisioLink(link) || fromVisible === toVisible) continue
      const side = fromVisible ? link.fromId : link.toId
      const hiddenGroup = groupIndex.get(fromVisible ? link.toId : link.fromId)
      const tier = groupIndex.get(side)?.tier
      if (!hiddenGroup || (tier !== 'core' && tier !== 'edge')) continue
      const target = `group:${hiddenGroup.id}`
      const id = `summary:${JSON.stringify([side, target])}`
      const current = summaries.get(id)
      if (current) current.records.push(...link.records)
      else summaries.set(id, { ...link, id, fromId: side, toId: target, summary: true, records: [...link.records] })
      continue
    }
    elements.push({
      data: { id: `link:${link.id}`, source: deviceKey(link.fromId), target: deviceKey(link.toId),
        label: link.records.length > 1 ? `原图 · ${link.records.length} 条` : link.type === 'lldp' ? 'LLDP' : linkLabels[link.type],
        linkId: link.id },
      classes: `read-link ${link.type}`,
    })
    visibleLinks += link.records.length
  }
  for (const link of summaries.values()) {
    elements.push({
      data: { id: `link:${link.id}`, source: deviceKey(link.fromId), target: link.toId,
        label: `分区参考 · ${link.records.length} 条`, linkId: link.id },
      classes: 'read-link reference-summary-edge',
    })
    visibleLinks += link.records.length
  }
  let visibleDesignLinks = 0
  for (const link of options?.design.links ?? []) {
    if (!visible.has(link.fromId) || !visible.has(link.toId)) continue
    elements.push({
      data: { id: `design:${link.id}`, designId: link.id, source: deviceKey(link.fromId), target: deviceKey(link.toId),
        label: `设计 · ${cableModes[link.mode]}` },
      classes: 'design',
    })
    visibleDesignLinks++
  }
  return { elements, visibleLinks, visibleDesignLinks, relations, groupedReferences: [...summaries.values()] }
}

export const networkStyle: StylesheetStyle[] = [
  {
    selector: 'node',
    style: {
      label: 'data(label)', 'font-family': 'system-ui, sans-serif', 'font-size': 13,
      color: '#243b43', 'text-valign': 'center', 'text-halign': 'center', 'text-events': 'yes',
      'overlay-opacity': 0,
    },
  },
  {
    selector: '.tier',
    style: {
      width: 1, height: 1, 'background-opacity': 0, 'text-halign': 'right',
      'font-weight': 700, 'font-size': 15, events: 'no',
    },
  },
  {
    selector: '.zone',
    style: {
      shape: 'round-rectangle', width: 'data(width)', height: 36, 'background-color': '#fff',
      'border-color': '#c7dcd7', 'border-width': 1, 'font-weight': 700,
      'text-wrap': 'wrap', 'text-max-width': 'data(width)',
    },
  },
  {
    selector: '.zone:parent',
    style: {
      padding: '11px', 'background-opacity': 0.78, 'text-valign': 'top',
      'text-margin-y': -3, 'text-max-width': '240px',
    },
  },
  { selector: '.zone-core', style: { 'background-color': '#e8f4ee', 'border-color': '#accdbf' } },
  { selector: '.zone-unknown', style: { 'background-color': '#fffbf2', 'border-color': '#dacbb4' } },
  {
    selector: '.device-node',
    style: {
      shape: 'round-rectangle', width: 'data(width)', height: deviceHeight,
      'border-width': 1, 'font-weight': 600, 'text-wrap': 'wrap', 'text-overflow-wrap': 'anywhere',
      'text-max-width': 'data(labelWidth)',
    },
  },
  ...Object.entries(statusStyles).map(([state, style]) => ({
    selector: `.device-node[state = "${state}"]`,
    style: { 'background-color': style.background, 'border-color': style.color },
  })),
  { selector: '.device-node.core-node', style: { 'font-size': 15, 'border-width': 2 } },
  { selector: '.device-node.active', style: { 'border-width': 3 } },
  { selector: '.device-node.design-endpoint', style: { 'border-color': '#6946a0', 'border-width': 3 } },
  {
    selector: 'edge',
    style: {
      width: 1.8, label: '', 'font-size': 11, 'curve-style': 'bezier',
      'text-background-color': '#f0f6f4', 'text-background-opacity': 1, 'text-background-padding': '2px',
    },
  },
  { selector: 'edge.ownership', style: { 'line-color': '#526e8e', 'line-style': 'dashed' } },
  { selector: 'edge.lldp', style: { 'line-color': '#208174', 'line-style': 'solid', width: 2 } },
  { selector: 'edge.visio_reference', style: { 'line-color': '#8a5927', 'line-style': 'solid', width: 1.6, opacity: 0.52 } },
  { selector: 'edge.visio_inferred', style: { 'line-color': '#ad6323', 'line-style': 'dashed', 'line-dash-pattern': [3, 4], width: 1.45, opacity: 0.44 } },
  { selector: 'edge.reference-summary-edge', style: { 'line-color': '#826b56', 'line-style': 'dashed', width: 2, opacity: 0.46 } },
  { selector: 'edge.read-link', style: { 'text-events': 'yes' } },
  { selector: 'edge.design', style: { 'line-color': '#7550aa', 'line-style': 'dotted', width: 2.6, 'text-events': 'yes' } },
  { selector: 'edge.inspect-focus, edge.inspect-hover', style: { label: 'data(label)', opacity: 1, width: 2.7, 'z-index': 2 } },
  { selector: '.draft-wire-anchor', style: { width: 4, height: 4, label: '', 'background-color': '#7550aa', events: 'no' } },
  { selector: 'edge.draft-wire', style: { width: 2, label: '', 'line-color': '#7550aa', 'line-style': 'dashed', events: 'no', 'curve-style': 'straight' } },
]
