import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { request as load } from './api'
import { DeviceEditor } from './device-editor'
import type { ConfigurationInput, DeviceConfiguration, DeviceIdentity, Ownership, RegisteredAttributes } from './device-editor'
import { deviceStatus, observationTime, statusStyles } from './device-status'
import type { DeviceStatus } from './device-status'
import { DeviceTypeEditor, typeLabel, unclassified } from './device-types'
import type { DeviceTypeCatalog } from './device-types'
import type { NetworkMapData } from './network-map'
import { tiers, DeviceOverview, TopologyRecommendations } from './topology'
import type { DeviceArchitecture } from './topology'
import './styles.css'

type Address = { value: string; shapeId: string; duplicate: boolean; association: string }
type Device = RegisteredAttributes & {
  id: string; label: string; addresses: Address[]; source: string
  pageId: string | null; shapeId: string | null; onMap: boolean; ownership: Ownership; status: DeviceStatus
  deviceKindLabel: string | null
  identitySources?: DeviceIdentity
}
type Observation = {
  id: string; source: string; observedAt: string | null
  identity?: { hostname?: string; model?: string; version?: string } | null
  neighbors?: { localPort: string; remoteName: string; remotePort: string }[] | null
}
type Detail = Device & {
  observations: Observation[]
  configuration: DeviceConfiguration
  imported?: { label: string; addresses: Address[] } | null
  subordinates: { id: string; label: string }[]
}

const names = new Intl.Collator('zh-CN', { numeric: true })
const NetworkMap = lazy(async () => ({ default: (await import('./network-map')).NetworkMap }))
type View = 'management' | 'recommendations' | 'network-map' | 'device-types'
const identityFields = { hostname: '主机名', model: '设备型号', softwareVersion: '软件版本' } as const

function observedIdentity(observations: Observation[]): DeviceIdentity {
  return {
    hostname: observations.find(record => record.identity?.hostname)?.identity?.hostname ?? null,
    model: observations.find(record => record.identity?.model)?.identity?.model ?? null,
    softwareVersion: observations.find(record => record.identity?.version)?.identity?.version ?? null,
  }
}

function StatusBadge({ status }: { status: DeviceStatus }) {
  const appearance = statusStyles[status.state]
  return <span className="device-status-badge" data-state={status.state}
    style={{ color: appearance.color, background: appearance.background }}>
    <i aria-hidden="true" />{appearance.label}
  </span>
}

function DeviceDetail({ detail, devices, onSelect, onEdit }: {
  detail: Detail; devices: ReadonlyMap<string, Device>; onSelect: (id: string) => void; onEdit: () => void
}) {
  const { ownership } = detail
  const tier = tiers.find(item => item.id === ownership.tier)
  const parent = ownership.parentDeviceId ? devices.get(ownership.parentDeviceId) : undefined
  const status = deviceStatus(detail.status)
  const historical = detail.observations.filter(observation => observation.identity || observation.neighbors?.length)
  return <>
    <div className="record-heading">
      <h2>{detail.label}</h2>
      <span>{detail.source === '人工新增' ? '人工新增' : detail.onMap ? '已关联底图' : '未关联当前底图'}</span>
      <button type="button" className="editor-secondary record-edit" onClick={onEdit}>编辑设备信息</button>
    </div>
    <section className="record-section registered-device-attributes">
      <h3>设备属性</h3>
      <dl>
        <dt>设备类型</dt><dd>{detail.deviceKindLabel || (detail.configuration.deviceKind && detail.configuration.deviceKind !== 'unknown' ? '类型已失效' : '未分类')}</dd>
        {(Object.keys(identityFields) as (keyof DeviceIdentity)[]).map(field => <div className="identity-field" key={field}>
          <dt>{identityFields[field]}</dt><dd>{detail[field] || '未登记'}
            {detail.identitySources?.[field] && <small className="muted identity-source">{detail.identitySources[field]}</small>}
          </dd>
        </div>)}
      </dl>
      <div className="section-title"><h3>管理 IP</h3></div>
      {detail.addresses.length ? detail.addresses.map(address =>
        <div className="address" key={address.shapeId}>
          <code>{address.value}</code>
          <span className={address.duplicate ? 'notice' : 'muted'}>
            {address.association === 'manual_config' ? '人工登记' : '按 Visio 位置推断'}
            {address.duplicate && ' · IP 重复'}
          </span>
        </div>,
      ) : <p className="muted">暂无管理地址记录。</p>}
    </section>
    <section className="record-section device-status-section">
      <div className="section-title"><h3>设备状态</h3><StatusBadge status={status} /></div>
      <p className="muted">{status.label}</p>
      <dl>
        <dt>观测来源</dt><dd>{status.source || '暂无可用来源'}</dd>
        <dt>观测时间</dt><dd>{status.observedAt
          ? <time dateTime={status.observedAt} title={status.observedAt}>{observationTime(status.observedAt)}</time>
          : observationTime()}</dd>
      </dl>
    </section>
    <section className="record-section">
      <h3>设备归属</h3>
      <dl className="ownership-summary">
        <dt>归属层级</dt><dd>{tier?.label ?? '待确认'}</dd>
        <dt>所属分区</dt><dd>{ownership.groupLabel}</dd>
        <dt>上级设备</dt><dd>{parent
          ? <button type="button" className="ownership-device" onClick={() => onSelect(parent.id)}>{parent.label}</button>
          : ownership.parentDeviceId ? '上级记录暂不可用' : '未指定'}</dd>
      </dl>
      <div className="section-title"><h3>直接下属</h3><span>{detail.subordinates.length} 台</span></div>
      {detail.subordinates.length ? <ul className="ownership-children">
        {detail.subordinates.map(child => <li key={child.id}>
          <button type="button" className="ownership-device" onClick={() => onSelect(child.id)}>{child.label}</button>
        </li>)}
      </ul> : <p className="muted">暂无直接下属设备。</p>}
    </section>
    <section className="record-section">
      <h3>历史设备观测</h3>
      {historical.length ? historical.map(observation => <div className="historical-observation" key={observation.id}>
        <p className="muted evidence-time">{observation.source} · {observationTime(observation.observedAt)}</p>
        {observation.identity && <dl><dt>主机名</dt><dd>{observation.identity.hostname || '—'}</dd>
          <dt>设备型号</dt><dd>{observation.identity.model || '—'}</dd>
          <dt>系统版本</dt><dd>{observation.identity.version || '—'}</dd></dl>}
        {!!observation.neighbors?.length && <>
          <div className="section-title"><h3>LLDP 邻接</h3><span>{observation.neighbors.length} 条</span></div>
          {observation.neighbors.map((neighbor, index) => <div className="neighbor" key={`${neighbor.localPort}:${index}`}>
            <code>{neighbor.localPort}</code>
            <div><strong>{neighbor.remoteName}</strong><span>{neighbor.remotePort}</span></div>
          </div>)}
        </>}
      </div>) : <p className="muted">暂无已导入的设备标识或 LLDP 记录。</p>}
    </section>
    {detail.imported && <section className="record-section">
      <h3>底图证据</h3>
      <dl><dt>来源</dt><dd>{detail.source}</dd>
        <dt>页 / 图元</dt><dd>{detail.pageId} / {detail.shapeId}</dd>
        <dt>原始名称</dt><dd>{detail.imported.label}</dd>
        <dt>原始地址</dt><dd>{detail.imported.addresses.map(address => address.value).join(' · ') || '未记录'}</dd></dl>
    </section>}
  </>
}

function App() {
  const [architecture, setArchitecture] = useState<DeviceArchitecture | null>(null)
  const [architectureError, setArchitectureError] = useState('')
  const [networkMap, setNetworkMap] = useState<NetworkMapData | null>(null)
  const [networkError, setNetworkError] = useState('')
  const [devices, setDevices] = useState<Device[] | null>(null)
  const [catalog, setCatalog] = useState<DeviceTypeCatalog | null>(null)
  const [catalogError, setCatalogError] = useState('')
  const [typeFilter, setTypeFilter] = useState('')
  const [inventoryError, setInventoryError] = useState('')
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const [view, setView] = useState<View>('management')
  const [expanded, setExpanded] = useState<string | null | undefined>(null)
  const [detail, setDetail] = useState<Detail | null>(null)
  const [detailError, setDetailError] = useState('')
  const [overviewRevision, setOverviewRevision] = useState(0)
  const [designRefresh, setDesignRefresh] = useState(0)
  const [editorMode, setEditorMode] = useState<'create' | 'edit' | null>(null)
  const draftDirty = useRef(false)
  const reportDraftDirty = useCallback((dirty: boolean) => { draftDirty.current = dirty }, [])
  const designGuard = useRef({ dirty: false, saving: false })
  const typeGuard = useRef({ dirty: false, saving: false })
  const reportDesignGuard = useCallback((dirty: boolean, saving: boolean) => { designGuard.current = { dirty, saving } }, [])
  const reportTypeGuard = useCallback((dirty: boolean, saving: boolean) => { typeGuard.current = { dirty, saving } }, [])
  const [editorBusy, setEditorBusy] = useState(false)
  const [saved, setSaved] = useState<'created' | 'edited' | null>(null)
  const deviceIndex = useMemo(() => new Map(devices?.map(device => [device.id, device])), [devices])
  const typeLabels = useMemo(() => new Map(catalog?.types.map(type => [type.id, type.label])), [catalog])
  const typeRanks = useMemo(() => new Map(catalog?.types.map((type, index) => [type.id, index])), [catalog])
  const activeFilter = typeFilter === unclassified || typeLabels.has(typeFilter) ? typeFilter : ''
  const visibleDevices = useMemo(() => (devices ?? []).filter(device => {
    const kind = device.deviceKind && typeLabels.has(device.deviceKind) ? device.deviceKind : unclassified
    return !activeFilter || kind === activeFilter
  }).sort((a, b) => (typeRanks.get(a.deviceKind ?? '') ?? typeRanks.size) - (typeRanks.get(b.deviceKind ?? '') ?? typeRanks.size)
    || names.compare(a.label, b.label)), [devices, activeFilter, typeLabels, typeRanks])
  const configurationGroups = architecture?.configurationGroups ?? architecture?.groups ?? []

  useEffect(() => {
    const request = new AbortController()
    setArchitectureError('')
    setInventoryError('')
    setCatalogError('')
    load<DeviceArchitecture>('/api/device-architecture', { signal: request.signal, cache: 'no-store' }).then(setArchitecture)
      .catch((error: Error) => { if (!request.signal.aborted) setArchitectureError(error.message) })
    load<Device[]>('/api/devices', { signal: request.signal, cache: 'no-store' })
      .then(rows => { if (!request.signal.aborted) setDevices(rows.sort((a, b) => names.compare(a.label, b.label))) })
      .catch((error: Error) => { if (!request.signal.aborted) setInventoryError(error.message) })
    load<DeviceTypeCatalog>('/api/device-types', { signal: request.signal, cache: 'no-store' }).then(setCatalog)
      .catch((error: Error) => { if (!request.signal.aborted) setCatalogError(error.message) })
    return () => request.abort()
  }, [overviewRevision])

  useEffect(() => {
    if (view !== 'network-map') return
    const request = new AbortController()
    setNetworkError('')
    load<NetworkMapData>('/api/network-map', { signal: request.signal, cache: 'no-store' }).then(current => {
      if (!request.signal.aborted) setNetworkMap(current)
    })
      .catch((error: Error) => { if (!request.signal.aborted) setNetworkError(error.message) })
    return () => request.abort()
  }, [view, selected, overviewRevision])

  useEffect(() => {
    if (!selected) return
    const request = new AbortController()
    setDetailError('')
    load<Detail>(`/api/devices/${encodeURIComponent(selected)}`, { signal: request.signal, cache: 'no-store' })
      .then(current => { if (!request.signal.aborted) setDetail(current) })
      .catch((error: Error) => { if (!request.signal.aborted) setDetailError(error.message) })
    return () => request.abort()
  }, [selected, overviewRevision])

  function finishEditing() {
    if (editorBusy || (draftDirty.current && !window.confirm('放弃尚未保存的设备修改？'))) return false
    setEditorMode(null)
    draftDirty.current = false
    return true
  }

  function select(id: string) {
    if (id !== selected && !finishEditing()) return
    setView(current => current === 'recommendations' ? 'management' : current)
    setExpanded(undefined)
    if (id === selected) return
    setDetailError('')
    setSaved(null)
    setSelected(id)
  }

  function switchView(next: View) {
    if (view === 'network-map' && next !== view) {
      if (designGuard.current.saving || (designGuard.current.dirty && !window.confirm('离开拓扑图并放弃未保存的设计？'))) return
    }
    if (view === 'device-types' && next !== view) {
      if (typeGuard.current.saving || (typeGuard.current.dirty && !window.confirm('离开设备类型并放弃未保存的更改？'))) return
    }
    if (next === 'network-map' && next !== view) setOverviewRevision(current => current + 1)
    setView(next)
  }

  function applyDetail(updated: Detail) {
    setDetail(updated)
    setDevices(previous => [...(previous ?? []).filter(device => device.id !== updated.id), updated]
      .sort((a, b) => names.compare(a.label, b.label)))
    setExpanded(undefined)
    setOverviewRevision(current => current + 1)
    setDesignRefresh(current => current + 1)
  }

  async function saveConfiguration(id: string | null, payload: ConfigurationInput, revision: number | null) {
    const path = id ? `/api/devices/${encodeURIComponent(id)}/configuration` : '/api/devices'
    const updated = await load<Detail>(path, {
      method: id ? 'PUT' : 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(id ? { ...payload, revision } : payload),
    })
    applyDetail(updated)
    setSelected(updated.id)
    setView(current => current === 'recommendations' ? 'management' : current)
    setDetailError('')
    setEditorMode(null)
    draftDirty.current = false
    setSaved(id ? 'edited' : 'created')
  }

  async function reloadConfiguration(id: string) {
    const current = await load<Detail>(`/api/devices/${encodeURIComponent(id)}`, { cache: 'no-store' })
    applyDetail(current)
    return current.configuration
  }

  const search = query.trim().toLowerCase()
  const matches = visibleDevices.filter(device =>
    device.label.toLowerCase().includes(search) || device.addresses.some(address => address.value.includes(search)),
  )
  const exactAddressMatches = matches.filter(device => device.addresses.some(address => address.value === search))
  const results = exactAddressMatches.length ? exactAddressMatches : matches

  return <>
    <header className="app-header">
      <div className="brand-mark" aria-hidden="true"><i /><i /><i /></div>
      <h1>水果市场网络运维</h1>
      <span className="offline"><i />离线试点
        {import.meta.env.VITE_PANEL_RELEASE && <code className="release-id">版本 {import.meta.env.VITE_PANEL_RELEASE}</code>}
      </span>
    </header>
    <main className={view === 'network-map' ? 'workspace workspace--graph' : 'workspace'}>
      <section className="map-panel" aria-labelledby="map-title">
        <div className="panel-head map-head">
          <h2 id="map-title">网络设备管理</h2>
          <div className="map-mode" role="group" aria-label="网络视图">
            <button type="button" aria-pressed={view === 'management'} onClick={() => switchView('management')}>设备管理</button>
            <button type="button" aria-pressed={view === 'network-map'} onClick={() => switchView('network-map')}>拓扑图</button>
            <button type="button" aria-pressed={view === 'device-types'} onClick={() => switchView('device-types')}>设备类型</button>
            <button type="button" aria-pressed={view === 'recommendations'} onClick={() => switchView('recommendations')}>优化建议</button>
          </div>
        </div>
        <div className="map-scroll">
          {view === 'device-types' ? catalog
            ? <DeviceTypeEditor catalog={catalog} onGuard={reportTypeGuard} onSaved={current => {
              setCatalog(current)
              setOverviewRevision(revision => revision + 1)
            }} />
            : <p className="map-message" role={catalogError ? 'alert' : 'status'}>{catalogError || '正在读取设备类型…'}</p>
            : view === 'recommendations' ? <TopologyRecommendations /> : view === 'network-map'
            ? networkMap ? <>
              {networkError && <p className="map-message" role="alert">拓扑图刷新失败，正在显示上次结果。{networkError}</p>}
              <Suspense fallback={<p className="map-message" role="status">正在加载拓扑组件…</p>}>
                <NetworkMap data={networkMap} selected={selected} onSelect={select} deviceTypes={typeLabels}
                  typesReady={!!catalog && !catalogError} designRefresh={designRefresh}
                  onDesignSaved={() => setOverviewRevision(current => current + 1)}
                  onRefresh={() => {
                    setOverviewRevision(current => current + 1)
                    setDesignRefresh(current => current + 1)
                  }} onDesignGuardChange={reportDesignGuard} />
              </Suspense>
            </> : <p className="map-message" role={networkError ? 'alert' : 'status'}>{networkError || '正在读取拓扑图…'}</p>
            : architecture && devices ? <DeviceOverview architecture={architecture} devices={deviceIndex} selected={selected}
              deviceOrder={visibleDevices.map(device => device.id)} typeLabels={typeLabels}
              expanded={expanded} onExpand={setExpanded} onSelect={select} />
              : <p className="map-message" role={architectureError || inventoryError ? 'alert' : 'status'}>
                {architectureError || inventoryError || '正在读取设备架构…'}
              </p>}
        </div>
        <a href="#inventory-title" className="inventory-jump">
          {editorMode === 'create' ? '查看新增设备表单' : selected ? '查看设备详情' : '搜索设备库'} <span aria-hidden="true">↓</span>
        </a>
      </section>
      <aside className="inventory" aria-labelledby="inventory-title">
        <div className="panel-head inventory-head"><h2 id="inventory-title">设备库</h2>
          <div className="inventory-tools">
            {devices && <span className="inventory-count">{devices.length} 条记录</span>}
            {!selected && !editorMode && <button type="button" className="editor-secondary inventory-create"
              disabled={!devices || !configurationGroups.length} onClick={() => setEditorMode('create')}>＋ 新增设备</button>}
          </div>
        </div>
        {editorMode === 'create' ? <div className="record">
          <button type="button" className="back" disabled={editorBusy} onClick={finishEditing}>← 返回设备列表</button>
          <DeviceEditor key="create" groups={configurationGroups} peers={devices ?? []} deviceTypes={catalogError ? null : catalog?.types ?? null}
            onSave={(payload, revision) => saveConfiguration(null, payload, revision)}
            onCancel={finishEditing} onBusyChange={setEditorBusy} onDirtyChange={reportDraftDirty} />
        </div> : selected ? <div className="record">
          <button className="back" disabled={editorBusy} onClick={() => {
            if (!finishEditing()) return
            if (expanded === undefined) setExpanded(architecture?.groups.find(group => group.deviceIds.includes(selected))?.id ?? null)
            setSaved(null)
            setSelected(null)
          }}>← 返回设备列表</button>
          {saved && <p className="editor-success" role="status">{saved === 'created' ? '设备已新增。' : '设备信息已保存。'}
            {(architectureError || inventoryError) && ' 总览或设备列表刷新失败，请重新载入页面。'}</p>}
          {detail?.id === selected && detailError && <p className="editor-alert" role="alert">设备详情刷新失败，正在显示上次结果。{detailError}</p>}
          {detail?.id === selected ? editorMode === 'edit' ? <DeviceEditor key={detail.id} deviceId={detail.id}
              configuration={detail.configuration} ownership={detail.ownership}
              groups={configurationGroups} peers={devices ?? []} deviceTypes={catalogError ? null : catalog?.types ?? null}
              observedIdentity={observedIdentity(detail.observations)}
              onSave={(payload, revision) => saveConfiguration(detail.id, payload, revision)}
              onReload={() => reloadConfiguration(detail.id)}
              onCancel={finishEditing} onBusyChange={setEditorBusy} onDirtyChange={reportDraftDirty} />
              : <DeviceDetail detail={detail} devices={deviceIndex} onSelect={select}
                onEdit={() => { setSaved(null); setEditorMode('edit') }} />
              : detailError ? <p role="alert">{detailError}</p>
                : <p className="muted" role="status">正在读取设备信息…</p>}
        </div> : <>
          <div className="search-wrap">
            <label className="sr-only" htmlFor="device-search">搜索设备名称或管理 IP</label>
            <input id="device-search" type="search" placeholder="搜索名称或管理 IP" value={query}
              onChange={event => setQuery(event.target.value)}
              onKeyDown={event => { if (event.key === 'Enter' && results.length === 1) select(results[0].id) }} />
            <label className="device-type-filter">设备类型
              <select value={activeFilter} onChange={event => setTypeFilter(event.target.value)}>
                <option value="">全部类型</option>
                {catalog?.types.map(type => <option key={type.id} value={type.id}>{type.label}</option>)}
                <option value={unclassified}>未分类</option>
              </select>
            </label>
          </div>
          <div className="inventory-scroll">
            {inventoryError ? <p className="list-message" role="alert">{inventoryError}</p>
              : !devices ? <p className="list-message" role="status">正在读取设备库…</p>
                : !results.length ? <p className="list-message">没有匹配的设备</p>
                  : <ul className="device-list" aria-label="设备列表">{results.map(device => <li key={device.id}>
                    <button className="device-row" onClick={() => select(device.id)}>
                      <span className="row-icon" aria-hidden="true"><i /><i /></span>
                      <span className="row-content"><strong>{device.label}</strong>
                        <span>{device.addresses.map(address => address.value).join(' · ') || '未记录管理地址'}</span>
                        <span className="row-ownership">{device.ownership.groupLabel} · {device.deviceKindLabel || typeLabel(device.deviceKind, typeLabels)}
                          <StatusBadge status={deviceStatus(device.status)} /></span>
                      </span>
                      {device.addresses.some(address => address.duplicate) && <span className="notice">IP 重复</span>}
                      <span className="chevron" aria-hidden="true">›</span>
                    </button>
                  </li>)}</ul>}
          </div>
        </>}
      </aside>
    </main>
  </>
}

createRoot(document.getElementById('root')!).render(<App />)
