export type AssetSource = 'mock' | 'v2'
export type AgentAssetStatus = 'running' | 'testing' | 'draft'

export interface AgentAsset {
  id: string
  source: AssetSource
  name: string
  description: string
  projectId: string
  projectName: string
  templateId?: string
  templateName?: string
  version: string
  status: AgentAssetStatus
  appStatus: string
  updatedAt: string
}

export interface ProjectAsset {
  id: string
  source: AssetSource
  name: string
  client: string
  description: string
  status: 'delivery' | 'testing'
  updatedAt: string
  documents: number
  agents: string[]
}

export interface AgentTemplateAsset {
  id: string
  source: AssetSource
  name: string
  category: string
  description: string
  capabilities: string[]
  useCount: number
}

export interface ActivityAsset {
  id: string
  source: AssetSource
  type: 'task' | 'chat'
  title: string
  summary: string
  updatedAt: string
  severity?: 'success' | 'error'
  read: boolean
}

export const mockProjects: ProjectAsset[] = [
  {
    id: 'mock-p301', source: 'mock', name: '301 医院 · 口腔科研项目', client: '中国人民解放军总医院',
    description: '为口腔科研团队交付文献监测、病例整理与知识问答能力。', status: 'delivery',
    updatedAt: '今天更新', documents: 8, agents: ['mock-medical', 'mock-trial'],
  },
  {
    id: 'mock-merck', source: 'mock', name: '默克 · 药物研发助手项目', client: '默克中国',
    description: '面向药物研发团队的论文追踪与竞争情报交付。', status: 'testing',
    updatedAt: '昨天更新', documents: 5, agents: ['mock-insight'],
  },
]

export const mockTemplates: AgentTemplateAsset[] = [
  { id: 'mock-literature-template', source: 'mock', name: '医学文献助手', category: '医疗方向', description: '追踪、筛选并总结医学领域最新研究，支持定时报告。', capabilities: ['文献检索', '论文筛选', '医学总结', '报告生成'], useCount: 12 },
  { id: 'mock-case-template', source: 'mock', name: '病例助手', category: '医疗方向', description: '将零散病例信息整理成结构化摘要和随访要点。', capabilities: ['病例整理', '信息抽取', '指南查询'], useCount: 8 },
  { id: 'mock-paper-template', source: 'mock', name: '论文分析助手', category: '科研方向', description: '解析论文方法、证据质量与可复用研究结论。', capabilities: ['PDF 解析', '证据评估', '深度总结'], useCount: 6 },
  { id: 'mock-insight-template', source: 'mock', name: '竞争情报助手', category: '科研方向', description: '聚合行业动态并生成可供决策的洞察简报。', capabilities: ['信息采集', '信号识别', '洞察报告'], useCount: 4 },
]

export const mockAgents: AgentAsset[] = [
  { id: 'mock-medical', source: 'mock', name: 'MRONJ 文献自动监测助手', projectId: 'mock-p301', projectName: '301 医院 · 口腔科研项目', templateId: 'mock-literature-template', templateName: '医学文献助手', version: 'v1.2', status: 'running', appStatus: '已发布', description: '每周发现、筛选并总结 MRONJ 相关高价值研究。', updatedAt: '今天 10:24' },
  { id: 'mock-trial', source: 'mock', name: '301 临床试验匹配助手', projectId: 'mock-p301', projectName: '301 医院 · 口腔科研项目', templateId: 'mock-case-template', templateName: '病例助手', version: 'v0.8', status: 'testing', appStatus: '测试中', description: '根据患者条件整理可匹配的临床试验信息。', updatedAt: '昨天' },
  { id: 'mock-insight', source: 'mock', name: '默克药物研发助手', projectId: 'mock-merck', projectName: '默克 · 药物研发助手项目', templateId: 'mock-insight-template', templateName: '竞争情报助手', version: 'v0.3', status: 'draft', appStatus: '草稿', description: '聚合药物研发论文与行业信号，生成每周洞察。', updatedAt: '7 月 28 日' },
]

export const mockActivities: ActivityAsset[] = [
  { id: 'mock-task-daily-0728', source: 'mock', type: 'task', title: '医学文献助手 · 每日简报', summary: '收录 16 篇高价值论文', severity: 'success', read: true, updatedAt: '08:00' },
  { id: 'mock-chat-weekly', source: 'mock', type: 'chat', title: '本周 AI 制药论文趋势', summary: '帮我提炼三项值得关注的研究变化', read: true, updatedAt: '昨天' },
  { id: 'mock-task-daily-0726', source: 'mock', type: 'task', title: '医学文献助手 · 任务异常', summary: 'PDF 下载服务未响应', severity: 'error', read: false, updatedAt: '7 月 26 日' },
]
