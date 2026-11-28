<template>
  <section class="page cp-page">
    <header class="page-head">
      <div>
        <h2>控制点占用</h2>
        <p class="page-desc">
          按工程、高程和复测时段查找可用测绘控制点，登记带起终点配对的控制点占用单；
          复测坐标更正后，在提交剖面时确认保留原选点或进入重新占点。
        </p>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">可用控制点</span>
        <strong class="stat-value">{{ availablePoints.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">占用单总数</span>
        <strong class="stat-value">{{ occupancies.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待重新占点</span>
        <strong class="stat-value">{{ staleCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已消耗占用单</span>
        <strong class="stat-value">{{ consumedCount }}</strong>
      </article>
    </div>

    <p v-if="message" :class="['flash', messageOk ? 'ok' : 'error-text']" data-testid="flash-message">
      {{ message }}
    </p>

    <!-- ① 可用控制点筛选 -->
    <div class="panel">
      <h3 class="panel-title">① 查找可用测绘控制点</h3>
      <form class="filter-bar" @submit.prevent="loadAvailable">
        <label class="filter-item">
          <span>工程（项目编号）</span>
          <input v-model="filters.project_code" data-testid="filter-project" placeholder="如 PROJ-0001" required />
        </label>
        <label class="filter-item">
          <span>高程下限(m)</span>
          <input v-model="filters.elevation_min" data-testid="filter-elevation-min" type="number" step="0.01" />
        </label>
        <label class="filter-item">
          <span>高程上限(m)</span>
          <input v-model="filters.elevation_max" data-testid="filter-elevation-max" type="number" step="0.01" />
        </label>
        <label class="filter-item">
          <span>复测时段</span>
          <input v-model="filters.resurvey_period" data-testid="filter-period" placeholder="如 2026-09上旬" />
        </label>
        <label class="filter-item">
          <span>测点编号关键字</span>
          <input v-model="filters.keyword" data-testid="filter-keyword" placeholder="如 SP-A01" />
        </label>
        <button class="btn primary" data-testid="query-available" type="submit">查询控制点</button>
        <button class="btn ghost" type="button" @click="resetFilters">重置条件</button>
      </form>

      <table class="data-table">
        <thead>
          <tr>
            <th>测点编号</th>
            <th>所属项目</th>
            <th>坐标X(m)</th>
            <th>坐标Y(m)</th>
            <th>高程(m)</th>
            <th>坐标参考批次</th>
            <th>复测时段</th>
            <th>当前版本</th>
            <th>占用状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="point in availablePoints" :key="point.point_id" :data-testid="`point-row-${point.point_id}`">
            <td>{{ point.测点编号 }}</td>
            <td>{{ point.所属项目 }}</td>
            <td>{{ point['坐标X(m)'] }}</td>
            <td>{{ point['坐标Y(m)'] }}</td>
            <td>{{ point['高程(m)'] }}</td>
            <td>{{ point.坐标参考批次 }}</td>
            <td>{{ point.复测时段 }}</td>
            <td>v{{ point.当前版本号 }}</td>
            <td>
              <span :class="['tag', point.占用状态 === '可用' ? 'tag-ok' : 'tag-busy']">
                {{ point.占用状态 }}
              </span>
            </td>
            <td class="row-actions">
              <button class="link" type="button" @click="pickStart(point)">选为起点</button>
              <button class="link" type="button" @click="pickEnd(point)">选为终点</button>
              <button class="link" type="button" @click="openVersions(point)">坐标版本</button>
              <button class="link" type="button" @click="openResurvey(point)">复测更正</button>
            </td>
          </tr>
          <tr v-if="!availablePoints.length">
            <td colspan="10" class="empty-state">输入工程编号后查询可用控制点</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- ② 占用单申请 -->
    <div class="panel">
      <h3 class="panel-title">② 登记控制点占用单（起终点配对）</h3>
      <form class="occupancy-form" @submit.prevent="submitOccupancy">
        <label class="filter-item">
          <span>工程</span>
          <input v-model="occupancyForm.project_code" data-testid="occ-project" required />
        </label>
        <label class="filter-item">
          <span>剖面（待编绘）</span>
          <select v-model="occupancyForm.profile_id" data-testid="occ-profile" required>
            <option value="" disabled>请选择剖面</option>
            <option v-for="profile in profiles" :key="profile.id" :value="profile.id">
              {{ profile.剖面编号 }}（{{ profile.status }}）
            </option>
          </select>
        </label>
        <label class="filter-item">
          <span>起点</span>
          <input :value="endpointLabel(occupancyForm.start_point_id)" data-testid="occ-start" readonly placeholder="从上方表选起点" />
        </label>
        <label class="filter-item">
          <span>终点</span>
          <input :value="endpointLabel(occupancyForm.end_point_id)" data-testid="occ-end" readonly placeholder="从上方表选终点" />
        </label>
        <label class="filter-item">
          <span>申请人</span>
          <input v-model="occupancyForm.applicant" data-testid="occ-applicant" required />
        </label>
        <label class="filter-item">
          <span>申请幂等键（可空）</span>
          <input v-model="occupancyForm.request_id" data-testid="occ-request-id" placeholder="同键重复提交只登记一次" />
        </label>
        <button class="btn primary" data-testid="submit-occupancy" type="submit">提交占用申请</button>
      </form>
      <p class="rule-hint">
        规则：仅可占用本工程测点（另一工程同号测点拒绝）；起终点须属同一坐标参考批次；
        同一剖面一次只有一套起终点生效；并发重复提交只登记一次端点占用。
      </p>
    </div>

    <!-- ③ 占用单列表与重新占点 -->
    <div class="panel">
      <div class="panel-head">
        <h3 class="panel-title">③ 控制点占用单</h3>
        <button class="btn ghost" type="button" @click="loadOccupancies">刷新</button>
      </div>
      <table class="data-table">
        <thead>
          <tr>
            <th>占用单编号</th>
            <th>工程</th>
            <th>剖面</th>
            <th>起点（版本/批次）</th>
            <th>终点（版本/批次）</th>
            <th>申请人</th>
            <th>状态</th>
            <th>重新占点原因</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in occupancies" :key="item.id" :data-testid="`occupancy-row-${item.id}`">
            <td>{{ item.占用单编号 }}</td>
            <td>{{ item.所属项目 }}</td>
            <td>{{ item.剖面编号 }}</td>
            <td>{{ endpointText(item.起点快照) }}</td>
            <td>{{ endpointText(item.终点快照) }}</td>
            <td>{{ item.申请人 }}</td>
            <td>
              <span :class="['tag', statusClass(item.状态)]">{{ item.状态 }}</span>
            </td>
            <td class="reason-cell">{{ item.重新占点原因 || '—' }}</td>
            <td class="row-actions">
              <button
                v-if="item.待重新占点"
                class="link"
                type="button"
                data-testid="reoccupy-btn"
                @click="openReoccupy(item)"
              >
                重新占点
              </button>
              <button
                v-if="item.状态 !== '已作废'"
                class="link danger"
                type="button"
                @click="onVoid(item)"
              >
                作废
              </button>
            </td>
          </tr>
          <tr v-if="!occupancies.length">
            <td colspan="9" class="empty-state">暂无占用单</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- ④ 剖面提交核对 -->
    <div class="panel">
      <h3 class="panel-title">④ 剖面提交核对（按实选坐标确认保留或重新占点）</h3>
      <form class="filter-bar" @submit.prevent="runCheck">
        <label class="filter-item">
          <span>剖面</span>
          <select v-model="checkProfileId" data-testid="check-profile" required>
            <option value="" disabled>请选择剖面</option>
            <option v-for="profile in allProfiles" :key="profile.id" :value="profile.id">
              {{ profile.剖面编号 }}（{{ profile.所属项目 }} / {{ profile.status }}）
            </option>
          </select>
        </label>
        <button class="btn primary" data-testid="run-check" type="submit">核对实选坐标</button>
      </form>

      <div v-if="checkResult" class="check-result" data-testid="check-result">
        <p :class="checkResult.can_submit ? 'ok' : 'error-text'">
          {{ checkResult.can_submit ? '✔ ' : '✖ ' }}{{ checkResult.message }}
        </p>
        <p class="rule-hint">
          占用单：{{ checkResult.占用单编号 || '—' }}（{{ checkResult.占用单状态 || '—' }}）｜
          重新占用资格：{{ checkResult.重新占用资格 ? '具备' : '不具备' }}
        </p>
        <table class="data-table">
          <thead>
            <tr>
              <th>端点</th>
              <th>测点</th>
              <th>占用时版本</th>
              <th>占用时批次/坐标</th>
              <th>当前版本</th>
              <th>当前批次/坐标</th>
              <th>坐标/批次变更</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="endpoint in checkResult.endpoints" :key="endpoint.端点">
              <td>{{ endpoint.端点 }}</td>
              <td>{{ endpoint.测点编号 }}</td>
              <td>v{{ endpoint.占用时版本号 }}</td>
              <td>{{ endpoint.占用时坐标批次 }}<br /><small>{{ endpoint.占用时坐标 }}</small></td>
              <td>v{{ endpoint.当前版本号 }}</td>
              <td>{{ endpoint.当前坐标批次 }}<br /><small>{{ endpoint.当前坐标 }}</small></td>
              <td>
                <span :class="['tag', endpoint.坐标是否变更 ? 'tag-busy' : 'tag-ok']">
                  坐标{{ endpoint.坐标是否变更 ? '已变更' : '一致' }}
                </span>
                <span :class="['tag', endpoint.批次是否变更 ? 'tag-busy' : 'tag-ok']" style="margin-left: 4px">
                  批次{{ endpoint.批次是否变更 ? '已变更' : '一致' }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 坐标版本弹窗 -->
    <div v-if="versionsModal.point" class="modal-backdrop" @click.self="versionsModal.open = false">
      <div class="modal">
        <h3>{{ versionsModal.point.测点编号 }} 坐标版本</h3>
        <table class="data-table">
          <thead>
            <tr><th>版本</th><th>坐标X/Y/高程</th><th>参考批次</th><th>复测时段</th><th>来源</th></tr>
          </thead>
          <tbody>
            <tr v-for="version in versionsModal.versions" :key="version.id">
              <td>v{{ version.版本号 }}</td>
              <td>{{ version['坐标X(m)'] }} / {{ version['坐标Y(m)'] }} / {{ version['高程(m)'] }}</td>
              <td>{{ version.坐标参考批次 }}</td>
              <td>{{ version.复测时段 }}</td>
              <td>{{ version.来源 }}</td>
            </tr>
          </tbody>
        </table>
        <div class="page-actions"><button class="btn" type="button" @click="versionsModal.open = false">关闭</button></div>
      </div>
    </div>

    <!-- 复测更正弹窗 -->
    <div v-if="resurveyModal.point" class="modal-backdrop" @click.self="resurveyModal.point = null">
      <form class="modal" @submit.prevent="submitResurvey">
        <h3>复测更正：{{ resurveyModal.point.测点编号 }}（{{ resurveyModal.point.所属项目 }}）</h3>
        <p class="rule-hint">当前 v{{ resurveyModal.point.当前版本号 }}，登记后生成新版本并评估已占用快照。</p>
        <label class="create-field"><span>坐标X(m)</span><input v-model="resurveyModal.form.coord_x" required /></label>
        <label class="create-field"><span>坐标Y(m)</span><input v-model="resurveyModal.form.coord_y" required /></label>
        <label class="create-field"><span>高程(m)</span><input v-model="resurveyModal.form.elevation" required /></label>
        <label class="create-field"><span>坐标参考批次</span><input v-model="resurveyModal.form.coord_batch" required /></label>
        <label class="create-field"><span>复测时段</span><input v-model="resurveyModal.form.resurvey_period" required /></label>
        <label class="create-field"><span>备注</span><input v-model="resurveyModal.form.remark" /></label>
        <div class="page-actions">
          <button class="btn" type="button" @click="resurveyModal.point = null">取消</button>
          <button class="btn primary" data-testid="submit-resurvey" type="submit">登记复测版本</button>
        </div>
      </form>
    </div>

    <!-- 重新占点弹窗 -->
    <div v-if="reoccupyModal.item" class="modal-backdrop" @click.self="reoccupyModal.item = null">
      <form class="modal" @submit.prevent="submitReoccupy">
        <h3>重新占点：{{ reoccupyModal.item.占用单编号 }}</h3>
        <p class="error-text">{{ reoccupyModal.item.重新占点原因 }}</p>
        <label class="create-field">
          <span>起点测点id（须与终点同批次）</span>
          <input v-model="reoccupyModal.form.start_point_id" type="number" required />
        </label>
        <label class="create-field">
          <span>终点测点id（须与起点同批次）</span>
          <input v-model="reoccupyModal.form.end_point_id" type="number" required />
        </label>
        <label class="create-field"><span>申请人</span><input v-model="reoccupyModal.form.applicant" required /></label>
        <div class="page-actions">
          <button class="btn" type="button" @click="reoccupyModal.item = null">取消</button>
          <button class="btn primary" data-testid="submit-reoccupy" type="submit">确认重新占点</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  applyResurvey,
  createOccupancy,
  fetchPointVersions,
  fetchSubmissionCheck,
  listOccupancies,
  queryAvailablePoints,
  reoccupy,
  voidOccupancy,
} from '@/api/control-points'
import { request } from '@/api/client'
import type {
  AvailablePoint,
  Occupancy,
  PointVersion,
  SubmissionCheck,
} from '@/api/control-points'
import type { EntryRow } from '@/data/types'

const message = ref('')
const messageOk = ref(true)

function flash(text: string, ok = true) {
  message.value = text
  messageOk.value = ok
}

// ---------------------------------------------------------------- 筛选
const filters = reactive({
  project_code: 'PROJ-0001',
  elevation_min: '' as string | number,
  elevation_max: '' as string | number,
  resurvey_period: '',
  keyword: '',
})
const availablePoints = ref<AvailablePoint[]>([])

async function loadAvailable() {
  try {
    const payload = await queryAvailablePoints({
      project_code: filters.project_code.trim(),
      elevation_min: filters.elevation_min === '' ? null : Number(filters.elevation_min),
      elevation_max: filters.elevation_max === '' ? null : Number(filters.elevation_max),
      resurvey_period: filters.resurvey_period.trim(),
      keyword: filters.keyword.trim(),
    })
    availablePoints.value = payload.items
    await loadProfiles()
  } catch (error) {
    flash(error instanceof Error ? error.message : '控制点查询失败', false)
  }
}

function resetFilters() {
  filters.project_code = 'PROJ-0001'
  filters.elevation_min = ''
  filters.elevation_max = ''
  filters.resurvey_period = ''
  filters.keyword = ''
  void loadAvailable()
}

// ---------------------------------------------------------------- 剖面
const allProfiles = ref<EntryRow[]>([])
const profiles = computed(() =>
  allProfiles.value.filter((row) => row.所属项目 === filters.project_code.trim()),
)

async function loadProfiles() {
  const response = await request(`/api/profile_section?size=200`)
  if (response.ok) {
    const data = await response.json()
    allProfiles.value = data.items as EntryRow[]
  }
}

// ---------------------------------------------------------------- 占用单
const occupancyForm = reactive({
  project_code: 'PROJ-0001',
  profile_id: '' as number | string,
  start_point_id: '' as number | string,
  end_point_id: '' as number | string,
  applicant: '',
  request_id: '',
})
const occupancies = ref<Occupancy[]>([])

const staleCount = computed(() => occupancies.value.filter((i) => i.待重新占点).length)
const consumedCount = computed(() => occupancies.value.filter((i) => i.状态 === '已消耗').length)

function endpointLabel(pointId: number | string) {
  const point = availablePoints.value.find((p) => p.point_id === Number(pointId))
  return point ? `${point.测点编号}（v${point.当前版本号} / ${point.坐标参考批次}）` : ''
}

function endpointText(snapshot: Occupancy['起点快照']) {
  return `${snapshot.测点编号}（v${snapshot.版本号} / ${snapshot.坐标参考批次}）`
}

function statusClass(status: string) {
  if (status === '待重新占点') return 'tag-busy'
  if (status === '已作废') return 'tag-muted'
  return 'tag-ok'
}

function pickStart(point: AvailablePoint) {
  occupancyForm.start_point_id = point.point_id
  occupancyForm.project_code = point.所属项目
  flash(`已选起点 ${point.测点编号}`)
}

function pickEnd(point: AvailablePoint) {
  occupancyForm.end_point_id = point.point_id
  occupancyForm.project_code = point.所属项目
  flash(`已选终点 ${point.测点编号}`)
}

async function submitOccupancy() {
  try {
    const result = await createOccupancy({
      project_code: occupancyForm.project_code.trim(),
      profile_id: Number(occupancyForm.profile_id),
      start_point_id: Number(occupancyForm.start_point_id),
      end_point_id: Number(occupancyForm.end_point_id),
      applicant: occupancyForm.applicant.trim(),
      request_id: occupancyForm.request_id.trim(),
    })
    flash(result.message, result.ok)
    if (result.ok) {
      occupancyForm.start_point_id = ''
      occupancyForm.end_point_id = ''
      await Promise.all([loadOccupancies(), loadAvailable()])
    }
  } catch (error) {
    flash(error instanceof Error ? error.message : '占用申请失败', false)
  }
}

async function loadOccupancies() {
  try {
    const data = await listOccupancies({ project_code: filters.project_code.trim() })
    occupancies.value = data.items
  } catch (error) {
    flash(error instanceof Error ? error.message : '占用单读取失败', false)
  }
}

async function onVoid(item: Occupancy) {
  const result = await voidOccupancy(item.id)
  flash(result.message, result.ok)
  await Promise.all([loadOccupancies(), loadAvailable()])
}

// ---------------------------------------------------------------- 版本/复测
const versionsModal = reactive<{ open: boolean; point: AvailablePoint | null; versions: PointVersion[] }>({
  open: false,
  point: null,
  versions: [],
})

async function openVersions(point: AvailablePoint) {
  const data = await fetchPointVersions(point.point_id)
  versionsModal.open = true
  versionsModal.point = point
  versionsModal.versions = data.versions
}

const resurveyModal = reactive<{
  point: AvailablePoint | null
  form: { coord_x: string; coord_y: string; elevation: string; coord_batch: string; resurvey_period: string; remark: string }
}>({
  point: null,
  form: { coord_x: '', coord_y: '', elevation: '', coord_batch: '', resurvey_period: '', remark: '' },
})

function openResurvey(point: AvailablePoint) {
  resurveyModal.point = point
  resurveyModal.form = {
    coord_x: point['坐标X(m)'],
    coord_y: point['坐标Y(m)'],
    elevation: point['高程(m)'],
    coord_batch: point.坐标参考批次,
    resurvey_period: point.复测时段,
    remark: '',
  }
}

async function submitResurvey() {
  if (!resurveyModal.point) return
  const result = await applyResurvey({
    point_id: resurveyModal.point.point_id,
    ...resurveyModal.form,
  })
  flash(result.message, result.ok)
  resurveyModal.point = null
  await Promise.all([loadAvailable(), loadOccupancies()])
}

// ---------------------------------------------------------------- 重新占点
const reoccupyModal = reactive<{
  item: Occupancy | null
  form: { start_point_id: string; end_point_id: string; applicant: string }
}>({
  item: null,
  form: { start_point_id: '', end_point_id: '', applicant: '' },
})

function openReoccupy(item: Occupancy) {
  reoccupyModal.item = item
  reoccupyModal.form = {
    start_point_id: String(item.起点快照.point_id),
    end_point_id: String(item.终点快照.point_id),
    applicant: item.申请人,
  }
}

async function submitReoccupy() {
  if (!reoccupyModal.item) return
  const result = await reoccupy({
    previous_occupancy_id: reoccupyModal.item.id,
    start_point_id: Number(reoccupyModal.form.start_point_id),
    end_point_id: Number(reoccupyModal.form.end_point_id),
    applicant: reoccupyModal.form.applicant.trim(),
  })
  flash(result.message, result.ok)
  reoccupyModal.item = null
  await Promise.all([loadOccupancies(), loadAvailable()])
}

// ---------------------------------------------------------------- 提交核对
const checkProfileId = ref<number | string>('')
const checkResult = ref<SubmissionCheck | null>(null)

async function runCheck() {
  try {
    checkResult.value = await fetchSubmissionCheck(Number(checkProfileId.value))
  } catch (error) {
    flash(error instanceof Error ? error.message : '核对失败', false)
  }
}

onMounted(async () => {
  await Promise.all([loadAvailable(), loadProfiles(), loadOccupancies()])
})
</script>

<style scoped>
.cp-page .panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px 16px;
  margin-bottom: 18px;
}
.panel-title { margin: 0 0 12px; font-size: 15px; }
.panel-head { display: flex; justify-content: space-between; align-items: center; }
.occupancy-form { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; }
.occupancy-form select,
.filter-bar select,
.filter-bar input {
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13px;
  min-width: 150px;
}
.rule-hint { color: var(--muted); font-size: 12px; margin: 10px 0 0; }
.flash { padding: 8px 12px; border-radius: 6px; background: #f2f4f7; font-size: 13px; }
.flash.ok { color: #067647; background: #ecfdf3; }
.tag { display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 12px; white-space: nowrap; }
.tag-ok { background: #ecfdf3; color: #067647; }
.tag-busy { background: #fef3f2; color: #b42318; }
.tag-muted { background: #f2f4f7; color: #667085; }
.link.danger { color: #b42318; }
.reason-cell { max-width: 240px; font-size: 12px; color: #b42318; }
.check-result small { color: var(--muted); }
.ok { color: #067647; }
</style>
