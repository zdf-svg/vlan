import { useLayoutEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError } from './api'
import type { DeviceType } from './device-types'
import { tiers } from './topology'
import type { ConfigurationGroup, Tier } from './topology'

export type Ownership = { tier: Tier; groupId: string; groupLabel: string; parentDeviceId: string | null }
export type RegisteredAttributes = {
  deviceKind: string | null; hostname: string | null; model: string | null; softwareVersion: string | null
}
export type DeviceIdentity = Omit<RegisteredAttributes, 'deviceKind'>
export type ConfigurationInput = DeviceIdentity & {
  label: string; managementIps: string[]; groupId: string; parentDeviceId: string | null; deviceKind?: string | null
}
export type DeviceConfiguration = ConfigurationInput & { deviceKind: string | null; revision: number; updatedAt: string | null }
type Draft = { label: string; addresses: string; tier: Tier | ''; groupId: string; parentDeviceId: string | null
  deviceKind: string; hostname: string; model: string; softwareVersion: string }
type Peer = { id: string; label: string; ownership: Ownership }

function createDraft(configuration: DeviceConfiguration | undefined, tier: Draft['tier']): Draft {
  return {
    label: configuration?.label ?? '',
    addresses: configuration?.managementIps.join('\n') ?? '',
    tier,
    groupId: configuration?.groupId ?? '',
    parentDeviceId: configuration?.parentDeviceId ?? null,
    deviceKind: configuration?.deviceKind === 'unknown' ? '' : configuration?.deviceKind ?? '',
    hostname: configuration?.hostname ?? '',
    model: configuration?.model ?? '',
    softwareVersion: configuration?.softwareVersion ?? '',
  }
}

function excludedParents(peers: Peer[], deviceId: string | undefined) {
  const excluded = new Set<string>()
  if (!deviceId) return excluded
  const children = new Map<string, string[]>()
  for (const peer of peers) {
    const parent = peer.ownership.parentDeviceId
    if (!parent) continue
    const siblings = children.get(parent) ?? []
    siblings.push(peer.id)
    children.set(parent, siblings)
  }
  excluded.add(deviceId)
  for (const id of excluded) {
    for (const child of children.get(id) ?? []) excluded.add(child)
  }
  return excluded
}

function parentCandidates(peers: Peer[], excluded: Set<string>, tier: Draft['tier'], groupId: string) {
  if (!tier || tier === 'unknown') return []
  const rank = tiers.findIndex(candidate => candidate.id === tier)
  return peers.filter(peer => {
    const ownership = peer.ownership
    const peerRank = tiers.findIndex(candidate => candidate.id === ownership.tier)
    return !excluded.has(peer.id) && peerRank >= 0 && (
      peerRank < rank || (ownership.tier === tier && ownership.groupId === groupId)
    )
  })
}

export function DeviceEditor({ deviceId, configuration, ownership, groups, peers, deviceTypes, observedIdentity, onSave, onReload, onCancel, onDirtyChange, onBusyChange }: {
  deviceId?: string
  configuration?: DeviceConfiguration
  ownership?: Ownership
  groups: ConfigurationGroup[]
  peers: Peer[]
  deviceTypes: DeviceType[] | null
  observedIdentity?: DeviceIdentity
  onSave: (payload: ConfigurationInput, revision: number | null) => Promise<void>
  onReload?: () => Promise<DeviceConfiguration>
  onCancel: () => void
  onDirtyChange: (dirty: boolean) => void
  onBusyChange: (busy: boolean) => void
}) {
  const editing = !!configuration
  const title = editing ? '编辑设备信息' : '新增设备'
  const [baseline, setBaseline] = useState(() => createDraft(configuration, ownership?.tier ?? ''))
  const [draft, setDraft] = useState(baseline)
  const [revision, setRevision] = useState(configuration?.revision ?? null)
  const [action, setAction] = useState<'saving' | 'loading' | null>(null)
  const [conflict, setConflict] = useState(false)
  const [error, setError] = useState('')
  const excluded = useMemo(() => excludedParents(peers, deviceId), [peers, deviceId])
  const availableGroups = groups.filter(group => group.tier === draft.tier)
  const parents = parentCandidates(peers, excluded, draft.tier, draft.groupId)
  const nameCounts = new Map<string, number>()
  for (const peer of parents) nameCounts.set(peer.label, (nameCounts.get(peer.label) ?? 0) + 1)
  const dirty = JSON.stringify(draft) !== JSON.stringify(baseline)

  useLayoutEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange])

  function changeOwnership(tier: Draft['tier'], groupId: string) {
    const candidates = parentCandidates(peers, excluded, tier, groupId)
    const parentDeviceId = candidates.some(peer => peer.id === draft.parentDeviceId) ? draft.parentDeviceId : null
    setDraft({ ...draft, tier, groupId, parentDeviceId })
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (action || conflict || !dirty) return
    const label = draft.label.trim()
    if (!label || !draft.groupId) {
      setError('请填写设备名称，并选择归属层级和分区。')
      return
    }
    if (draft.parentDeviceId && !parents.some(peer => peer.id === draft.parentDeviceId)) {
      setError('当前上级设备已不可选，请重新选择。')
      return
    }
    const managementIps = draft.addresses.split(/\r?\n/).map(address => address.trim()).filter(Boolean)
    setAction('saving')
    onBusyChange(true)
    setError('')
    try {
      await onSave({ label, managementIps, groupId: draft.groupId, parentDeviceId: draft.parentDeviceId,
        ...(!editing || draft.deviceKind !== baseline.deviceKind ? { deviceKind: draft.deviceKind || null } : {}),
        hostname: draft.hostname.trim() || null,
        model: draft.model.trim() || null, softwareVersion: draft.softwareVersion.trim() || null }, revision)
    } catch (problem) {
      if (onReload && problem instanceof ApiError && problem.status === 409) setConflict(true)
      else setError(problem instanceof Error ? problem.message : '保存失败，请重试。')
    } finally {
      setAction(null)
      onBusyChange(false)
    }
  }

  async function reload() {
    if (!onReload) return
    setAction('loading')
    onBusyChange(true)
    setError('')
    try {
      const current = await onReload()
      const tier = groups.find(group => group.id === current.groupId)?.tier ?? ownership?.tier ?? ''
      const latest = createDraft(current, tier)
      setRevision(current.revision)
      setBaseline(latest)
      setDraft(latest)
      setConflict(false)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : '重新载入失败，请重试。')
    } finally {
      setAction(null)
      onBusyChange(false)
    }
  }

  return <form className="device-editor" aria-label={title} onSubmit={save} aria-busy={!!action}>
    <div className="editor-intro">
      <h2>{title}</h2><p>更改仅记录在设备台账。管理 IP 可留空，每行一个地址。</p>
    </div>
    <fieldset className="editor-fields" disabled={!!action}>
      <label className="editor-field">设备名称
        <input name="label" required value={draft.label} onChange={event => setDraft({ ...draft, label: event.target.value })} />
      </label>
      <label className="editor-field">管理 IP
        <textarea name="managementIps" rows={3} value={draft.addresses}
          onChange={event => setDraft({ ...draft, addresses: event.target.value })} spellCheck={false} />
      </label>
      <div className="editor-ownership">
        <h3>登记属性</h3>
        <label className="editor-field">设备类型
          <select name="deviceKind" value={draft.deviceKind} disabled={!deviceTypes}
            onChange={event => setDraft({ ...draft, deviceKind: event.target.value })}>
            <option value="">未分类</option>
            {draft.deviceKind && !deviceTypes?.some(type => type.id === draft.deviceKind)
              && <option value={draft.deviceKind} disabled>{deviceTypes ? '类型已失效（保留原引用）' : '当前登记类型'}</option>}
            {deviceTypes?.map(type => <option key={type.id} value={type.id}>{type.label}</option>)}
          </select>
        </label>
        <label className="editor-field">主机名
          <input name="hostname" value={draft.hostname} placeholder={observedIdentity?.hostname ? `观测：${observedIdentity.hostname}` : undefined}
            onChange={event => setDraft({ ...draft, hostname: event.target.value })} />
        </label>
        <label className="editor-field">设备型号
          <input name="model" value={draft.model} placeholder={observedIdentity?.model ? `观测：${observedIdentity.model}` : undefined}
            onChange={event => setDraft({ ...draft, model: event.target.value })} />
        </label>
        <label className="editor-field">软件版本
          <input name="softwareVersion" value={draft.softwareVersion}
            placeholder={observedIdentity?.softwareVersion ? `观测：${observedIdentity.softwareVersion}` : undefined}
            onChange={event => setDraft({ ...draft, softwareVersion: event.target.value })} />
        </label>
      </div>
      <div className="editor-ownership">
        <h3>设备归属</h3>
        <label className="editor-field">归属层级
          <select name="tier" required value={draft.tier} onChange={event => {
            const tier = event.target.value as Draft['tier']
            const options = groups.filter(group => group.tier === tier)
            changeOwnership(tier, options.length === 1 ? options[0].id : '')
          }}>
            <option value="">选择层级</option>
            {tiers.filter(tier => groups.some(group => group.tier === tier.id) || draft.tier === tier.id)
              .map(tier => <option key={tier.id} value={tier.id}>{tier.label}</option>)}
          </select>
        </label>
        <label className="editor-field">所属分区
          <select name="groupId" required disabled={!draft.tier} value={draft.groupId}
            onChange={event => changeOwnership(draft.tier, event.target.value)}>
            <option value="">{draft.tier ? '选择分区' : '先选择层级'}</option>
            {draft.groupId && !availableGroups.some(group => group.id === draft.groupId)
              && <option value={draft.groupId}>{ownership?.groupLabel ?? draft.groupId}</option>}
            {availableGroups.map(group => <option key={group.id} value={group.id}>{group.label}</option>)}
          </select>
        </label>
        <label className="editor-field editor-parent">上级设备（可选）
          <select name="parentDeviceId" disabled={!draft.groupId || draft.tier === 'unknown'}
            value={draft.parentDeviceId ?? ''} onChange={event => setDraft({ ...draft, parentDeviceId: event.target.value || null })}>
            <option value="">{draft.tier === 'unknown' ? '待确认分区不设置上级' : '不指定上级'}</option>
            {draft.parentDeviceId && !parents.some(peer => peer.id === draft.parentDeviceId)
              && <option value={draft.parentDeviceId} disabled>原上级已不可选</option>}
            {parents.map(peer => <option key={peer.id} value={peer.id}>
              {peer.label} · {peer.ownership.groupLabel}{(nameCounts.get(peer.label) ?? 0) > 1 ? ` · ${peer.id}` : ''}
            </option>)}
          </select>
        </label>
      </div>
    </fieldset>
    {conflict && <div className="editor-alert" role="alert">
      <p>设备信息已被更新，当前草稿已保留。重新载入会放弃草稿并读取最新版本。</p>
      <button type="button" className="editor-secondary" disabled={!!action} onClick={reload}>
        {action === 'loading' ? '正在载入…' : '重新载入并放弃草稿'}
      </button>
    </div>}
    {error && <p className="editor-alert" role="alert">{error}</p>}
    <div className="editor-actions">
      <button type="button" className="editor-secondary" disabled={!!action} onClick={onCancel}>取消</button>
      <button type="submit" className="editor-primary" disabled={!!action || conflict || !dirty}>
        {action === 'saving' ? '正在保存…' : editing ? '保存设备信息' : '新增设备'}
      </button>
    </div>
  </form>
}
