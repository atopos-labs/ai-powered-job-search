/** Parse the existing API contracts without changing their error copy. */
export async function requestJson(label, { url, options }, {
  strictJson = false,
  rawDetail = false,
  detailFallback = false,
  useDetail = true,
  statusOnly = false,
  ignoreHttpError = false,
  skipSuccessBody = false,
} = {}) {
  const response = await fetch(url, options);
  const fallback = typeof label === 'function' ? label(response.status) : label;
  if (!response.ok && ignoreHttpError) return null;
  if (!response.ok && statusOnly) throw new Error(fallback);
  if (response.ok && skipSuccessBody) return undefined;
  const data = strictJson ? await response.json() : await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = rawDetail ? data.detail : data?.detail;
    const message = rawDetail || typeof detail !== 'object' ? detail : detail?.message || (detailFallback ? detail : undefined);
    const error = new Error((useDetail && message) || fallback);
    error.status = response.status;
    error.detail = detail || fallback;
    throw error;
  }
  return data;
}
