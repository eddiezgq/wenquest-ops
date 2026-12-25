<script setup>
// Machines and other systems (ADR-0020, 20d): each has its own access token, limited to what it may do and revocable.
// The token is shown once; WenQuest Ops keeps only a hash of it. Every call is logged.
import { ref } from 'vue'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const v = ref(null)
const error = ref('')
const f = ref({ name: '', scopes: [], acts_for: '' })
const fresh = ref(null)
const copied = ref(false)
const open = ref(null)
const calls = ref([])
const note = ref('')
const center = ref(null)
const w = ref({ name: '', url: '', kinds: '' })
const hook = ref(null)              // a webhook just registered, with its secret shown once
const tries = ref({})               // attempts per webhook, when opened
const from = ref({})
const MAILST = { queued: 'Mail queued', sent: 'Mail sent', failed: 'Mail failed', off: 'off' }
const bots = ref(null)
const qb = ref(null)                 // QuickBooks Online (ADR-0035)
const qbPick = ref({})
const qbMsg = ref(new URLSearchParams(location.search).get('quickbooks') || '')
const bf = ref({ name: '', kind: 'wecom', url: '', kinds: [] })
const mail = ref(null)               // email notices (ADR-0040 40b): off by default, the owner turns them on
async function load() {
  try { [v.value, center.value, mail.value] = await Promise.all([api('/api/integrations/tokens'), api('/api/integrations/center'), api('/api/notices/settings')]); bots.value = await api('/api/notices/bots'); qb.value = await api('/api/quickbooks') } catch (e) { error.value = e.message }
}
const errs = (tk) => center.value?.tokens.find((x) => x.id === tk.id)?.errors_7d
async function act(fn) { error.value = ''; try { await fn(); await load() } catch (e) { error.value = e.message } }
const register = () => act(async () => {
  hook.value = await api('/api/integrations/webhooks', { method: 'POST', body: { ...w.value, kinds: w.value.kinds.split(/[\s,]+/).filter(Boolean) } })
  w.value = { name: '', url: '', kinds: '' }
})
const setMail = (on) => act(() => api('/api/notices/settings', { method: 'POST', body: { email_on: on } }))
const qbAct = (path, body) => act(async () => { const r = await api(path, { method: 'POST', body }); qb.value = r; qbPick.value = {}; if (r.result !== undefined) qbMsg.value = '' })
async function qbConnect() { error.value = ''; try { location.href = (await api('/api/quickbooks/connect', { method: 'POST' })).url } catch (e) { error.value = e.message } }
const qbPush = () => qbAct('/api/quickbooks/push', { items: qb.value.to_push.filter((x) => qbPick.value[x.doctype + x.name]).map((x) => ({ doctype: x.doctype, name: x.name })) })
const PAY = { paid: 'green', 'partly paid': 'orange', unpaid: 'gray' }
const addBot = () => act(async () => { await api('/api/notices/bots', { method: 'POST', body: bf.value }); bf.value = { name: '', kind: 'wecom', url: '', kinds: [] } })
const revokeBot = (b) => act(() => api(`/api/notices/bots/${b.id}/revoke`, { method: 'POST' }))
const BOTS = { teams: 'Microsoft Teams', slack: 'Slack', wecom: 'WeCom', dingtalk: 'DingTalk', feishu: 'Feishu' }
const setActive = (x, on) => act(() => api(`/api/integrations/webhooks/${x.id}/active`, { method: 'POST', body: { active: on } }))
const revokeHook = (x) => act(() => api(`/api/integrations/webhooks/${x.id}/revoke`, { method: 'POST', body: { note: note.value } }))
const replay = (x) => act(() => api(`/api/integrations/webhooks/${x.id}/replay`, { method: 'POST', body: { from_event: from.value[x.id] } }))
async function showTries(x) { tries.value = { ...tries.value, [x.id]: tries.value[x.id] ? null : await api(`/api/integrations/webhooks/${x.id}/attempts`) } }
load()
async function create() {
  error.value = ''; copied.value = false
  try {
    fresh.value = await api('/api/integrations/tokens', { method: 'POST', body: f.value })
    f.value = { name: '', scopes: [], acts_for: '' }
    await load()
  } catch (e) { error.value = e.message }
}
async function copy() { try { await navigator.clipboard.writeText(fresh.value.token); copied.value = true } catch { copied.value = false } }
async function show(tk) {
  open.value = open.value === tk.id ? null : tk.id; note.value = ''
  calls.value = open.value ? await api(`/api/integrations/tokens/${tk.id}/calls`) : []
}
async function revoke(tk) {
  error.value = ''
  try { await api(`/api/integrations/tokens/${tk.id}/revoke`, { method: 'POST', body: { note: note.value } }); open.value = null; await load() } catch (e) { error.value = e.message }
}
const when = (s) => (s ? s.slice(0, 16).replace('T', ' ') : '–')
</script>

<template>
  <PageTop :title="t('Integration centre')" />
  <section v-if="center" data-help="integration-center" class="wq-panel mb-5 grid gap-4 p-5 md:grid-cols-4">
    <div><p class="text-sm text-ink-gray-5">{{ t('ERPNext') }}</p>
      <p class="text-base">{{ center.erp ? (center.erp.status === 'ok' ? t('synced {when}', { when: when(center.erp.finished_at) }) : t(center.erp.status || 'never synced')) : t('not installed') }}</p>
      <p v-if="center.erp?.error" class="text-sm text-ink-red-7">{{ center.erp.error }}</p></div>
    <div><p class="text-sm text-ink-gray-5">{{ t('Sign-in with') }}</p><p class="text-base">{{ center.sign_in.length ? center.sign_in.join(', ') : t('password only') }}</p></div>
    <div><p class="text-sm text-ink-gray-5">{{ t('Machines and systems') }}</p><p class="text-base">{{ t('{n} tokens, {m} receivers', { n: center.tokens.filter((x) => x.active).length, m: center.webhooks.filter((x) => x.active).length }) }}</p></div>
    <div><p class="text-sm text-ink-gray-5">{{ t('Interface description') }}</p><a :href="center.openapi" target="_blank" rel="noopener" class="wq-link text-base">OpenAPI (JSON)</a></div>
  </section>
  <p class="mb-4 max-w-3xl text-base text-ink-gray-7">{{ t('An MES, a test bench or a gauge station sends measurements and step results, and reads events, with its own access token.') }}
    {{ t('What it sends waits under') }} <RouterLink to="/quality/inbox" class="wq-link">{{ t('From machines') }}</RouterLink>
    {{ t('until someone accepts it.') }} {{ t('See the') }} <RouterLink to="/help/machines-and-mes" class="wq-link">{{ t('help') }}</RouterLink> {{ t('for the calls.') }}</p>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <section v-if="fresh" data-help="token-once" class="mb-5 rounded-5 border border-outline-amber-3 bg-surface-amber-1 p-5">
    <h2 class="wq-h2">{{ t('Token for {name}', { name: fresh.name }) }}</h2>
    <p class="mb-2 text-sm text-ink-gray-8">{{ t('Copy it into the machine\'s settings now. It is not shown again; if it is lost, revoke it and make a new one.') }}</p>
    <div class="flex flex-wrap items-center gap-2"><code class="break-all rounded-3 bg-surface-white px-3 py-2 font-mono text-sm">{{ fresh.token }}</code>
      <Button size="sm" :label="copied ? t('Copied') : t('Copy')" icon-left="lucide-copy" @click="copy" />
      <Button size="sm" variant="ghost" :label="t('Done')" @click="fresh = null" /></div>
  </section>
  <form v-if="v" data-help="token-new" class="wq-panel mb-5 flex flex-wrap items-end gap-4 p-5" @submit.prevent="create">
    <label class="wq-field">{{ t('Machine or system') }}<input v-model="f.name" class="wq-input w-64" :placeholder="t('Line 1 MES')" maxlength="100"></label>
    <fieldset class="flex flex-col gap-1 text-sm text-ink-gray-8"><legend class="mb-1 text-sm text-ink-gray-6">{{ t('It may') }}</legend>
      <label v-for="(text, k) in v.scopes" :key="k" class="flex items-center gap-2"><input v-model="f.scopes" type="checkbox" :value="k">{{ text }}</label></fieldset>
    <label v-if="f.scopes.some((s) => s.startsWith('mcp:'))" class="wq-field">{{ t('Acts for') }}
      <select v-model="f.acts_for" class="wq-select w-56"><option value="">{{ v.me }}</option><option v-for="p in v.people.filter((x) => x !== v.me)" :key="p">{{ p }}</option></select>
      <span class="text-xs text-ink-gray-5">{{ t('The agent may do only what this person may; its drafts wait for a person to confirm.') }}</span></label>
    <Button type="submit" variant="solid" :label="t('Make a token')" :disabled="!f.name.trim() || !f.scopes.length" />
  </form>
  <section v-if="v" data-help="token-list" class="wq-panel p-5">
    <p v-if="!v.tokens.length" class="wq-muted">{{ t('No machine or system has a token yet.') }}</p>
    <table v-else class="wq-table text-sm"><thead><tr><th>{{ t('Name') }}</th><th>{{ t('May') }}</th><th>{{ t('Token') }}</th><th>{{ t('Made') }}</th><th>{{ t('Last call') }}</th><th>{{ t('Calls') }}</th><th>{{ t('Errors (7 days)') }}</th><th /></tr></thead>
      <tbody><template v-for="tk in v.tokens" :key="tk.id"><tr :class="tk.active ? '' : 'text-ink-gray-5'">
        <td class="font-medium">{{ tk.name }} <Badge v-if="!tk.active" :label="t('revoked')" /></td>
        <td>{{ tk.scopes.join(', ') }}<span v-if="tk.acts_for" class="text-ink-gray-5"> · {{ t('for {who}', { who: tk.acts_for }) }}</span></td><td class="font-mono">{{ tk.prefix }}…</td>
        <td>{{ t('{when} by {who}', { when: when(tk.created_at), who: tk.created_by }) }}</td><td>{{ when(tk.last_used_at) }}</td><td>{{ tk.calls }}</td><td :class="errs(tk) ? 'text-ink-red-7' : ''">{{ errs(tk) ?? '' }}</td>
        <td><Button size="sm" variant="ghost" :label="open === tk.id ? t('Close') : t('Calls')" @click="show(tk)" /></td></tr>
        <tr v-if="open === tk.id"><td colspan="8" class="bg-surface-gray-1">
          <p v-if="!tk.active" class="text-sm">{{ t('Revoked {when} by {who}', { when: when(tk.revoked_at), who: tk.revoked_by }) }}<template v-if="tk.revoke_note">: {{ tk.revoke_note }}</template></p>
          <div v-else class="mb-2 flex flex-wrap items-end gap-2"><label class="wq-field">{{ t('Why revoke') }}<input v-model="note" class="wq-input w-72"></label>
            <Button size="sm" theme="red" :label="t('Revoke')" @click="revoke(tk)" /></div>
          <p v-if="!calls.length" class="text-sm text-ink-gray-5">{{ t('No calls yet.') }}</p>
          <p v-for="(c, i) in calls" :key="i" class="font-mono text-xs">{{ when(c.at) }} {{ c.method }} {{ c.path }} → {{ c.status }}</p></td></tr>
      </template></tbody></table>
  </section>

  <h2 class="wq-h2 mt-8">{{ t('Event receivers (webhooks)') }}</h2>
  <p class="mb-3 max-w-3xl text-base text-ink-gray-7">{{ t('Off unless you register one. Each event is sent to the receiver as JSON, signed with its secret (HMAC-SHA256, header X-WQO-Signature), in order; a failed call is retried after 1 min, 5 min, 30 min, 2 h and 6 h, then given up. Events can be sent again from any one on.') }}</p>
  <section v-if="hook" class="mb-5 rounded-5 border border-outline-amber-3 bg-surface-amber-1 p-5">
    <h3 class="text-base font-semibold">{{ t('Secret for {name}', { name: hook.name }) }}</h3>
    <p class="mb-2 text-sm text-ink-gray-8">{{ t('Put it into the receiver to check the signature. It is not shown again.') }}</p>
    <code class="break-all rounded-3 bg-surface-white px-3 py-2 font-mono text-sm">{{ hook.secret }}</code>
    <Button size="sm" variant="ghost" class="ms-2" :label="t('Done')" @click="hook = null" />
  </section>
  <form v-if="center" data-help="webhook-new" class="wq-panel mb-5 flex flex-wrap items-end gap-4 p-5" @submit.prevent="register">
    <label class="wq-field">{{ t('Receiver') }}<input v-model="w.name" class="wq-input w-48" :placeholder="t('Line 1 MES')"></label>
    <label class="wq-field">{{ t('Address') }}<input v-model="w.url" class="wq-input w-80 font-mono" placeholder="https://mes.example.local/wqo"></label>
    <label class="wq-field">{{ t('Events (empty: all)') }}<input v-model="w.kinds" class="wq-input w-64 font-mono" placeholder="ncr. incoming_lot.released"></label>
    <Button type="submit" variant="solid" :label="t('Register the receiver')" :disabled="!w.name.trim() || !w.url.trim()" />
    <p v-if="center.event_kinds.length" class="w-full text-sm text-ink-gray-5">{{ t('Event kinds so far:') }} <span class="font-mono">{{ center.event_kinds.join(' ') }}</span></p>
  </form>
  <section v-if="center" data-help="webhook-list" class="wq-panel p-5">
    <p v-if="!center.webhooks.length" class="wq-muted">{{ t('No receiver registered: nothing is sent out.') }}</p>
    <div v-for="x in center.webhooks" :key="x.id" class="border-b border-outline-gray-1 py-3 last:border-0" :class="x.revoked_at ? 'text-ink-gray-5' : ''">
      <div class="flex flex-wrap items-center gap-2">
        <span class="font-medium">{{ x.name }}</span><span class="font-mono text-sm">{{ x.url }}</span>
        <Badge v-if="x.revoked_at" :label="t('revoked')" /><Badge v-else-if="!x.active" theme="amber" :label="t('paused')" /><Badge v-else theme="green" :label="t('on')" />
        <span class="text-sm text-ink-gray-6">{{ x.kinds.length ? x.kinds.join(' ') : t('all events') }}</span>
        <span class="ms-auto text-sm">{{ t('{d} sent, {p} waiting, {g} given up', { d: x.delivered, p: x.pending, g: x.gave_up }) }}</span>
      </div>
      <p v-if="x.waiting" class="mt-1 text-sm text-ink-red-7">{{ t('Event {id}: {n} attempts, {err}', { id: x.waiting.event_id, n: x.waiting.attempts, err: x.waiting.last_error || '' }) }}</p>
      <div v-if="!x.revoked_at" class="mt-2 flex flex-wrap items-center gap-2">
        <Button size="sm" :label="x.active ? t('Pause') : t('Turn on')" @click="setActive(x, !x.active)" />
        <input v-model="from[x.id]" class="wq-input h-7 w-28 text-sm" :placeholder="t('from event')"><Button size="sm" :label="t('Send again')" :disabled="!from[x.id]" @click="replay(x)" />
        <Button size="sm" variant="ghost" :label="tries[x.id] ? t('Close') : t('Attempts')" @click="showTries(x)" />
        <Button size="sm" theme="red" variant="ghost" :label="t('Revoke')" @click="revokeHook(x)" />
      </div>
      <p v-for="a in tries[x.id] || []" :key="a.id" class="font-mono text-xs">{{ when(a.at) }} #{{ a.event_id }} {{ a.kind }} → {{ a.status ?? '—' }} {{ a.error }} ({{ a.ms }} ms)</p>
    </div>
  </section>
  <section v-if="mail" data-help="notice-email" class="wq-panel mt-5 p-5">
    <h2 class="mb-2 text-lg font-semibold">{{ t('Email notices') }}</h2>
    <p class="mb-3 max-w-3xl text-base text-ink-gray-6">{{ t('Approvals, reminders and results can also go by email through your own mail server. An email holds only the form name, its number and a link; the form itself is opened here after signing in. Off until the owner turns it on; each person can turn their own emails off.') }}</p>
    <div class="flex flex-wrap items-center gap-3">
      <Badge :theme="mail.email_on ? 'green' : 'gray'" :label="mail.email_on ? t('on') : t('off')" />
      <span class="text-sm">{{ t('Mail server') }}: <span class="font-mono">{{ mail.server || t('not set (WQO_SMTP_HOST)') }}</span></span>
      <Button v-if="mail.can_change" :label="mail.email_on ? t('Turn email off') : t('Turn email on')" @click="setMail(!mail.email_on)" />
    </div>
    <table v-if="mail.log.length" class="wq-table mt-3 text-sm"><thead><tr><th>{{ t('When') }}</th><th>{{ t('Mail to') }}</th><th>{{ t('Number') }}</th><th>{{ t('Status') }}</th><th>{{ t('Error') }}</th></tr></thead>
      <tbody><tr v-for="x in mail.log" :key="x.id"><td>{{ when(x.sent_at || x.created_at) }}</td><td>{{ x.email }}</td><td>{{ x.ref_name }}</td><td>{{ t(MAILST[x.status]) }}</td><td class="text-xs">{{ x.error }}</td></tr></tbody></table>
  </section>
  <section v-if="bots" data-help="notice-bots" class="wq-panel mt-5 p-5">
    <h2 class="mb-2 text-lg font-semibold">{{ t('Chat group bots') }}</h2>
    <p class="mb-3 max-w-3xl text-base text-ink-gray-6">{{ t('Post notices to a group in Teams, Slack, WeCom, DingTalk or Feishu through its incoming-webhook address. Only the kind of notice, the form name, its number, who it waits on and a link are posted; decisions are made here after signing in. None until the owner adds one.') }}</p>
    <form v-if="bots.can_change" class="mb-3 grid gap-2 md:grid-cols-4" @submit.prevent="addBot">
      <label class="wq-field">{{ t('Name') }}<input v-model="bf.name" class="wq-input"></label>
      <label class="wq-field">{{ t('Service') }}<select v-model="bf.kind" class="wq-select"><option v-for="k in bots.kinds" :key="k" :value="k">{{ BOTS[k] }}</option></select></label>
      <label class="wq-field md:col-span-2">{{ t('Webhook address (https://…)') }}<input v-model="bf.url" class="wq-input font-mono" autocomplete="off"></label>
      <div><Button type="submit" variant="solid" :label="t('Add bot')" :disabled="!bf.name.trim() || !bf.url.trim()" /></div>
    </form>
    <p v-if="!bots.bots.length" class="wq-muted">{{ t('No bot: nothing is posted to chat groups.') }}</p>
    <div v-for="b in bots.bots" :key="b.id" class="flex flex-wrap items-center gap-2 border-b border-outline-gray-1 py-2 text-sm last:border-0" :class="b.revoked_at ? 'text-ink-gray-5' : ''">
      <span class="font-medium">{{ b.name }}</span><span>{{ BOTS[b.kind] }}</span><span class="font-mono text-xs">{{ b.address }}</span>
      <Badge v-if="b.revoked_at" :label="t('revoked')" /><Badge v-else theme="green" :label="t('on')" />
      <span>{{ t('sent') }} {{ b.sent }} · {{ t('failed') }} {{ b.failed }} · {{ t('waiting') }} {{ b.queued }}</span>
      <Button v-if="bots.can_change && !b.revoked_at" size="sm" theme="red" :label="t('Revoke')" @click="revokeBot(b)" />
    </div>
  </section>
  <section v-if="qb" data-help="quickbooks" class="wq-panel mt-5 p-5 text-sm">
    <h2 class="mb-2 text-lg font-semibold">QuickBooks Online</h2>
    <p class="mb-3 max-w-3xl text-base text-ink-gray-6">{{ t('Customers, vendors and items come in from QuickBooks when the owner imports them; invoices and bills go to QuickBooks only when the owner sends them; whether they are paid comes back every hour. QuickBooks wins a difference, and the difference is kept below.') }}</p>
    <p v-if="qbMsg" class="mb-2" :class="qbMsg === 'connected' ? 'text-ink-green-6' : 'wq-error'">{{ qbMsg === 'connected' ? t('QuickBooks is connected.') : qbMsg }}</p>
    <p v-if="!qb.configured" class="wq-muted">{{ t('Not set up on this server: the company’s Intuit app goes in WQO_QBO_CLIENT_ID and WQO_QBO_CLIENT_SECRET.') }}</p>
    <div v-else class="flex flex-wrap items-center gap-2">
      <Badge :theme="qb.connected ? 'green' : 'gray'" :label="qb.connected ? t('connected') : t('not connected')" />
      <span v-if="qb.connected">{{ t('Company') }} {{ qb.realm_id }} ({{ qb.env }}) · {{ qb.connected_by }}</span>
      <template v-if="qb.is_owner">
        <Button v-if="!qb.connected" variant="solid" :label="t('Connect QuickBooks')" @click="qbConnect" />
        <template v-else>
          <Button :label="t('Import customers, vendors and items')" @click="qbAct('/api/quickbooks/import')" />
          <Button :label="t('Check payments now')" @click="qbAct('/api/quickbooks/payments')" />
          <Button theme="red" :label="t('Disconnect')" @click="qbAct('/api/quickbooks/disconnect')" />
        </template>
      </template>
    </div>
    <p v-if="qb.result && typeof qb.result === 'object' && !Array.isArray(qb.result)" class="mt-2">{{ t('Imported: {created} new, {updated} changed, {drafts} drafts for ERPNext, {conflicts} differences', qb.result) }}</p>
    <template v-if="qb.connected && qb.has_erp && qb.to_push">
      <h3 class="mb-1 mt-4 font-semibold">{{ t('To send to QuickBooks') }}</h3>
      <p v-if="!qb.to_push.length" class="wq-muted">{{ t('None.') }}</p>
      <table v-else class="wq-table"><thead><tr><th /><th>{{ t('Invoice or bill') }}</th><th>{{ t('Customer or supplier') }}</th><th>{{ t('Date') }}</th><th>{{ t('Total') }}</th><th>{{ t('Not matched yet') }}</th></tr></thead>
        <tbody><tr v-for="x in qb.to_push" :key="x.doctype + x.name">
          <td><input v-model="qbPick[x.doctype + x.name]" type="checkbox" :disabled="!qb.is_owner || x.missing.length > 0"></td>
          <td>{{ x.name }}</td><td>{{ x.party }}</td><td>{{ x.date }}</td><td>{{ x.total }}</td>
          <td class="text-ink-red-6">{{ x.missing.join('; ') }}<span v-if="x.last_error && !x.missing.length">{{ ' ' + t('last try') }}: {{ x.last_error }}</span></td>
        </tr></tbody></table>
      <Button v-if="qb.is_owner && qb.to_push.length" class="mt-2" variant="solid" :label="t('Send the ticked ones')" :disabled="!Object.values(qbPick).some(Boolean)" @click="qbPush" />
    </template>
    <template v-if="qb.pushed.length">
      <h3 class="mb-1 mt-4 font-semibold">{{ t('In QuickBooks') }}</h3>
      <table class="wq-table"><thead><tr><th>{{ t('Invoice or bill') }}</th><th>{{ t('Total') }}</th><th>{{ t('Balance') }}</th><th>{{ t('Payment status') }}</th><th>{{ t('Last checked') }}</th></tr></thead>
        <tbody><tr v-for="x in qb.pushed" :key="x.id"><td>{{ x.name }}</td><td>{{ x.qbo_total ?? x.total }}</td><td>{{ x.balance ?? '—' }}</td><td><Badge v-if="x.pay_status" :theme="PAY[x.pay_status]" :label="t(x.pay_status)" /><span v-else>{{ t('unknown') }}</span></td><td>{{ when(x.checked_at) }}</td></tr></tbody></table>
    </template>
    <template v-if="qb.conflicts.length">
      <h3 class="mb-1 mt-4 font-semibold">{{ t('Differences (QuickBooks wins)') }}</h3>
      <ul><li v-for="x in qb.conflicts" :key="x.id">{{ when(x.at) }} · {{ x.kind }} {{ x.local_key }} · {{ x.field }}: {{ x.local_value }} → {{ x.qbo_value }} <span class="wq-muted">{{ x.note }}</span></li></ul>
    </template>
    <details v-if="qb.log.length" class="mt-3"><summary class="cursor-pointer">{{ t('Log') }}</summary>
      <p v-for="x in qb.log" :key="x.id" class="font-mono text-xs">{{ when(x.at) }} {{ x.ok ? '✓' : '✗' }} {{ x.action }} {{ x.detail }}</p></details>
  </section>
</template>
