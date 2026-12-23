// The standard the quality system pages show (ADR-0017): ISO 9001, ISO 13485 or another pack. Remembered in this
// browser only as a convenience; every page works without it.
import { ref } from 'vue'
import { api } from './api'

const KEY = 'wq-standard'
let saved = ''
try { saved = localStorage.getItem(KEY) || '' } catch { saved = '' }

export const standard = ref(saved || 'iso9001')

let chosen = Boolean(saved)
// nobody has chosen one in this browser: the standard the company adopted, not the first one in the list
export async function theCompanys() {
  if (chosen) return
  try { const used = (await api('/api/qms')).find((s) => s.adopted); if (used && !chosen) standard.value = used.standard } catch { /* the page shows its own error */ }
}

export function setStandard(s) {
  standard.value = s; chosen = true
  try { localStorage.setItem(KEY, s) } catch { /* private window: keep it for this visit only */ }
}
