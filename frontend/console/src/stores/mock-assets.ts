import { defineStore } from 'pinia'
import { ref } from 'vue'

import {
  mockActivities,
  mockAgents,
  mockProjects,
  mockTemplates,
  type AgentAsset,
} from '../mock/assets'

export const useMockAssetsStore = defineStore('mock-assets', () => {
  const agents = ref<AgentAsset[]>(mockAgents.map((agent) => ({ ...agent })))
  const projects = ref(mockProjects.map((project) => ({ ...project, agents: [...project.agents] })))
  const templates = ref(mockTemplates.map((template) => ({ ...template, capabilities: [...template.capabilities] })))
  const recentActivities = ref(mockActivities.map((activity) => ({ ...activity })))

  function canExecute(id: string): boolean {
    return agents.value.some((agent) => agent.id === id && agent.source === 'v2')
  }

  function addV2Projection(agent: AgentAsset): void {
    if (agent.source !== 'v2') throw new Error('V2 projection must use source=v2')
    agents.value = [agent, ...agents.value.filter((item) => item.id !== agent.id)]
  }

  return { agents, projects, templates, recentActivities, canExecute, addV2Projection }
})
