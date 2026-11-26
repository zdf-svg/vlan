import { useLayoutEffect, useState } from 'react'
import { ApiError, request } from './api'
import { randomUuid } from './network-design'

export type DeviceType = { id: string; label: string }
export type DeviceTypeCatalog = { revision: number; types: DeviceType[] }
export const unclassified = '__unclassified'

export function typeLabel(id: string | null | undefined, types: ReadonlyMap<string, string>) {
  return id && id !== 'unknown' ? types.get(id) ?? '类型已失效' : '未分类'
}

export function DeviceTypeEditor({ catalog, onSaved, onGuard }: {
  catalog: DeviceTypeCatalog; onSaved: (catalog: DeviceTypeCatalog) => void; onGuard: (dirty: boolean, saving: boolean) => void
}) {
  const [draft, setDraft] = useState(catalog)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [conflict, setConflict] = useState(false)
  const [notice, setNotice] = useState('')
  const changed = JSON.stringify(catalog.types) !== JSON.stringify(draft.types)
  useLayoutEffect(() => onGuard(changed, busy), [changed, busy, onGuard])
  useLayoutEffect(() => () => onGuard(false, false), [onGuard])

  function update(types: DeviceType[]) {
    setDraft({ ...draft, types })
    setNotice('')
  }

  function move(index: number, offset: number) {
    const types = [...draft.types]
    const target = index + offset
    const moved = types[index]
    types[index] = types[target]
    types[target] = moved
    update(types)
  }

  async function submit(reload = false) {
    setBusy(true)
    setError('')
    try {
      const payload = { ...draft, types: draft.types.map(type => ({ ...type, label: type.label.trim() })) }
      const current = await request<DeviceTypeCatalog>('/api/device-types', reload ? { cache: 'no-store' } : {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      })
      setDraft(current)
      onSaved(current)
      setConflict(false)
      setNotice(reload ? '已载入最新类型目录。' : '类型目录已保存。')
    } catch (problem) {
      if (problem instanceof ApiError && problem.status === 409) setConflict(true)
      else setError(problem instanceof Error ? problem.message : '类型目录更新失败。')
    } finally { setBusy(false) }
  }

  return <form className="device-types-editor topology-board" onSubmit={event => { event.preventDefault(); void submit() }}>
    <div className="topology-summary"><div><h3>设备类型</h3><p>此顺序用于设备管理首页。移除类型会保留设备的原引用。</p></div>
      <button type="button" className="editor-secondary" disabled={busy} onClick={() =>
        update([...draft.types, { id: randomUuid(), label: '' }])}>添加类型</button></div>
    <ul>{draft.types.map((type, i) => <li key={type.id}>
      <label className="editor-field"><span className="sr-only">第 {i + 1} 个类型名称</span>
        <input value={type.label} required disabled={busy} onChange={event => update(draft.types.map(row => row.id === type.id
          ? { ...row, label: event.target.value } : row))} /></label>
      <button type="button" className="editor-secondary" disabled={busy || i === 0} onClick={() => move(i, -1)}>上移</button>
      <button type="button" className="editor-secondary" disabled={busy || i === draft.types.length - 1} onClick={() => move(i, 1)}>下移</button>
      <button type="button" className="editor-danger" disabled={busy} onClick={() => update(draft.types.filter(row => row.id !== type.id))}>移除</button>
    </li>)}</ul>
    {error && <p className="editor-alert" role="alert">{error}</p>}
    {conflict && <p className="editor-alert" role="alert">类型目录已变更，当前草稿已保留。 <button type="button" disabled={busy}
      className="editor-secondary" onClick={() => void submit(true)}>重新载入并放弃草稿</button></p>}
    {notice && <p className="editor-success" role="status">{notice}</p>}
    <div className="editor-actions"><button type="submit" className="editor-primary" disabled={busy || conflict || !changed}>保存类型目录</button></div>
  </form>
}
