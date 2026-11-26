import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import cytoscape from 'cytoscape'
import type { Core } from 'cytoscape'
import { statusStyles } from './device-status'
import { DesignLinkEditor } from './network-design'
import type { DesignPoint } from './network-design'
import { useDesignSession } from './network-design-session'
import { buildNetworkElements, deviceKey, isVisioLink, linkLabels, networkStyle } from './network-map-model'
import type { NetworkMapData, Relationship } from './network-map-model'

export type { NetworkMapData } from './network-map-model'

function fitGraph(graph: Core) {
  graph.fit(graph.elements(), 24)
  if (graph.zoom() > 1.15) {
    graph.zoom(1.15)
    graph.center()
  }
}

type MapProps = {
  data: NetworkMapData; selected: string | null; onSelect: (id: string) => void; onRefresh: () => void
  onDesignGuardChange: (dirty: boolean, saving: boolean) => void
  deviceTypes: ReadonlyMap<string, string>; typesReady: boolean; onDesignSaved: () => void
  designRefresh: number
}

function CytoscapeGraph({ data, selected, onSelect, onRefresh, onDesignGuardChange, deviceTypes, typesReady, onDesignSaved, designRefresh }: MapProps) {
  const design = useDesignSession(onDesignGuardChange, onDesignSaved, designRefresh)
  const host = useRef<HTMLDivElement>(null)
  const graph = useRef<Core | null>(null)
  const graphActions = useRef({ onSelect, chooseDevice: design.chooseDevice, moveDevice: design.moveDevice, editLink: design.editLink,
    connecting: design.connecting, connectDevices: design.connectDevices })
  const fittedLayout = useRef('')
  const focused = useRef<string | null>(null)
  const focusLink = useRef<string | null>(null)
  const resetViewport = useRef(false)
  const viewGroups = useRef<Set<string> | null>(null)
  const [error, setError] = useState('')
  const [width, setWidth] = useState(0)
  const [showReference, setShowReference] = useState(true)
  const [inspectedId, setInspectedId] = useState<string | null>(null)
  const backboneGroups = () => new Set(data.groups.filter(group => group.tier === 'core' || group.tier === 'edge').map(group => group.id))
  const [open, setOpen] = useState(backboneGroups)
  const selectedGroup = data.groups.find(group => group.deviceIds.includes(selected ?? ''))?.id
  const names = useMemo(() => new Map([
    ...data.devices.map(device => [device.id, device.label] as const),
    ...data.groups.map(group => [`group:${group.id}`, group.label] as const),
  ]), [data.devices, data.groups])
  const layoutWidth = design.draft ? 818 : Math.max(260, Math.min(1050, (width || 860) - 56))
  const layoutKey = `${layoutWidth}:${!!design.draft}`
  const visibleData = useMemo(() => showReference ? data : { ...data, links: data.links.filter(link => !isVisioLink(link)) }, [data, showReference])
  const { elements, visibleLinks, visibleDesignLinks, relations, groupedReferences } = useMemo(() => buildNetworkElements(visibleData, layoutWidth, open, selected,
    design.draft ? { design: design.draft, editable: design.editable, firstEndpoint: design.firstEndpoint } : undefined),
  [visibleData, layoutWidth, open, selected, design.draft, design.editable, design.firstEndpoint])
  const inspectedLink = relations.find(link => link.id === inspectedId) ?? groupedReferences.find(link => link.id === inspectedId)

  useLayoutEffect(() => {
    graphActions.current = { onSelect, chooseDevice: design.chooseDevice, moveDevice: design.moveDevice, editLink: design.editLink,
      connecting: design.connecting, connectDevices: design.connectDevices }
  })

  useEffect(() => {
    if (selectedGroup) setOpen(current => current.has(selectedGroup) ? current : new Set([...current, selectedGroup]))
  }, [selected, selectedGroup])

  useLayoutEffect(() => {
    const container = host.current
    if (!container) return
    let instance: Core
    try {
      instance = cytoscape({
        container, style: networkStyle, layout: { name: 'preset', fit: false },
        minZoom: 0.15, maxZoom: 2.6, autounselectify: true,
      })
    } catch {
      setError('拓扑图组件无法启动。可继续通过设备库浏览设备。')
      return
    }

    graph.current = instance
    instance.on('tap', 'node.device-node', event => {
      const id = event.target.data('deviceId') as string
      const actions = graphActions.current
      if (!actions.chooseDevice(id)) {
        setInspectedId(null)
        actions.onSelect(id)
      }
    })
    let wire: { source: string; origin: DesignPoint; point?: DesignPoint } | undefined
    const previewNode = 'wire-preview:tip'
    instance.on('grab', 'node.device-node', event => {
      if (graphActions.current.connecting) wire = { source: event.target.id(), origin: { ...event.target.position() } }
    })
    instance.on('drag', 'node.device-node', event => {
      if (!wire || wire.source !== event.target.id() || !graphActions.current.connecting) return
      const point = { ...(event.position ?? event.target.position()) }
      wire.point = point
      event.target.position({ ...wire.origin })
      const tip = instance.getElementById(previewNode)
      if (tip.nonempty()) tip.position(point)
      else instance.add([
        { data: { id: previewNode }, position: point, classes: 'draft-wire-anchor', grabbable: false },
        { data: { id: 'wire-preview:edge', source: wire.source, target: previewNode }, classes: 'draft-wire' },
      ])
    })
    instance.on('dragfree', 'node.device-node', event => {
      const actions = graphActions.current
      if (!wire || wire.source !== event.target.id()) {
        if (!actions.connecting) actions.moveDevice(event.target.data('deviceId'), event.target.position())
        return
      }
      const point = event.position ?? wire.point
      event.target.position({ ...wire.origin })
      instance.getElementById(previewNode).remove()
      wire = undefined
      if (!point || !actions.connecting) return
      const target = instance.nodes('.device-node').filter(node => {
        if (node.id() === event.target.id()) return false
        const box = node.boundingBox({ includeLabels: false })
        return point.x >= box.x1 && point.x <= box.x2 && point.y >= box.y1 && point.y <= box.y2
      }).first()
      actions.connectDevices(event.target.data('deviceId'), target.nonempty() ? target.data('deviceId') : undefined)
    })
    instance.on('tap', 'edge.design', event => graphActions.current.editLink(event.target.data('designId')))
    instance.on('tap', 'edge.read-link', event => setInspectedId(event.target.data('linkId')))
    instance.on('mouseover', 'edge.read-link, edge.design', event => event.target.addClass('inspect-hover'))
    instance.on('mouseout', 'edge.read-link, edge.design', event => event.target.removeClass('inspect-hover'))
    instance.on('tap', 'node.zone', event => {
      const id = event.target.data('groupId') as string
      setOpen(current => {
        const next = new Set(current)
        if (next.has(id)) next.delete(id)
        else next.add(id)
        return next
      })
    })

    function resize() {
      if (!container || instance.destroyed()) return
      instance.resize()
      setWidth(container.clientWidth)
    }
    resize()
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(resize)
    observer?.observe(container)
    return () => {
      observer?.disconnect()
      instance.destroy()
      graph.current = null
    }
  }, [])

  useEffect(() => {
    const instance = graph.current
    if (!instance || instance.destroyed()) return
    instance.batch(() => {
      instance.elements().remove()
      instance.add(elements)
    })
    if (fittedLayout.current !== layoutKey) {
      fittedLayout.current = layoutKey
      fitGraph(instance)
      focused.current = null
    }
    const node = selected ? instance.getElementById(deviceKey(selected)) : null
    const key = node?.nonempty() ? `${selected}:${selectedGroup}` : null
    if (node && key && focused.current !== key) {
      instance.zoom(Math.max(instance.zoom(), 0.85))
      instance.center(node)
    }
    focused.current = key
    if (resetViewport.current) {
      fitGraph(instance)
      resetViewport.current = false
    }
    if (focusLink.current) {
      const edge = instance.getElementById(`link:${focusLink.current}`)
      if (edge.nonempty()) instance.fit(edge.connectedNodes().union(edge), 45)
      focusLink.current = null
    }
  }, [elements, layoutKey, selected, selectedGroup])

  useEffect(() => {
    const instance = graph.current
    if (!instance || instance.destroyed()) return
    instance.edges('.inspect-focus').removeClass('inspect-focus')
    if (inspectedId) instance.getElementById(`link:${inspectedId}`).addClass('inspect-focus')
  }, [elements, inspectedId])

  function zoom(factor: number) {
    const instance = graph.current
    if (!instance) return
    instance.zoom({
      level: instance.zoom() * factor,
      renderedPosition: { x: instance.width() / 2, y: instance.height() / 2 },
    })
  }

  const lldpCount = data.links.filter(link => link.type === 'lldp').length
  const ownershipCount = data.links.filter(link => link.type === 'ownership').length
  const hiddenLinks = visibleData.links.length - visibleLinks
  const summary = data.referenceSummary
  const selectedKind = selected ? design.draft?.deviceKinds?.[selected] ?? 'unknown' : 'unknown'
  const invalidKind = selectedKind !== 'unknown' && !deviceTypes.has(selectedKind)

  function revealRelationship(link: Relationship) {
    const endpoints = new Set(link.records.flatMap(record => [record.fromId, record.toId]))
    const actual = link.summary ? relations.find(relation => relation.records.some(record => record.id === link.records[0].id)) : link
    if (!actual) return
    focusLink.current = actual.id
    setInspectedId(actual.id)
    setOpen(current => new Set([...current, ...data.groups.filter(group =>
      group.deviceIds.some(id => endpoints.has(id))).map(group => group.id)]))
  }

  function startDesign() {
    viewGroups.current = open
    setOpen(new Set(data.groups.filter(group => group.tier === 'core' || group.id === selectedGroup).map(group => group.id)))
    setInspectedId(null)
    design.enter()
  }

  function leaveDesign() {
    if (viewGroups.current) setOpen(viewGroups.current)
    setInspectedId(null)
    design.cancel()
  }

  return <section className="network-map" aria-label="园区网络拓扑图">
    <div className="network-map-tools">
      <div className="network-map-legend" aria-label="链路图例">
        <span><i className="network-swatch network-swatch--ownership" aria-hidden="true" />台账归属</span>
        <span><i className="network-swatch" aria-hidden="true" />LLDP 邻接</span>
        {showReference && <>
          <span><i className="network-swatch network-swatch--reference" aria-hidden="true" />原图绑定</span>
          <span><i className="network-swatch network-swatch--inferred" aria-hidden="true" />原图推断</span>
          {!design.enabled && <span><i className="network-swatch network-swatch--aggregate" aria-hidden="true" />分区参考汇总</span>}
        </>}
        {design.enabled && <span><i className="network-swatch network-swatch--design" aria-hidden="true" />设计线</span>}
      </div>
      <div className="network-view-controls" role="group" aria-label="拓扑视图控制">
        <button type="button" aria-label="缩小" onClick={() => zoom(0.8)}>−</button>
        <button type="button" aria-label="放大" onClick={() => zoom(1.25)}>＋</button>
        {!design.enabled && <button type="button" className="network-overview-action" onClick={() => {
          resetViewport.current = true
          setInspectedId(null)
          setOpen(backboneGroups())
        }}>骨干总览</button>}
        <button type="button" onClick={() => { if (graph.current) fitGraph(graph.current) }}>适应全图</button>
        <button type="button" onClick={onRefresh}>刷新状态</button>
        <button type="button" aria-pressed={showReference} onClick={() => {
          if (inspectedLink && isVisioLink(inspectedLink)) setInspectedId(null)
          setShowReference(current => !current)
        }}>原图参考</button>
        {!design.enabled && <button type="button" onClick={startDesign}>设计模式</button>}
      </div>
    </div>
    {design.enabled && <div className="network-design-panel" aria-label="拓扑设计">
      <div className="network-design-actions">
        <strong>拓扑设计</strong>
        <button type="button" className="editor-secondary" aria-pressed={design.connecting}
          disabled={!design.editable || !!design.linkEditor} onClick={design.toggleConnection}>
          {design.connecting ? '取消选端点' : '添加连线'}
        </button>
        {selected && names.has(selected) && design.draft && <label className="design-device-kind">
          设备类型
          <select name="designDeviceKind" aria-label={`${names.get(selected)}设备类型`} disabled={!design.editable || !typesReady}
            value={selectedKind} onChange={event => design.chooseKind(selected, event.target.value)}>
            <option value="unknown">未分类</option>
            {invalidKind && <option value={selectedKind} disabled>{typesReady ? '类型已失效' : '正在读取类型'}</option>}
            {[...deviceTypes].map(([value, label]) => <option value={value} key={value}>{label}</option>)}
          </select>
          {invalidKind && typesReady && <small>原类型引用已保留，可选择新类型。</small>}
        </label>}
        <button type="button" className="editor-secondary" disabled={design.busy === 'save'} onClick={leaveDesign}>
          {design.dirty || design.linkEditor ? '取消设计' : '退出设计'}
        </button>
        <button type="button" className="editor-primary" disabled={!design.editable || !design.dirty || !!design.linkEditor || design.connecting}
          onClick={() => void design.save()}>{design.busy === 'save' ? '正在保存…' : '保存设计'}</button>
      </div>
      <p className="network-map-status" role="status">
        {design.busy === 'load' ? '正在载入拓扑设计…' : design.connecting
          ? design.firstEndpoint ? `已选 ${names.get(design.firstEndpoint) ?? design.firstEndpoint}，请选择对端设备。` : '从一台设备拖到另一台设备，也可依次点击两端。'
          : design.dirty ? '有未保存的设计更改。' : '拖动设备调整位置。点击设计线可编辑属性。'}
      </p>
      {design.conflict && <div className="editor-alert" role="alert">
        <p>设计已被其他操作更新，当前草稿已保留。</p>
        <button type="button" className="editor-secondary" disabled={!!design.busy} onClick={design.reload}>重新载入并放弃草稿</button>
      </div>}
      {design.error && <div className="editor-alert" role="alert">{design.error}
        {!design.draft && <button type="button" className="editor-secondary" disabled={!!design.busy} onClick={design.reload}>重新载入</button>}
      </div>}
      {design.notice && <p className="editor-success" role="status">{design.notice}</p>}
      {design.editable && design.linkEditor && <DesignLinkEditor key={design.linkEditor.id} link={design.linkEditor}
        names={names} persisted={!!design.draft?.links.some(link => link.id === design.linkEditor?.id)}
        onApply={design.applyLink} onRemove={design.removeLink} onCancel={design.cancelLink} />}
      {!!design.draft?.links.length && <details className="design-links-index">
        <summary>设计线 {design.draft.links.length} 条</summary>
        <ul>{design.draft.links.map(link => <li key={link.id}>
          <button type="button" className="ownership-device" disabled={!design.editable} onClick={() => design.editLink(link.id)}>
            {names.get(link.fromId) ?? link.fromId} {link.fromPort} ↔ {names.get(link.toId) ?? link.toId} {link.toPort}
          </button>
        </li>)}</ul>
      </details>}
    </div>}
    {(summary || relations.length > 0) && <div className="network-reference-summary">
      {summary && <span>原图 {summary.bound + summary.inferred} 条参考 · {summary.pending} 条待核对</span>}
      {!!relations.length && <details className="design-links-index relationship-index">
        <summary>全部关系 · {relations.length} 组</summary>
        <ul>{relations.map(link => <li key={link.id}>
          <button type="button" className="ownership-device" onClick={() => revealRelationship(link)}>
            {names.get(link.fromId) ?? link.fromId} ↔ {names.get(link.toId) ?? link.toId} · {isVisioLink(link) ? '原图参考' : linkLabels[link.type]}
            {link.records.length > 1 && ` · ${link.records.length} 条证据`}
          </button>
        </li>)}</ul>
      </details>}
      {showReference && !!data.referenceNotes?.length && <details className="design-links-index relationship-index">
        <summary>原图注记</summary>
        <ul>{data.referenceNotes.map(note => <li key={note.id}>{note.text}</li>)}</ul>
      </details>}
    </div>}
    <div className="network-map-stage">
      <div className="network-flow" ref={host} aria-label={design.enabled
        ? '拓扑设计画布，可拖动设备、选择连线端点或编辑设计线' : '点击分区展开或收起，点击设备查看状态证据'} />
      {inspectedLink && <section className="network-link-evidence" aria-label="链路证据">
      <div><strong>{names.get(inspectedLink.fromId) ?? inspectedLink.fromId} ↔ {names.get(inspectedLink.toId) ?? inspectedLink.toId}</strong>
        <button type="button" className="editor-secondary" onClick={() => setInspectedId(null)}>关闭证据</button></div>
      {inspectedLink.summary && <p>分区参考汇总 · {inspectedLink.records.length} 条
        <button type="button" className="editor-secondary" onClick={() => revealRelationship(inspectedLink)}>展开相关分区</button>
      </p>}
      <ul>{inspectedLink.records.map(record => <li key={record.id}>
        {inspectedLink.summary && <strong>{names.get(record.fromId) ?? record.fromId} ↔ {names.get(record.toId) ?? record.toId} · </strong>}
        {linkLabels[record.type]}{record.label !== linkLabels[record.type] && ` · ${record.label}`}
      </li>)}</ul>
      </section>}
    </div>
    {error && <p className="network-map-status" role="alert">{error}</p>}
    <div className="network-map-legend network-state-legend" aria-label="设备状态图例">
      {Object.values(statusStyles).map(state => <span key={state.label}>
        <i className="network-state-swatch" style={{ background: state.background, borderColor: state.color }} aria-hidden="true" />
        {state.label}
      </span>)}
    </div>
    <p className="network-map-status" role="status">
      {lldpCount ? `已匹配 ${lldpCount} 条 LLDP 邻接` : '暂无已匹配的 LLDP 邻接'}
      {data.pendingNeighborCount > 0 && ` · ${data.pendingNeighborCount} 条邻接待匹配`}
      {!ownershipCount && ' · 暂无上级设备归属关系'}
      {hiddenLinks > 0 && ` · 展开相关分区可查看其余 ${hiddenLinks} 条关系`}
      {design.draft && ` · 可见设计线 ${visibleDesignLinks}/${design.draft.links.length} 条`}
      {!design.enabled && ' · 设计位置和连线在设计模式显示'}
    </p>
  </section>
}

export function NetworkMap(props: MapProps) {
  if (!props.data.devices.length) return <p className="map-message" role="status">暂无可展示的设备，可在设备库新增设备。</p>
  return <CytoscapeGraph {...props} />
}
