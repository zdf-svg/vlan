import { useState } from 'react'
import type { FormEvent } from 'react'

export type DeviceKind = string
export type DesignPoint = { x: number; y: number }
export type CableMode = 'access' | 'trunk' | 'routed' | 'unknown'
export type CableMedium = 'copper' | 'fiber' | 'virtual' | 'unknown'
export type DesignLink = {
  id: string; fromId: string; toId: string; fromPort: string; toPort: string
  mode: CableMode; medium: CableMedium; vlans: number[]
}
export type NetworkDesign = {
  revision: number; positions: Record<string, DesignPoint>; links: DesignLink[]
  deviceKinds?: Record<string, DeviceKind>
}

export const cableModes: Record<CableMode, string> = { unknown: '未确认', access: 'Access', trunk: 'Trunk', routed: '三层路由' }
const media: Record<CableMedium, string> = { unknown: '未确认', copper: '铜缆', fiber: '光纤', virtual: '虚拟' }

export function startDesignLink(fromId: string, toId: string): DesignLink {
  const id = randomUuid()
  return { id, fromId, toId, fromPort: '', toPort: '', mode: 'unknown', medium: 'unknown', vlans: [] }
}

export function randomUuid() {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = [...bytes].map(byte => byte.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

export function DesignLinkEditor({ link, names, persisted, onApply, onRemove, onCancel }: {
  link: DesignLink; names: ReadonlyMap<string, string>; persisted: boolean
  onApply: (link: DesignLink) => void; onRemove: (id: string) => void; onCancel: () => void
}) {
  const [draft, setDraft] = useState(link)
  const [vlanText, setVlanText] = useState(link.vlans.join(', '))
  const [error, setError] = useState('')
  const supportsVlans = draft.mode === 'access' || draft.mode === 'trunk'
  const from = names.get(link.fromId) || link.fromId
  const to = names.get(link.toId) || link.toId

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fromPort = draft.fromPort.trim()
    const toPort = draft.toPort.trim()
    if (!fromPort || !toPort) {
      setError('请填写两端的端口。')
      return
    }
    const parts = supportsVlans && vlanText.trim() ? vlanText.split(/[,，]/).map(id => id.trim()) : []
    const vlans = parts.map(Number)
    if (parts.some((part, index) => !/^\d+$/.test(part) || vlans[index] < 1 || vlans[index] > 4094)
      || new Set(vlans).size !== vlans.length) {
      setError('VLAN 必须是不重复的 1–4094 整数，多个用逗号分隔。')
      return
    }
    if (draft.mode === 'access' && vlans.length > 1) {
      setError('Access 链路最多填写一个 VLAN。')
      return
    }
    onApply({ ...draft, fromPort, toPort, vlans })
  }

  return <form className="network-design-link" aria-label="设计链路属性" onSubmit={apply}>
    <h3>{from} ↔ {to}</h3>
    <label className="editor-field">{from} 端口
      <input name="fromPort" value={draft.fromPort} required onChange={event => setDraft({ ...draft, fromPort: event.target.value })} />
    </label>
    <label className="editor-field">{to} 端口
      <input name="toPort" value={draft.toPort} required onChange={event => setDraft({ ...draft, toPort: event.target.value })} />
    </label>
    <label className="editor-field">链路模式
      <select name="linkMode" value={draft.mode} onChange={event => {
        const mode = event.target.value as CableMode
        if (mode === 'routed' || mode === 'unknown') setVlanText('')
        setDraft({ ...draft, mode })
      }}>
        {Object.entries(cableModes).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
      </select>
    </label>
    <label className="editor-field">介质
      <select name="linkMedium" value={draft.medium} onChange={event => setDraft({ ...draft, medium: event.target.value as CableMedium })}>
        {Object.entries(media).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
      </select>
    </label>
    <label className="editor-field">VLAN（可选）
      <input name="vlans" value={vlanText} disabled={!supportsVlans} placeholder="10, 20, 30"
        onChange={event => setVlanText(event.target.value)} />
    </label>
    {error && <p className="editor-alert" role="alert">{error}</p>}
    <div className="network-design-link-actions">
      {persisted && <button type="button" className="editor-danger" onClick={() => onRemove(link.id)}>删除设计线</button>}
      <button type="button" className="editor-secondary" onClick={onCancel}>取消编辑</button>
      <button type="submit" className="editor-primary">应用到草稿</button>
    </div>
  </form>
}
