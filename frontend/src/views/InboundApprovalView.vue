<template>
  <section class="page inbound-page" data-module="inbound_approval">
    <header class="page-head">
      <div>
        <h2>入站核准</h2>
        <p class="page-desc">
          字段资格按发报设备实际型号目录判定：允许字段确认准入后写入时序测点，
          拒绝字段保留实测值与当时的型号目录证据；型号修订不影响在途帧的冻结判定。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="reset-demo" type="button" @click="resetDemo">
          重置演示剧本
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出核准单清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">核准单总数</span>
        <strong class="stat-value">{{ rows.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待处理</span>
        <strong class="stat-value">{{ pendingCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">含拒绝证据</span>
        <strong class="stat-value">{{ abnormalCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">时序采样记录</span>
        <strong class="stat-value">{{ samples.length }}</strong>
      </article>
    </div>

    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>
    <p v-if="infoMessage" class="info-text">{{ infoMessage }}</p>

    <!-- 型号目录与修订 -->
    <section class="panel">
      <h3 class="panel-title">型号目录与字段资格修订</h3>
      <div class="catalog-grid">
        <article v-for="catalog in catalogs" :key="catalog.model" class="catalog-card">
          <header>
            <strong>{{ catalog.model }} 型</strong>
            <span class="muted">{{ catalog.model_name }}</span>
          </header>
          <table class="inner-table">
            <thead>
              <tr><th>目录版本</th><th>状态</th><th>准入字段</th><th>生效时间</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="rev in catalog.revisions" :key="rev.rev">
                <td>{{ rev.rev }}</td>
                <td>
                  <span class="badge" :class="rev.status === '已生效' ? 'badge-ok' : 'badge-draft'">
                    {{ rev.status }}
                  </span>
                </td>
                <td>{{ rev.qualified_fields.join('、') }}</td>
                <td>{{ rev.effective_at ?? '—' }}</td>
                <td>
                  <button
                    v-if="rev.status !== '已生效'"
                    class="link"
                    type="button"
                    :data-testid="`publish-${rev.rev}`"
                    @click="publish(catalog.model, rev.rev)"
                  >
                    发布修订
                  </button>
                  <span v-else class="muted">已准入</span>
                </td>
              </tr>
            </tbody>
          </table>
          <p class="catalog-note">{{ latestNote(catalog) }}</p>
        </article>
      </div>
    </section>

    <!-- 新帧入站 -->
    <section class="panel">
      <h3 class="panel-title">模拟发报（新帧入站）</h3>
      <form class="frame-form" @submit.prevent="submitFrame">
        <label>
          <span>发报设备</span>
          <select v-model="frameForm.device_id" data-testid="frame-device">
            <option v-for="device in deviceOptions" :key="device.device_id" :value="device.device_id">
              {{ device.device_id }}（{{ device.model }} 型 / {{ device.protocol }}）
            </option>
          </select>
        </label>
        <label>
          <span>温度实测值</span>
          <input v-model.number="frameForm.temp" data-testid="frame-temp" type="number" required />
        </label>
        <label>
          <span>压力实测值</span>
          <input v-model.number="frameForm.pressure" data-testid="frame-pressure" type="number" required />
        </label>
        <button class="btn primary" data-testid="frame-submit" type="submit" :disabled="submitting">
          {{ submitting ? '解析中…' : '帧已解析，提交入站核准' }}
        </button>
      </form>
    </section>

    <!-- 核准单列表 -->
    <section class="panel">
      <h3 class="panel-title">入站核准单工作台</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th v-for="column in meta.fields" :key="column">{{ column }}</th>
            <th>当前状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in rows"
            :key="String(row.id)"
            :data-testid="`row-${row.id}`"
            :data-status="String(row.status)"
            :class="{ 'row-abnormal': row.abnormal }"
          >
            <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
            <td>
              <span class="badge" :class="statusBadgeClass(String(row.status))">{{ row.status }}</span>
            </td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`detail-${row.id}`" @click="openDetail(String(row['核准单号']))">
                查看详情
              </button>
            </td>
          </tr>
          <tr v-if="!rows.length">
            <td :colspan="meta.fields.length + 2" class="empty-state">暂无入站核准单</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 详情弹层 -->
    <div v-if="detail" class="modal-backdrop" data-testid="detail-modal" @click.self="detail = null">
      <div class="modal detail-modal">
        <header class="detail-head">
          <h3>核准单 {{ detail.order_id }} 详情</h3>
          <button class="btn ghost" type="button" @click="detail = null">关闭</button>
        </header>

        <section class="detail-block">
          <h4>发报设备与真正准入目录</h4>
          <dl class="detail-grid">
            <div><dt>设备编号</dt><dd>{{ detail.device.device_id }}</dd></div>
            <div><dt>实际型号</dt><dd>{{ detail.device.model }}（{{ detail.device.device_name }}）</dd></div>
            <div><dt>协议类型</dt><dd>{{ detail.protocol }}</dd></div>
            <div><dt>报文帧号</dt><dd>{{ detail.frame_id }}</dd></div>
            <div><dt>到达时间</dt><dd>{{ detail.received_at }}</dd></div>
            <div>
              <dt>真正准入目录</dt>
              <dd><strong>{{ detail.admitted_catalog.rev }}</strong>（准入字段：{{ detail.admitted_catalog.qualified_fields.join('、') }}）</dd>
            </div>
          </dl>
          <p class="raw-hex">原始报文：<code>{{ detail.raw_hex }}</code></p>
        </section>

        <section v-if="detail.revision.draft_rev || detail.revision.published_rev" class="detail-block revision-block">
          <h4>型号修订核对</h4>
          <p class="revision-notice">{{ detail.revision.notice }}</p>
          <ul class="revision-list">
            <li v-if="detail.revision.draft_rev">
              修订草案：{{ detail.revision.draft_rev }}，草案字段：{{ detail.revision.draft_fields.join('、') }}
            </li>
            <li v-if="detail.revision.published_rev">
              已发布修订：{{ detail.revision.published_rev }}；在途帧冻结目录：{{ detail.revision.admitted_rev }}
            </li>
            <li v-if="detail.revision.recheck_fields.length">
              仍需核对字段：<strong>{{ detail.revision.recheck_fields.join('、') }}</strong>
            </li>
          </ul>
        </section>

        <section class="detail-block">
          <h4>服务端字段判定（维护员逐项确认）</h4>
          <table class="inner-table">
            <thead>
              <tr><th>字段</th><th>实测值</th><th>判定</th><th>判定目录</th><th>允许/拒绝依据</th></tr>
            </thead>
            <tbody>
              <tr v-for="decision in detail.field_decisions" :key="decision.field">
                <td>{{ decision.field }}</td>
                <td>{{ decision.actual_value }}</td>
                <td>
                  <span class="badge" :class="decision.decision === '允许' ? 'badge-ok' : 'badge-reject'">
                    {{ decision.decision }}
                  </span>
                </td>
                <td>{{ decision.catalog_rev }}</td>
                <td class="basis-cell">{{ decision.basis }}</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="detail-block">
          <h4>拒绝依据与证据留存</h4>
          <p v-if="!detail.rejected_evidence.length" class="muted">本帧无拒绝字段，全部字段具备准入资格。</p>
          <table v-else class="inner-table">
            <thead>
              <tr><th>拒绝字段</th><th>实际值</th><th>拒绝原因</th><th>判定时型号目录快照</th></tr>
            </thead>
            <tbody>
              <tr v-for="evidence in detail.rejected_evidence" :key="evidence.field">
                <td>{{ evidence.field }}</td>
                <td><strong>{{ evidence.actual_value }}</strong></td>
                <td class="basis-cell">{{ evidence.reason }}</td>
                <td class="snapshot-cell">
                  型号 {{ evidence.catalog_snapshot.model }} /
                  目录 {{ evidence.catalog_snapshot.catalog_rev }} /
                  准入字段 {{ evidence.catalog_snapshot.qualified_fields.join('、') }} /
                  判定时刻 {{ evidence.catalog_snapshot.decided_at }}
                </td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="detail-block">
          <h4>处理时序</h4>
          <ol class="timeline">
            <li v-for="(item, index) in detail.timeline" :key="index">
              <span class="timeline-time">{{ item.at }}</span>
              <span class="timeline-event">{{ item.event }}</span>
              <span class="muted">{{ item.detail }}</span>
            </li>
          </ol>
        </section>

        <section v-if="detail.related_samples.length" class="detail-block">
          <h4>已产生时序采样</h4>
          <table class="inner-table">
            <thead>
              <tr><th>采样编号</th><th>字段</th><th>采样值</th><th>资格目录</th><th>采样时间</th></tr>
            </thead>
            <tbody>
              <tr v-for="sample in detail.related_samples" :key="sample.sample_id">
                <td>{{ sample.sample_id }}</td>
                <td>{{ sample.field }}</td>
                <td>{{ sample.value }}</td>
                <td>{{ sample.qualification_rev }}</td>
                <td>{{ sample.sampled_at }}</td>
              </tr>
            </tbody>
          </table>
        </section>

        <footer v-if="detail.status !== '已入站'" class="detail-actions">
          <button
            v-if="detail.revision.draft_rev || detail.revision.published_rev"
            class="btn"
            data-testid="review-revision"
            type="button"
            @click="reviewRevision"
          >
            核对修订
          </button>
          <button
            v-if="canRecheck"
            class="btn"
            data-testid="recheck-order"
            type="button"
            @click="recheck"
          >
            按生效修订重新核对
          </button>
          <button class="btn primary" data-testid="confirm-order" type="button" @click="confirm">
            确认准入（仅写入允许字段）
          </button>
        </footer>
        <footer v-else class="detail-actions">
          <span class="badge badge-ok">已入站，采样字段：{{ detail.sampled_fields.join('、') || '无' }}</span>
        </footer>
      </div>
    </div>

    <!-- 时序采样总览 -->
    <section class="panel">
      <h3 class="panel-title">时序测点采样记录（仅含核准通过字段）</h3>
      <table class="data-table">
        <thead>
          <tr><th>采样编号</th><th>设备</th><th>型号</th><th>字段</th><th>值</th><th>资格目录</th><th>来源核准单</th><th>采样时间</th></tr>
        </thead>
        <tbody>
          <tr v-for="sample in samples" :key="sample.sample_id" :data-testid="`sample-${sample.sample_id}`">
            <td>{{ sample.sample_id }}</td>
            <td>{{ sample.device_id }}</td>
            <td>{{ sample.model }}</td>
            <td>{{ sample.field }}</td>
            <td>{{ sample.value }}</td>
            <td>{{ sample.qualification_rev }}</td>
            <td>{{ sample.source_order }}</td>
            <td>{{ sample.sampled_at }}</td>
          </tr>
          <tr v-if="!samples.length">
            <td colspan="8" class="empty-state">暂无采样记录，请在核准单详情中确认准入</td>
          </tr>
        </tbody>
      </table>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  confirmInboundOrder,
  downloadEntries,
  fetchInboundCatalogs,
  fetchInboundSamples,
  fetchOrderDetail,
  ingestInboundFrame,
  listEntries,
  moduleMeta,
  publishCatalogRevision,
  recheckInboundOrder,
  resetInboundDemo,
  reviewInboundRevision,
  type ApprovalOrder,
  type Catalog,
  type InboundSample,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const meta = moduleMeta('inbound_approval')
const rows = ref<EntryRow[]>([])
const catalogs = ref<Catalog[]>([])
const samples = ref<InboundSample[]>([])
const detail = ref<ApprovalOrder | null>(null)
const errorMessage = ref('')
const infoMessage = ref('')
const submitting = ref(false)

const frameForm = ref({ device_id: 'DEV-T-01', temp: 18, pressure: 102 })

const pendingCount = computed(() => rows.value.filter((row) => row.pending).length)
const abnormalCount = computed(() => rows.value.filter((row) => row.abnormal).length)
const deviceOptions = computed(() => {
  const seen = new Map<string, { device_id: string; model: string; protocol: string }>()
  for (const row of rows.value) {
    seen.set(String(row['设备编号']), {
      device_id: String(row['设备编号']),
      model: String(row['设备型号']),
      protocol: String(row['协议类型']),
    })
  }
  return [...seen.values()]
})
const canRecheck = computed(() => {
  if (!detail.value) return false
  const published = detail.value.revision.published_rev
  return Boolean(published && published !== detail.value.admitted_catalog.rev)
})

function statusBadgeClass(status: string): string {
  if (status === '已入站') return 'badge-ok'
  if (status === '修订待核对') return 'badge-warn'
  if (status === '已驳回') return 'badge-reject'
  return 'badge-draft'
}

function latestNote(catalog: Catalog): string {
  const effective = catalog.revisions.filter((rev) => rev.status === '已生效')
  const draft = catalog.revisions.find((rev) => rev.status !== '已生效')
  const parts = [`当前生效：${effective.map((rev) => rev.rev).join('、') || '无'}`]
  if (draft) parts.push(`待发布：${draft.rev}（${draft.change_note}）`)
  return parts.join('；')
}

async function reload() {
  errorMessage.value = ''
  try {
    const [listPayload, catalogPayload, samplePayload] = await Promise.all([
      listEntries('inbound_approval'),
      fetchInboundCatalogs(),
      fetchInboundSamples(),
    ])
    rows.value = listPayload.items
    catalogs.value = catalogPayload
    samples.value = samplePayload
    if (!frameForm.value.device_id && deviceOptions.value[0]) {
      frameForm.value.device_id = deviceOptions.value[0].device_id
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '入站核准数据读取失败'
  }
}

async function openDetail(orderId: string) {
  errorMessage.value = ''
  try {
    detail.value = await fetchOrderDetail(orderId)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '核准单详情读取失败'
  }
}

async function refreshDetail() {
  if (!detail.value) return
  detail.value = await fetchOrderDetail(detail.value.order_id)
}

async function resetDemo() {
  errorMessage.value = ''
  infoMessage.value = ''
  try {
    const result = await resetInboundDemo()
    infoMessage.value = result.message
    detail.value = null
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '演示数据重置失败'
  }
}

async function publish(model: string, revId: string) {
  errorMessage.value = ''
  infoMessage.value = ''
  try {
    const result = await publishCatalogRevision(model, revId)
    infoMessage.value = `${result.message}；受影响在途单：${result.affected_orders.join('、') || '无'}`
    await reload()
    await refreshDetail()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '修订发布失败'
  }
}

async function submitFrame() {
  submitting.value = true
  errorMessage.value = ''
  infoMessage.value = ''
  try {
    const result = await ingestInboundFrame(
      frameForm.value.device_id,
      { 温度: frameForm.value.temp, 压力: frameForm.value.pressure },
    )
    infoMessage.value = result.message
    await reload()
    await openDetail(result.order.order_id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '帧入站失败'
  } finally {
    submitting.value = false
  }
}

async function reviewRevision() {
  if (!detail.value) return
  try {
    const result = await reviewInboundRevision(detail.value.order_id)
    infoMessage.value = result.message
    await refreshDetail()
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '修订核对失败'
  }
}

async function recheck() {
  if (!detail.value) return
  try {
    const result = await recheckInboundOrder(detail.value.order_id)
    infoMessage.value = result.message
    await refreshDetail()
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '重新核对失败'
  }
}

async function confirm() {
  if (!detail.value) return
  try {
    const result = await confirmInboundOrder(detail.value.order_id)
    infoMessage.value = result.message
    await refreshDetail()
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '准入确认失败'
  }
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries('inbound_approval')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

onMounted(reload)
</script>
