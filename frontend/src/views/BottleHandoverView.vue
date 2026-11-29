<template>
  <section class="page" data-module="bottle_handover">
    <header class="page-head">
      <div>
        <h2>瓶样交接</h2>
        <p class="page-desc">
          验收员交样、实验台刷新水质检测、检验员凭复测回执核对铅封后逐瓶决定能否送测；
          瓶号更正保留原因，同一实物瓶不会出现第二张可读数复测。
        </p>
      </div>
      <form class="filter-bar" @submit.prevent="reload">
        <label class="filter-item">
          <span>验收报告（登记号/委托编号）</span>
          <input v-model="reportRef" data-testid="report-ref" placeholder="如 GV-A9 或 WT-2026-GW-A9" />
        </label>
        <button class="btn primary" data-testid="load" type="submit">载入交接</button>
      </form>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">交接单总数</span>
        <strong class="stat-value">{{ summary?.total ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">可领瓶实物</span>
        <strong class="stat-value">{{ summary?.claimable.length ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">仍挂 K2 的报告</span>
        <strong class="stat-value">{{ summary?.reports_with_k2.length ?? 0 }}</strong>
      </article>
    </div>

    <section class="bottle-forms">
      <form class="bottle-form" data-testid="submit-handover" @submit.prevent="submit">
        <h3>登记交样 / 续办交样</h3>
        <label class="create-field"><span>瓶号</span><input v-model="draft.bottle_no" required /></label>
        <label class="create-field"><span>铅封编号</span><input v-model="draft.seal_no" required /></label>
        <label class="create-field">
          <span>更正类型</span>
          <select v-model="draft.correction_kind">
            <option value="">（初次/续办，不改瓶号）</option>
            <option value="换瓶复测">换瓶复测</option>
            <option value="编号笔误">编号笔误</option>
          </select>
        </label>
        <label class="create-field"><span>原瓶号</span><input v-model="draft.previous_bottle_no" /></label>
        <label class="create-field"><span>更正原因</span><input v-model="draft.correction_reason" /></label>
        <label class="create-field"><span>原封条</span><input v-model="draft['封条证据']" /></label>
        <label class="create-field"><span>双人交样单</span><input v-model="draft['双人交样单']" /></label>
        <button class="btn primary" data-testid="submit-handover-btn" type="submit">提交交样</button>
      </form>

      <form class="bottle-form" data-testid="seal-check" @submit.prevent="checkSeal">
        <h3>凭回执核对铅封</h3>
        <label class="create-field"><span>交接单号</span><input v-model="sealForm.handover_id" required /></label>
        <label class="create-field"><span>回执编号</span><input v-model="sealForm.receipt_no" /></label>
        <label class="create-field"><span>现场铅封编号</span><input v-model="sealForm.seal_no" required /></label>
        <button class="btn primary" data-testid="check-seal-btn" type="submit">核对并判定</button>
      </form>
    </section>

    <table class="data-table">
      <thead>
        <tr>
          <th>交接单号</th><th>报告</th><th>瓶号</th><th>铅封</th><th>回执</th>
          <th>类型/更正</th><th>状态</th><th>可送测</th><th>补正</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in summary?.items ?? []" :key="row.id" :data-testid="`handover-${row.id}`">
          <td>{{ row.交接单号 }}</td>
          <td>{{ row.报告登记号 || row.报告编号 }}</td>
          <td>{{ row.瓶号 }}<span v-if="row.原瓶号" class="muted">（原 {{ row.原瓶号 }}）</span></td>
          <td>{{ row.铅封编号 }}</td>
          <td>{{ row.回执编号 }}</td>
          <td>{{ row.交样类型 }}<span v-if="row.更正类型" class="muted"> / {{ row.更正类型 }}</span></td>
          <td>{{ row.状态 }}</td>
          <td>{{ row.可否送测 === null ? '—' : row.可否送测 ? '可' : '不可' }}</td>
          <td>{{ row.登记号补正?.状态 ?? '无' }}</td>
          <td class="row-actions">
            <button class="link" type="button" @click="act(row, '领瓶')">领瓶</button>
            <button class="link" type="button" @click="act(row, '读数')">读数</button>
            <button class="link" type="button" @click="act(row, '登记号补正')">签补正</button>
            <button class="link" type="button" @click="act(row, '送错退回')">退回</button>
            <button class="link" type="button" @click="act(row, '取消送检')">取消</button>
          </td>
        </tr>
        <tr v-if="!(summary?.items ?? []).length">
          <td colspan="10" class="empty-state">暂无交接记录，先登记交样或载入验收报告</td>
        </tr>
      </tbody>
    </table>

    <footer class="page-foot">
      <span>{{ message }}</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import { fetchHandoverSummary, runHandoverAction, submitHandover } from '@/api/bottle-handover'
import type { HandoverRow, HandoverSummary } from '@/data/types'

const reportRef = ref('GV-A9')
const summary = ref<HandoverSummary | null>(null)
const message = ref('')
const errorMessage = ref('')
const draft = reactive({
  bottle_no: '',
  seal_no: '',
  correction_kind: '',
  previous_bottle_no: '',
  correction_reason: '',
  封条证据: '',
  双人交样单: '',
})
const sealForm = reactive({ handover_id: '', receipt_no: '', seal_no: '' })

async function reload() {
  errorMessage.value = ''
  try {
    summary.value = await fetchHandoverSummary(reportRef.value.trim())
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '瓶样交接读取失败'
  }
}

async function submit() {
  errorMessage.value = ''
  try {
    const result = await submitHandover({ report_id: reportRef.value.trim(), ...draft })
    message.value = result.message
    if (!result.ok) errorMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交样登记失败'
  }
}

async function checkSeal() {
  errorMessage.value = ''
  try {
    const result = await runHandoverAction(sealForm.handover_id, '核对铅封', {
      receipt_no: sealForm.receipt_no,
      seal_no: sealForm.seal_no,
    })
    message.value = result.message
    if (!result.ok) errorMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '核对失败'
  }
}

async function act(row: HandoverRow, action: string) {
  errorMessage.value = ''
  const values: Record<string, string> = {}
  if (action === '读数') {
    const ph = window.prompt('pH值')
    if (!ph) return
    values['pH值'] = ph
  }
  if (action === '送错退回') {
    const reason = window.prompt('送错原因')
    if (!reason) return
    values.reason = reason
  }
  if (action === '登记号补正') {
    values.signer = window.prompt('签收人') ?? ''
  }
  try {
    const result = await runHandoverAction(String(row.id), action, values)
    message.value = result.message
    if (!result.ok) errorMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

onMounted(reload)
</script>
