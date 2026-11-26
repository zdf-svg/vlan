import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ApiError, request } from './api'
import { startDesignLink } from './network-design'
import type { DesignLink, DesignPoint, DeviceKind, NetworkDesign } from './network-design'

const endpoint = '/api/network-design'

export function useDesignSession(onGuardChange: (dirty: boolean, saving: boolean) => void, onSaved: () => void, refresh: number) {
  const [enabled, setEnabled] = useState(false)
  const [session, setSession] = useState<{ baseline: NetworkDesign; draft: NetworkDesign } | null>(null)
  const [busy, setBusy] = useState<'load' | 'save' | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [conflict, setConflict] = useState(false)
  const [loadVersion, setLoadVersion] = useState(0)
  const [connecting, setConnecting] = useState(false)
  const [firstEndpoint, setFirstEndpoint] = useState<string | null>(null)
  const [linkEditor, setLinkEditor] = useState<DesignLink | null>(null)
  const seenRefresh = useRef(refresh)
  const dirty = !!session && session.draft !== session.baseline
  const editable = !!session && !busy && !conflict

  useLayoutEffect(() => {
    onGuardChange(enabled && (dirty || !!linkEditor || !!firstEndpoint), busy === 'save')
  }, [onGuardChange, enabled, dirty, linkEditor, firstEndpoint, busy])

  useLayoutEffect(() => () => onGuardChange(false, false), [onGuardChange])

  useEffect(() => {
    if (seenRefresh.current === refresh) return
    if (!enabled) seenRefresh.current = refresh
    else if (!busy && !dirty && !connecting && !linkEditor && !conflict) {
      seenRefresh.current = refresh
      setLoadVersion(version => version + 1)
    }
  }, [refresh, enabled, busy, dirty, connecting, linkEditor, conflict])

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    setBusy('load')
    setError('')
    request<NetworkDesign>(endpoint, { signal: controller.signal, cache: 'no-store' })
      .then(received => {
        if (controller.signal.aborted) return
        setSession({ baseline: received, draft: received })
        setConflict(false)
        setConnecting(false)
        setFirstEndpoint(null)
        setLinkEditor(null)
      })
      .catch((problem: Error) => { if (!controller.signal.aborted) setError(problem.message) })
      .finally(() => { if (!controller.signal.aborted) setBusy(null) })
    return () => controller.abort()
  }, [enabled, loadVersion])

  function enter() {
    setNotice('')
    setBusy('load')
    setEnabled(true)
  }

  function cancel() {
    if (busy === 'save') return
    setEnabled(false)
    setSession(null)
    setBusy(null)
    setError('')
    setNotice('')
    setConflict(false)
    setConnecting(false)
    setFirstEndpoint(null)
    setLinkEditor(null)
  }

  function toggleConnection() {
    if (!editable || linkEditor) return
    setError('')
    setConnecting(!connecting)
    setFirstEndpoint(null)
  }

  function chooseDevice(id: string) {
    if (!editable || !connecting) return false
    if (!firstEndpoint) {
      setFirstEndpoint(id)
      return true
    }
    if (firstEndpoint === id) {
      setError('请选择另一台设备作为对端。')
      return true
    }
    setError('')
    setLinkEditor(startDesignLink(firstEndpoint, id))
    setConnecting(false)
    setFirstEndpoint(null)
    return true
  }

  function connectDevices(fromId: string, toId?: string) {
    if (!editable || !connecting) return
    if (!toId || toId === fromId) {
      setFirstEndpoint(null)
      setError('请拖到另一台已展开的设备。')
      return
    }
    setError('')
    setLinkEditor(startDesignLink(fromId, toId))
    setConnecting(false)
    setFirstEndpoint(null)
  }

  function changeDraft(update: (draft: NetworkDesign) => NetworkDesign) {
    if (!editable) return
    setNotice('')
    setSession(current => current ? { ...current, draft: update(current.draft) } : current)
  }

  function moveDevice(id: string, point: DesignPoint) {
    const position = { x: Number(point.x.toFixed(2)), y: Number(point.y.toFixed(2)) }
    if (!Number.isFinite(position.x) || !Number.isFinite(position.y)) return
    changeDraft(draft => {
      const previous = draft.positions[id]
      return previous?.x === position.x && previous.y === position.y ? draft
        : { ...draft, positions: { ...draft.positions, [id]: position } }
    })
  }

  function chooseKind(id: string, kind: DeviceKind) {
    changeDraft(draft => ({ ...draft, deviceKinds: { ...draft.deviceKinds, [id]: kind } }))
  }

  function editLink(id: string) {
    if (!editable) return
    const link = session?.draft.links.find(item => item.id === id)
    if (!link) return
    if (linkEditor && linkEditor.id !== id && !window.confirm('放弃当前链路尚未应用的修改？')) return
    setConnecting(false)
    setFirstEndpoint(null)
    setLinkEditor(link)
  }

  function applyLink(link: DesignLink) {
    changeDraft(draft => ({ ...draft, links: draft.links.some(item => item.id === link.id)
      ? draft.links.map(item => item.id === link.id ? link : item) : [...draft.links, link] }))
    setLinkEditor(null)
  }

  function removeLink(id: string) {
    changeDraft(draft => ({ ...draft, links: draft.links.filter(item => item.id !== id) }))
    setLinkEditor(null)
  }

  function reload() {
    setNotice('')
    setLoadVersion(version => version + 1)
  }

  async function save() {
    if (!editable || !dirty || !session || linkEditor || connecting) return
    setBusy('save')
    setError('')
    try {
      const received = await request<NetworkDesign>(endpoint, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(session.draft),
      })
      setSession({ baseline: received, draft: received })
      setConnecting(false)
      setFirstEndpoint(null)
      setNotice('拓扑设计已保存。')
      onSaved()
    } catch (problem) {
      if (problem instanceof ApiError && problem.status === 409) setConflict(true)
      else setError(problem instanceof Error ? problem.message : '保存设计失败，请重试。')
    } finally {
      setBusy(null)
    }
  }

  return { enabled, draft: session?.draft, editable, dirty, busy, error, notice, conflict, connecting, firstEndpoint, linkEditor,
    enter, cancel, toggleConnection, chooseDevice, connectDevices, moveDevice, chooseKind, editLink, applyLink, removeLink,
    cancelLink: () => setLinkEditor(null), reload, save }
}
