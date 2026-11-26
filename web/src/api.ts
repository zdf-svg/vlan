export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

export async function request<T>(path: string, options: RequestInit): Promise<T> {
  const response = await fetch(path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail = body?.detail
    const messages = Array.isArray(detail)
      ? detail.map(item => typeof item?.msg === 'string' ? item.msg : '').filter(Boolean).join('；')
      : typeof detail === 'string' ? detail : ''
    throw new ApiError(messages || `请求失败（${response.status}）`, response.status)
  }
  return response.json()
}
