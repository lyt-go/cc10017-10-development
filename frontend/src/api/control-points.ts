import { request } from './client'

export type AvailablePoint = {
  point_id: number
  测点编号: string
  所属项目: string
  '坐标X(m)': string
  '坐标Y(m)': string
  '高程(m)': string
  坐标参考批次: string
  复测时段: string
  当前版本号: number
  status: string
  占用状态: string
  占用单编号: string
}

export type PointVersion = {
  id: number
  测点id: number
  版本号: number
  '坐标X(m)': string
  '坐标Y(m)': string
  '高程(m)': string
  坐标参考批次: string
  复测时段: string
  登记时间: string
  来源: string
  备注说明: string
}

export type EndpointSnapshot = {
  point_id: number
  测点编号: string
  版本号: number
  '坐标X(m)': string
  '坐标Y(m)': string
  '高程(m)': string
  坐标参考批次: string
  复测时段: string
  版本登记时间: string
}

export type Occupancy = {
  id: number
  占用单编号: string
  所属项目: string
  剖面id: number
  剖面编号: string
  起点快照: EndpointSnapshot
  终点快照: EndpointSnapshot
  坐标参考批次: string
  申请人: string
  申请时间: string
  状态: string
  待重新占点: boolean
  重新占点原因: string
  幂等键: string
  备注说明: string
}

export type SubmissionEndpoint = {
  端点: string
  测点编号: string
  占用时版本号: number
  占用时坐标批次: string
  占用时坐标: string
  当前版本号: number
  当前坐标批次: string
  当前坐标: string
  复测时段: string
  坐标是否变更: boolean
  批次是否变更: boolean
}

export type SubmissionCheck = {
  can_submit: boolean
  profile_id: number
  剖面编号: string
  占用单编号?: string
  占用单状态?: string
  重新占用资格: boolean
  待重新占点原因: string
  endpoints: SubmissionEndpoint[]
  message: string
}

export type DomainResult<T> = {
  ok: boolean
  message: string
  entry?: T
  detail?: Record<string, unknown>
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

export function queryAvailablePoints(payload: {
  project_code: string
  elevation_min?: number | null
  elevation_max?: number | null
  resurvey_period?: string
  keyword?: string
}): Promise<{ items: AvailablePoint[]; total: number; project_code: string }> {
  return postJson('/api/control-points/available', payload)
}

export function fetchPointVersions(pointId: number): Promise<{
  point: Record<string, unknown>
  versions: PointVersion[]
  total: number
}> {
  return getJson(`/api/control-points/points/${pointId}/versions`)
}

export function applyResurvey(payload: {
  point_id: number
  coord_x: string
  coord_y: string
  coord_batch: string
  resurvey_period: string
  elevation: string
  source?: string
  remark?: string
}): Promise<DomainResult<Record<string, unknown>>> {
  return postJson('/api/control-points/resurvey', payload)
}

export function createOccupancy(payload: {
  project_code: string
  profile_id: number
  start_point_id: number
  end_point_id: number
  applicant: string
  request_id?: string
  remark?: string
}): Promise<DomainResult<Occupancy>> {
  return postJson('/api/control-points/occupancies', payload)
}

export function listOccupancies(params: {
  project_code?: string
  profile_id?: number
}): Promise<{ items: Occupancy[]; total: number }> {
  const query = new URLSearchParams()
  if (params.project_code) query.set('project_code', params.project_code)
  if (params.profile_id !== undefined) query.set('profile_id', String(params.profile_id))
  return getJson(`/api/control-points/occupancies?${query.toString()}`)
}

export function reoccupy(payload: {
  previous_occupancy_id: number
  start_point_id: number
  end_point_id: number
  applicant: string
  request_id?: string
  remark?: string
}): Promise<DomainResult<Occupancy>> {
  return postJson('/api/control-points/occupancies/reoccupy', payload)
}

export function voidOccupancy(occupancyId: number): Promise<DomainResult<Occupancy>> {
  return postJson(`/api/control-points/occupancies/${occupancyId}/void`, {})
}

export function fetchSubmissionCheck(profileId: number): Promise<SubmissionCheck> {
  return postJson(`/api/control-points/profiles/${profileId}/submission-check`, {})
}
