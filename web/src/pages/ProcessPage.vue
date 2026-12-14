<script setup>
// Curves, process parameters and signals (ADR-0042 §5): what machines send, judged by code; a signal waits for a
// person to decide whether the line stops.
import { computed, ref } from 'vue'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { fmt } from '../format'
import { t } from '../i18n'

const v = ref(null)
const error = ref('')
const curve = ref(null)
const ser = ref(null)
const why = ref({})
const RES = { pass: 'green', fail: 'red', unknown: 'gray' }
const blankW = () => ({ name: '', mode: 'through', x_min: '', x_max: '', y_min: '', y_max: '', enter: 'left', exit: 'right' })
const wf = ref({ item_code: '', operation: '', kind: 'tightening', x_name: 'angle_deg', y_name: 'torque_nm', windows: [blankW()] })

async function act(fn) { error.value = ''; try { await fn() } catch (e) { error.value = e.message } }
const load = () => act(async () => { v.value = await api('/api/process') })
load()
const openCurve = (x) => act(async () => { curve.value = curve.value?.id === x.id ? null : await api(`/api/process/curves/${x.id}`) })
const openSeries = (s) => act(async () => { ser.value = await api(`/api/process/series?item=${encodeURIComponent(s.item_code)}&operation=${encodeURIComponent(s.operation)}&name=${encodeURIComponent(s.name)}`) })
const decide = (s, decision) => act(async () => { v.value = await api(`/api/process/signals/${s.id}/decide`, { method: 'POST', body: { decision, note: why.value[s.id] || '' } }) })
const saveWindows = () => act(async () => {
  const windows = wf.value.windows.map((w) => ({ ...w, name: w.name || undefined, ...(w.mode === 'through' ? {} : { enter: undefined, exit: undefined }) }))
  v.value = await api('/api/process/windows', { method: 'POST', body: { ...wf.value, windows } })
})

// a small plot: 360 x 220, the curve and its windows
const W = 360; const H = 220; const PAD = 28
function scale(points, boxes) {
  const xs = [...points.map((p) => p[0]), ...boxes.flatMap((b) => [b.x_min, b.x_max])]
  const ys = [...points.map((p) => p[1]), ...boxes.flatMap((b) => [b.y_min, b.y_max])]
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
  const sx = (x) => PAD + ((x - x0) / ((x1 - x0) || 1)) * (W - 2 * PAD)
  const sy = (y) => H - PAD - ((y - y0) / ((y1 - y0) || 1)) * (H - 2 * PAD)
  return { sx, sy, x0, x1, y0, y1 }
}
const plot = computed(() => {
  if (!curve.value) return null
  const boxes = curve.value.windows || []
  const s = scale(curve.value.points, boxes)
  const okBy = Object.fromEntries((curve.value.details || []).map((d) => [d.window, d.ok]))
  return { ...s, path: curve.value.points.map((p, i) => `${i ? 'L' : 'M'}${s.sx(p[0]).toFixed(1)},${s.sy(p[1]).toFixed(1)}`).join(' '),
    boxes: boxes.map((b) => ({ ...b, ok: okBy[b.name], x: s.sx(b.x_min), y: s.sy(b.y_max), w: s.sx(b.x_max) - s.sx(b.x_min), h: s.sy(b.y_min) - s.sy(b.y_max) })) }
})
const splot = computed(() => {
  if (!ser.value?.points.length) return null
  const b = ser.value.baseline
  const vals = ser.value.points.map((p) => p.value)
  const lim = b ? [b.center - 3 * b.sigma, b.center + 3 * b.sigma] : []
  const lo = Math.min(...vals, ...lim); const hi = Math.max(...vals, ...lim)
  const n = vals.length
  const sx = (i) => PAD + (i / Math.max(n - 1, 1)) * (W - 2 * PAD)
  const sy = (y) => H - PAD - ((y - lo) / ((hi - lo) || 1)) * (H - 2 * PAD)
  return { sx, sy, path: vals.map((y, i) => `${i ? 'L' : 'M'}${sx(i).toFixed(1)},${sy(y).toFixed(1)}`).join(' '),
    lines: b ? [[b.center, 'center'], [lim[0], 'limit'], [lim[1], 'limit']].map(([y, k]) => ({ y: sy(y), k, label: fmt(y) })) : [] }
})
</script>

<template>
  <PageTop :crumbs="[{ label: t('Quality'), to: '/quality' }]"><template #title>{{ t('Process data') }}</template></PageTop>
  <p class="mb-4 max-w-3xl text-base text-ink-gray-7">{{ t('Curves and process parameters that machines send. Curves are judged against the windows set here; each parameter is checked with the Western Electric rules as it comes in. Whether a signal stops the line is your decision.') }}</p>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <template v-if="v">
    <h2 class="wq-h2">{{ t('Signals') }}</h2>
    <section data-help="process-signals" class="wq-panel mb-6 p-5">
      <p v-if="!v.signals.length" class="wq-muted">{{ t('No signals.') }}</p>
      <div v-for="s in v.signals" :key="s.id" class="border-b border-outline-gray-1 py-2 last:border-0">
        <div class="flex flex-wrap items-center gap-2 text-sm">
          <Badge :theme="s.decision ? 'gray' : 'red'" :label="s.decision ? t(s.decision) : t('open')" />
          <span class="font-medium">{{ s.item_code }} · {{ s.operation }} · {{ s.name }}</span><span>{{ s.text }}</span>
          <span class="text-ink-gray-6">{{ t('machine {m}, tool {tool}', { m: s.machine || '—', tool: s.tool || '—' }) }}</span>
          <span class="ms-auto text-ink-gray-5">{{ s.at.slice(0, 16).replace('T', ' ') }}</span>
        </div>
        <p v-if="s.decision" class="text-sm text-ink-gray-6">{{ s.decided_by }}{{ s.note ? ': ' + s.note : '' }}</p>
        <div v-else-if="v.can_decide" class="mt-1 flex flex-wrap items-center gap-2">
          <input v-model="why[s.id]" class="wq-input h-7 w-72 text-sm" :placeholder="t('What was found, what was done')">
          <Button size="sm" theme="red" :label="t('Stop the line')" @click="decide(s, 'stopped')" />
          <Button size="sm" :label="t('Go on')" @click="decide(s, 'continued')" />
        </div>
      </div>
    </section>

    <div class="grid gap-6 lg:grid-cols-2">
      <section data-help="process-curves" class="wq-panel p-5">
        <h2 class="mb-2 text-lg font-semibold">{{ t('Curves') }}</h2>
        <p v-if="!v.curves.length" class="wq-muted">{{ t('None received.') }}</p>
        <ul class="divide-y divide-outline-gray-1 text-sm">
          <li v-for="x in v.curves" :key="x.id" class="flex flex-wrap items-center gap-2 py-1.5">
            <Badge :theme="RES[x.result]" :label="t(x.result)" /><button class="wq-link" @click="openCurve(x)">{{ x.item_code }} {{ x.serial || x.lot_no }}</button>
            <span>{{ x.operation }} · {{ x.kind }}</span><span class="ms-auto text-ink-gray-5">{{ x.machine }}</span></li></ul>
        <div v-if="plot" class="mt-3">
          <svg :viewBox="`0 0 ${W} ${H}`" class="w-full max-w-md rounded-3 bg-surface-gray-1" role="img" :aria-label="t('Curve and its windows')">
            <rect v-for="b in plot.boxes" :key="b.name" :x="b.x" :y="b.y" :width="b.w" :height="b.h" fill="none" stroke-width="1.5" :stroke="b.ok === false ? '#dc2626' : b.mode === 'avoid' ? '#9ca3af' : '#16a34a'" :stroke-dasharray="b.mode === 'avoid' ? '4 3' : ''" />
            <text v-for="b in plot.boxes" :key="b.name + 't'" :x="b.x + 3" :y="b.y + 12" font-size="10" fill="#4b5563">{{ b.name }}</text>
            <path :d="plot.path" fill="none" stroke="#1d4ed8" stroke-width="1.8" />
            <text :x="PAD" :y="H - 8" font-size="10" fill="#6b7280">{{ curve.x_name }} {{ fmt(plot.x0) }} – {{ fmt(plot.x1) }}</text>
            <text x="4" y="14" font-size="10" fill="#6b7280">{{ curve.y_name }} {{ fmt(plot.y0) }} – {{ fmt(plot.y1) }}</text>
          </svg>
          <ul class="mt-1 text-sm text-ink-red-7"><li v-for="d in (curve.details || []).filter((d) => !d.ok)" :key="d.window">{{ d.why }}</li></ul>
        </div>
      </section>

      <section data-help="process-series" class="wq-panel p-5">
        <h2 class="mb-2 text-lg font-semibold">{{ t('Process parameters') }}</h2>
        <p v-if="!v.series.length" class="wq-muted">{{ t('None received.') }}</p>
        <ul class="text-sm"><li v-for="s in v.series" :key="s.item_code + s.operation + s.name"><button class="wq-link" @click="openSeries(s)">{{ s.item_code }} · {{ s.operation }} · {{ s.name }}</button> <span class="text-ink-gray-5">{{ t('{n} values', { n: s.n }) }} {{ s.unit }}</span></li></ul>
        <div v-if="ser" class="mt-3">
          <p v-if="ser.unknown" class="text-sm text-ink-amber-8">{{ ser.unknown }}</p>
          <p v-else class="text-sm text-ink-gray-6">{{ t('Baseline ({src}): centre {c}, sigma {s}', { src: t(ser.baseline.source), c: fmt(ser.baseline.center), s: fmt(ser.baseline.sigma) }) }}</p>
          <svg v-if="splot" :viewBox="`0 0 ${W} ${H}`" class="w-full max-w-md rounded-3 bg-surface-gray-1" role="img" :aria-label="t('Values against their limits')">
            <g v-for="l in splot.lines" :key="l.k + l.y"><line :x1="PAD" :x2="W - PAD" :y1="l.y" :y2="l.y" :stroke="l.k === 'center' ? '#6b7280' : '#dc2626'" stroke-dasharray="4 3" /><text :x="W - PAD + 2" :y="l.y + 3" font-size="9" fill="#6b7280">{{ l.label }}</text></g>
            <path :d="splot.path" fill="none" stroke="#1d4ed8" stroke-width="1.5" />
            <circle v-for="(p, i) in ser.points" :key="p.id" :cx="splot.sx(i)" :cy="splot.sy(p.value)" :r="p.signal ? 4 : 2" :fill="p.signal ? '#dc2626' : '#1d4ed8'" />
          </svg>
        </div>
      </section>
    </div>

    <h2 class="wq-h2 mt-6">{{ t('Curve windows') }}</h2>
    <ul class="mb-3 text-sm"><li v-for="w in v.windows" :key="w.id">{{ w.item_code }} · {{ w.operation }} · {{ w.kind }}: {{ w.windows.map((x) => `${x.name} ${t(x.mode)}`).join(', ') }} <span class="text-ink-gray-5">({{ w.email }})</span></li></ul>
    <form v-if="v.can_edit" data-help="process-windows" class="wq-panel grid gap-3 p-5" @submit.prevent="saveWindows">
      <div class="flex flex-wrap gap-3">
        <label class="wq-field">{{ t('Item') }}<input v-model="wf.item_code" class="wq-input w-36 font-mono"></label>
        <label class="wq-field">{{ t('Shop operation') }}<input v-model="wf.operation" class="wq-input w-24"></label>
        <label class="wq-field">{{ t('Kind of curve') }}<input v-model="wf.kind" class="wq-input w-36"></label>
        <label class="wq-field">{{ t('X axis') }}<input v-model="wf.x_name" class="wq-input w-32"></label>
        <label class="wq-field">{{ t('Y axis') }}<input v-model="wf.y_name" class="wq-input w-32"></label>
      </div>
      <div v-for="(w, i) in wf.windows" :key="i" class="flex flex-wrap items-end gap-2 text-sm">
        <input v-model="w.name" class="wq-input w-16" :placeholder="`W${i + 1}`">
        <select v-model="w.mode" class="wq-select"><option value="through">{{ t('through') }}</option><option value="end">{{ t('end') }}</option><option value="avoid">{{ t('avoid') }}</option></select>
        <input v-for="k in ['x_min', 'x_max', 'y_min', 'y_max']" :key="k" v-model="w[k]" inputmode="decimal" class="wq-input w-20" :placeholder="k">
        <template v-if="w.mode === 'through'">
          <select v-model="w.enter" class="wq-select" :aria-label="t('comes in across')"><option v-for="s in ['left', 'right', 'top', 'bottom']" :key="s" :value="s">{{ t('in: {side}', { side: t(s) }) }}</option></select>
          <select v-model="w.exit" class="wq-select" :aria-label="t('goes out across')"><option v-for="s in ['left', 'right', 'top', 'bottom']" :key="s" :value="s">{{ t('out: {side}', { side: t(s) }) }}</option></select>
        </template>
        <Button size="sm" variant="ghost" :label="t('Remove')" @click="wf.windows.splice(i, 1)" />
      </div>
      <div class="flex gap-2"><Button :label="t('Add a window')" @click="wf.windows.push(blankW())" /><Button type="submit" variant="solid" :label="t('Set the windows')" /></div>
    </form>
  </template>
</template>
