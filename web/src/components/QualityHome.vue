<script setup>
// The first page of a company whose ERP is not connected (ADR-0063): find a lot, how incoming goods do, what is open,
// what waits. Every figure opens the records behind it.
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Button } from 'frappe-ui'
import { api } from '../api'
import { locale, t } from '../i18n'
import { LIGHT } from '../ui/ovcharts'
import EnvCard from './EnvCard.vue'
import OvChart from './OvChart.vue'

const router = useRouter()
const v = ref(null), error = ref(''), q = ref('')
onMounted(async () => { try { v.value = await api('/api/quality-home') } catch (e) { error.value = e.message } })
const find = () => q.value.trim() && router.push({ path: '/quality/trace', query: { find: q.value.trim() } })
const pc = (x) => (x === null || x === undefined ? '–' : `${Number(x).toLocaleString(locale(), { maximumFractionDigits: 1 })} %`)
const num = (x) => Number(x).toLocaleString(locale())
const mon = (m) => new Date(`${m}-15T12:00:00Z`).toLocaleDateString(locale(), { month: 'short', year: '2-digit', timeZone: 'UTC' })
const chart = computed(() => {
  const m = v.value?.lots.months || []
  const bar = (name, data, color, top) => ({ name, type: 'bar', stack: 'a', barMaxWidth: 34, data, itemStyle: { color, borderRadius: top ? [3, 3, 0, 0] : 0 } })
  return { aria: t('Lots inspected by month, with and without defects'), animationDuration: 700, grid: { left: 36, right: 8, top: 10, bottom: 24 }, tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'category', data: m.map((x) => mon(x.month)), axisTick: { show: false }, axisLine: { lineStyle: { color: '#e7ecf0' } }, axisLabel: { color: '#5d6b78', fontSize: 11 } },
    yAxis: { type: 'value', minInterval: 1, splitNumber: 4, axisLabel: { color: '#5d6b78', fontSize: 11 }, splitLine: { lineStyle: { color: '#e7ecf0' } } },
    series: [bar(t('No defect written down'), m.map((x) => x.lots - x.bad), '#1f7a8c'), bar(t('With defects'), m.map((x) => x.bad), LIGHT.amber, true)] }
})
const worst = computed(() => Math.max(1, ...(v.value?.lots.items || []).map((x) => x.bad)))
const open = computed(() => { const o = v.value.open; return [
  { n: o.ncrs, label: t('Open nonconformances'), to: '/quality' }, { n: o.capas, label: t('Open corrective actions'), to: '/quality?tab=capas' },
  { n: o.complaints, label: t('Open complaints'), to: '/quality/complaints' }, { n: v.value.late.count, label: t('Actions past their date'), to: '/todo', bad: v.value.late.count > 0 }] })
const isoName = (s) => s.toUpperCase().replace('ISO', 'ISO ')
const width = (s, k) => `${(100 * s[k]) / Math.max(1, s.met + s.not_met + s.unknown)}%`
</script>

<template>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <template v-if="v">
    <form data-help="home-find-lot" class="mb-6 flex max-w-3xl flex-wrap items-center gap-2" role="search" @submit.prevent="find">
      <label class="relative grow"><span class="sr-only">{{ t('Lot or item number') }}</span><span class="lucide-search pointer-events-none absolute start-3 top-3 size-5 text-ink-gray-5" aria-hidden="true" />
        <input v-model="q" class="h-11 w-full rounded-3 border border-outline-gray-3 bg-surface-base ps-10 text-lg text-ink-gray-9 placeholder:text-ink-gray-5 focus:border-outline-gray-5" :placeholder="t('Lot or item number: who made it, how it was inspected, who received it')"></label>
      <Button type="submit" size="lg" variant="solid" :disabled="q.trim().length < 2" :label="t('Trace')" /></form>

    <section data-help="home-lots" class="mb-6 grid gap-6 lg:grid-cols-[15rem_1fr]">
      <div>
        <h2 class="text-base font-semibold text-ink-gray-9">{{ t('Incoming goods, last 12 months') }}</h2>
        <p class="qh-big mt-2 text-ink-gray-9">{{ pc(v.lots.share) }}</p>
        <p class="text-base text-ink-gray-7">{{ t('of {n} inspected lots without a defect', { n: num(v.lots.lots) }) }}</p>
        <p v-if="v.lots.share_before !== null" class="mt-1 text-base text-ink-gray-7">{{ t('The 12 months before: {x}', { x: pc(v.lots.share_before) }) }}</p>
        <p v-if="v.lots.undated || v.lots.unread" class="mt-3 text-sm text-ink-gray-6">{{ t('Not counted: {a} lots without a usable date, {b} without a number of defects.', { a: v.lots.undated, b: v.lots.unread }) }}</p>
        <a href="/api/quality-logs/inspection-log.xlsx" class="wq-link mt-3 inline-block text-base" download>{{ t('Inspection log (Excel)') }}</a>
      </div>
      <div v-if="v.lots.lots"><p class="flex gap-4 text-sm text-ink-gray-7"><span class="flex items-center gap-1.5"><i class="size-3 rounded-1" style="background: #1f7a8c" />{{ t('No defect written down') }}</span><span class="flex items-center gap-1.5"><i class="size-3 rounded-1" :style="{ background: LIGHT.amber }" />{{ t('With defects') }}</span></p><OvChart :option="chart" height="220px" /></div>
      <p v-else class="wq-muted">{{ t('No inspections are recorded yet. Bring in your old log, or start with the next delivery.') }}</p>
    </section>

    <ul data-help="home-open" class="mb-6 grid grid-cols-2 border-y border-outline-gray-2 lg:grid-cols-4">
      <li v-for="o in open" :key="o.label" class="py-3 pe-4"><RouterLink :to="o.to" class="group block"><span class="qh-num" :class="o.bad ? 'text-ink-red-7' : 'text-ink-gray-9'">{{ num(o.n) }}</span><span class="ms-2 text-base text-ink-gray-7 group-hover:underline">{{ o.label }}</span></RouterLink></li></ul>

    <EnvCard />

    <div class="mb-6 grid gap-6 lg:grid-cols-2">
      <section v-if="v.lots.suppliers.length" data-help="home-suppliers"><h2 class="mb-2 text-base font-semibold text-ink-gray-9">{{ t('Suppliers') }}</h2>
        <table class="wq-table text-sm"><thead><tr><th>{{ t('Supplier') }}</th><th class="text-right">{{ t('Lots') }}</th><th class="text-right">{{ t('With defects') }}</th><th class="text-right">{{ t('Without') }}</th></tr></thead>
          <tbody><tr v-for="s in v.lots.suppliers" :key="s.name"><td>{{ s.name }}</td><td class="text-right">{{ num(s.lots) }}</td><td class="text-right">{{ num(s.bad) }}</td><td class="text-right">{{ pc(s.share) }}</td></tr></tbody></table></section>
      <section v-if="v.lots.items.length" data-help="home-items"><h2 class="mb-2 text-base font-semibold text-ink-gray-9">{{ t('Items with the most defective lots') }}</h2>
        <ul><li v-for="x in v.lots.items" :key="x.name"><RouterLink :to="{ path: '/quality/trace', query: { find: x.name } }" class="grid grid-cols-[6rem_1fr_6.5rem] items-center gap-3 py-1.5 text-sm text-ink-gray-8 hover:underline"><span class="truncate font-medium">{{ x.name }}</span>
          <span class="h-3 rounded-1 bg-surface-gray-2"><i class="block h-full rounded-1" :style="{ width: `${(100 * x.bad) / worst}%`, background: LIGHT.amber }" /></span><span class="text-right">{{ t('{bad} of {n} lots', { bad: x.bad, n: x.lots }) }}</span></RouterLink></li></ul></section>
    </div>

    <div class="mb-6 grid gap-6 lg:grid-cols-2">
      <section data-help="home-waiting"><h2 class="mb-2 text-base font-semibold text-ink-gray-9">{{ t('Waiting for people') }}</h2>
        <p v-if="!v.waiting.length" class="wq-muted">{{ t('Nothing waits for you.') }}</p>
        <ul class="divide-y divide-outline-gray-1"><li v-for="w in v.waiting" :key="w.kind"><RouterLink :to="w.link" class="flex justify-between py-2 text-base hover:underline" :class="w.urgent ? 'text-ink-red-7' : 'text-ink-gray-8'"><span>{{ t(w.label) }}</span><b class="font-semibold">{{ w.count }}</b></RouterLink></li></ul>
        <ul v-if="v.late.first.length" class="mt-2 divide-y divide-outline-gray-1"><li v-for="x in v.late.first" :key="x.link + x.label"><RouterLink :to="x.link" class="flex justify-between gap-3 py-2 text-base text-ink-red-7 hover:underline"><span class="truncate">{{ x.label }}</span><span class="shrink-0">{{ t('{n} days late', { n: x.value }) }}</span></RouterLink></li></ul></section>
      <section data-help="home-system"><h2 class="mb-2 text-base font-semibold text-ink-gray-9">{{ t('Documents and standard') }}</h2>
        <ul v-if="v.docs" class="mb-4 divide-y divide-outline-gray-1 text-base text-ink-gray-8">
          <li><RouterLink to="/documents" class="flex justify-between py-2 hover:underline"><span>{{ t('Documents in force') }}</span><b class="font-semibold">{{ num(v.docs.in_force) }}</b></RouterLink></li>
          <li v-if="v.docs.to_review"><RouterLink to="/documents" class="flex justify-between py-2 hover:underline"><span>{{ t('Files to look at') }}</span><b class="font-semibold">{{ num(v.docs.to_review) }}</b></RouterLink></li>
          <li><RouterLink to="/documents/control" class="flex justify-between py-2 hover:underline"><span>{{ t('Readings not done yet') }}</span><b class="font-semibold">{{ v.docs.reading_late ? t('{n}, {late} late', { n: v.docs.reading, late: v.docs.reading_late }) : num(v.docs.reading) }}</b></RouterLink></li></ul>
        <RouterLink v-for="s in v.standards" :key="s.standard" to="/system" class="mb-3 block"><p class="mb-1 flex flex-wrap justify-between gap-2 text-sm text-ink-gray-7"><span>{{ t('{standard} control points', { standard: isoName(s.standard) }) }}</span><span>{{ t('{met} met, {not_met} not met, {unknown} unknown', s) }}</span></p>
          <span class="flex h-3 overflow-hidden rounded-1 bg-surface-gray-3"><i class="block h-full" :style="{ width: width(s, 'met'), background: LIGHT.green }" /><i class="block h-full" :style="{ width: width(s, 'not_met'), background: LIGHT.red }" /></span></RouterLink></section>
    </div>
  </template>
</template>

<style scoped>
.qh-big { font-family: 'Barlow Condensed', 'Inter', sans-serif; font-weight: 600; font-size: 4rem; line-height: 1; font-variant-numeric: tabular-nums; }
.qh-num { font-family: 'Barlow Condensed', 'Inter', sans-serif; font-weight: 600; font-size: 2rem; line-height: 1.1; font-variant-numeric: tabular-nums; }
</style>
