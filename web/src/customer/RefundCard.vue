<script setup>
import { Wallet } from '@element-plus/icons-vue'
defineProps({
  title: { type: String, required: true },
  status: String,
  tone: String,
  amount: [String, Number],
  id: String,
  order: String,
})
</script>

<template>
  <article class="refund-card" :aria-label="title">
    <header>
      <span class="refund-icon" aria-hidden="true"><Wallet /></span>
      <strong>{{ title }}</strong>
      <span v-if="status" class="refund-status" :data-tone="tone">{{ status }}</span>
    </header>
    <dl v-if="amount != null || order">
      <template v-if="amount != null"><dt>退款金额</dt><dd class="refund-amount">¥{{ Number(amount).toFixed(2) }}</dd></template>
      <template v-if="order"><dt>订单号</dt><dd>{{ order }}</dd></template>
    </dl>
    <div v-if="$slots.default" class="refund-card-body"><slot /></div>
    <details v-if="id"><summary>申请编号</summary><code>{{ id }}</code></details>
  </article>
</template>

<style scoped>
.refund-card{box-sizing:border-box;width:min(100%,400px);min-width:0;background:var(--night-panel, #fff);border:1px solid var(--night-edge, #dcdfda);border-radius:14px;color:var(--night-text, #222824);padding:14px}
.refund-card header{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.refund-icon{display:grid;place-items:center;width:31px;height:31px;border-radius:9px;color:var(--night-accent, #8a3028);background:var(--night-tint, #f9e9e5)}
.refund-icon svg{width:17px;height:17px}
.refund-status{margin-inline-start:auto;border-radius:7px;background:var(--night-raised, #f2f2ef);color:var(--night-muted, #4d554e);padding:4px 8px;font-size:.75rem;font-weight:600}
.refund-status[data-tone=PENDING_REVIEW],.refund-status[data-tone=NEEDS_INFO]{background:var(--night-sand, #faf0de);color:var(--night-amber, #77501b)}
.refund-status[data-tone=APPROVED]{background:var(--night-sage, #e8f0e6);color:var(--night-green, #345941)}
.refund-status[data-tone=REJECTED]{background:var(--night-tint, #faeae7);color:var(--night-accent, #883329)}
dl{display:grid;grid-template-columns:auto minmax(0,1fr);align-items:baseline;gap:8px;margin:12px 0 0;padding-top:12px;border-top:1px solid var(--night-edge, #e6e8e3);font-size:.83rem}
dt,summary{color:var(--night-muted, #59645d)}dd{margin:0;text-align:end;overflow-wrap:anywhere}
.refund-amount{font-size:1.25rem;font-weight:650;font-variant-numeric:tabular-nums}
.refund-card-body{margin-top:12px}
details{margin-top:10px;font-size:.78rem}summary{cursor:pointer;width:max-content}code{display:block;overflow-wrap:anywhere;margin-top:6px;color:var(--night-muted, #454f48)}
</style>
