<script setup lang="ts">
import {
  Check,
  CircleDashed,
  Clock3,
  GitBranch,
  MessageCircleQuestion,
  Sparkles,
  Target,
  Users,
} from 'lucide-vue-next'
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import type { AgentPlanItemV2, AgentSessionViewV2 } from '../../types'

const props = defineProps<{ session?: AgentSessionViewV2 | null }>()
const { t } = useI18n()

const solution = computed(() => props.session?.solution)
const review = computed(() => solution.value?.plan_review ?? null)
const visibleItems = computed(() =>
  (review.value?.items ?? []).filter((item) => item.status !== 'excluded'),
)
const objective = computed(() =>
  solution.value?.goal
  || factText('goal.business_outcome')
  || t('creation.design.objectivePending'),
)
const stageIndex = computed(() => {
  if (solution.value?.status === 'CONFIRMED') return 3
  if (review.value) return 2
  if (solution.value) return 1
  return 0
})
const panelState = computed(() => {
  if (solution.value?.status === 'CONFIRMED') return t('creation.design.stateBuilding')
  if (review.value?.confirmable) return t('creation.design.stateAwaiting')
  if (review.value) return t('creation.design.stateIncomplete')
  return t('creation.design.stateAnalyzing')
})
const stages = computed(() => [
  t('creation.design.stages.understand'),
  t('creation.design.stages.design'),
  t('creation.design.stages.confirm'),
  t('creation.design.stages.build'),
])

function factText(key: string): string {
  const value = props.session?.requirement_context.facts.find((fact) => fact.key === key)?.value
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.filter((item): item is string => typeof item === 'string').join('、')
  return ''
}

function itemState(item: AgentPlanItemV2): string {
  if (item.status === 'ready') return t('creation.design.stateAvailable')
  if (item.status === 'blocked') return t('creation.design.stateBlocked')
  return t('creation.design.stateNeedsInput')
}
</script>

<template>
  <aside class="agent-design-panel" data-testid="agent-design-panel" :aria-label="t('creation.design.ariaLabel')">
    <header class="design-panel-header">
      <div class="design-panel-title">
        <small>Agent Design</small>
        <strong>{{ solution?.name ?? t('creation.design.fallbackName') }}</strong>
      </div>
      <span class="design-state" :class="{ ready: review?.confirmable }"><Clock3 :size="13" />{{ panelState }}</span>
    </header>

    <div class="design-stage-strip" data-testid="design-stage">
      <div
        v-for="(stage, index) in stages"
        :key="stage"
        class="design-stage"
        :class="{ complete: index < stageIndex, current: index === stageIndex }"
      >
        <span><Check v-if="index < stageIndex" :size="11" /><CircleDashed v-else :size="11" /></span>
        <small>{{ stage }}</small>
      </div>
    </div>

    <div class="design-panel-scroll">
      <section class="design-summary-card">
        <div class="design-section-heading"><Target :size="15" /><strong>{{ t('creation.design.objective') }}</strong></div>
        <p>{{ objective }}</p>
        <div v-if="solution?.target_users.length" class="design-target-users">
          <Users :size="13" />
          <span v-for="user in solution.target_users" :key="user">{{ user }}</span>
        </div>
      </section>

      <section class="design-flow-section">
        <header>
          <div><GitBranch :size="15" /><strong>{{ t('creation.design.parentFlow') }}</strong></div>
          <span v-if="visibleItems.length">{{ t('creation.design.stepCount', { count: visibleItems.length }) }}</span>
        </header>
        <p class="design-flow-note">{{ t('creation.design.previewNote') }}</p>

        <ol v-if="visibleItems.length" class="design-flow-preview" data-testid="plan-preview">
          <li v-for="(item, index) in visibleItems" :key="item.id" :class="item.status">
            <div class="preview-rail"><span>{{ index + 1 }}</span></div>
            <div class="preview-copy">
              <header><strong>{{ item.title }}</strong><small>{{ itemState(item) }}</small></header>
              <p>{{ item.description }}</p>
              <span v-if="item.selected_capability" class="preview-capability">
                {{ t('creation.design.preselected', { name: item.selected_capability.display_name }) }}
              </span>
            </div>
          </li>
        </ol>

        <div v-else class="design-empty-flow">
          <Sparkles :size="18" />
          <strong>{{ t('creation.design.formingFlow') }}</strong>
          <span>{{ t('creation.design.formingFlowHint') }}</span>
          <div><i></i><i></i><i></i></div>
        </div>
      </section>

      <section v-if="review?.pending_decision || session?.pending_decision" class="design-decision-callout">
        <MessageCircleQuestion :size="16" />
        <div>
          <strong>{{ t('creation.design.decisionTitle') }}</strong>
          <p>{{ (review?.pending_decision ?? session?.pending_decision)?.question }}</p>
        </div>
      </section>
    </div>

    <footer class="design-panel-footer">
      <span v-if="solution?.status === 'CONFIRMED'"><Clock3 :size="13" />{{ t('creation.design.confirmedBuilding') }}</span>
      <span v-else-if="review?.confirmable"><Check :size="13" />{{ t('creation.design.readyHint') }}</span>
      <span v-else><Sparkles :size="13" />{{ t('creation.design.liveHint') }}</span>
    </footer>
  </aside>
</template>

<style scoped>
.agent-design-panel{min-width:0;height:100%;display:flex;flex-direction:column;border-left:1px solid var(--line);background:#fff;overflow:hidden}.design-panel-header{height:54px;flex:0 0 54px;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:0 18px;border-bottom:1px solid var(--line)}.design-panel-title{min-width:0;display:flex;flex-direction:column;gap:1px}.design-panel-title small{color:var(--faint);font-size:10px}.design-panel-title strong{overflow:hidden;font-size:13px;font-weight:620;text-overflow:ellipsis;white-space:nowrap}.design-state{display:inline-flex;align-items:center;gap:5px;padding:5px 7px;color:#8b671e;border-radius:7px;background:#fff6df;font-size:10px;font-weight:600;white-space:nowrap}.design-state.ready{color:#39795e;background:#edf8f2}.design-stage-strip{height:58px;flex:0 0 58px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));padding:0 18px;border-bottom:1px solid var(--line);background:#fcfcfb}.design-stage{position:relative;display:flex;align-items:center;justify-content:center;gap:5px;color:var(--faint)}.design-stage:not(:last-child)::after{content:"";position:absolute;top:28px;left:calc(50% + 28px);right:calc(-50% + 28px);height:1px;background:var(--line-strong)}.design-stage>span{position:relative;z-index:1;width:18px;height:18px;display:grid;place-items:center;border:1px solid var(--line-strong);border-radius:50%;background:#fff}.design-stage small{font-size:10px;white-space:nowrap}.design-stage.complete{color:#39795e}.design-stage.complete>span{color:#fff;border-color:#69ae8c;background:#69ae8c}.design-stage.complete::after{background:#b8dfcc}.design-stage.current{color:var(--ink);font-weight:600}.design-stage.current>span{color:var(--blue);border-color:rgba(0,122,255,.45);box-shadow:0 0 0 3px rgba(0,122,255,.08)}.design-panel-scroll{flex:1;min-height:0;overflow:auto;padding:18px}.design-summary-card{padding:15px;border:1px solid var(--line);border-radius:13px;background:#fcfcfb}.design-section-heading,.design-flow-section>header>div{display:flex;align-items:center;gap:7px}.design-section-heading svg,.design-flow-section>header svg{color:var(--muted)}.design-section-heading strong,.design-flow-section>header strong{font-size:12px;font-weight:620}.design-summary-card>p{margin-top:9px;color:#41413e;font-size:13px;line-height:1.6}.design-target-users{display:flex;flex-wrap:wrap;align-items:center;gap:5px;margin-top:12px;color:var(--muted)}.design-target-users span{padding:4px 6px;border-radius:6px;background:var(--fill);font-size:10px}.design-flow-section{margin-top:14px;padding:15px;border:1px solid var(--line);border-radius:13px}.design-flow-section>header{display:flex;align-items:center;justify-content:space-between;gap:12px}.design-flow-section>header>span{color:var(--faint);font-size:10px}.design-flow-note{margin-top:7px;color:var(--muted);font-size:10px;line-height:1.5}.design-flow-preview{margin:14px 0 0;padding:0;list-style:none}.design-flow-preview li{position:relative;display:grid;grid-template-columns:26px minmax(0,1fr);gap:9px;padding-bottom:15px}.design-flow-preview li:not(:last-child)::before{content:"";position:absolute;top:24px;bottom:0;left:12px;border-left:1px dashed #bfc5ca}.preview-rail span{position:relative;z-index:1;width:25px;height:25px;display:grid;place-items:center;color:#356aa3;border:1px solid #b9d5f5;border-radius:8px;background:#f3f8fe;font-size:10px;font-weight:650}.design-flow-preview li.needs_input .preview-rail span,.design-flow-preview li.blocked .preview-rail span{color:#9a651c;border-color:#ead19d;background:#fff8e8}.preview-copy{min-width:0;padding:3px 10px 10px;border:1px dashed transparent;border-radius:9px;opacity:.78}.preview-copy header{display:flex;align-items:center;justify-content:space-between;gap:8px}.preview-copy strong{font-size:12px;font-weight:610}.preview-copy small{color:var(--faint);font-size:9px}.preview-copy p{margin-top:4px;color:var(--muted);font-size:10px;line-height:1.45}.preview-capability{display:inline-flex;margin-top:6px;padding:3px 5px;color:#356aa3;border-radius:5px;background:#eef5ff;font-size:9px}.design-empty-flow{min-height:190px;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:20px;color:var(--faint);text-align:center}.design-empty-flow strong{margin-top:8px;color:var(--muted);font-size:12px}.design-empty-flow>span{max-width:310px;margin-top:5px;font-size:10px;line-height:1.5}.design-empty-flow>div{display:flex;gap:20px;margin-top:17px}.design-empty-flow i{position:relative;width:52px;height:29px;border:1px dashed #c9c9c4;border-radius:8px;background:#fafaf9}.design-empty-flow i:not(:last-child)::after{content:"";position:absolute;top:14px;left:52px;width:20px;border-top:1px dashed #c9c9c4}.design-decision-callout{display:flex;gap:9px;margin-top:14px;padding:12px;color:#85651f;border:1px solid #ead7aa;border-radius:11px;background:#fffaf0}.design-decision-callout svg{flex:0 0 auto}.design-decision-callout strong{font-size:11px}.design-decision-callout p{margin-top:3px;font-size:10px;line-height:1.45}.design-panel-footer{height:44px;flex:0 0 44px;display:flex;align-items:center;padding:0 18px;border-top:1px solid var(--line);background:#fcfcfb}.design-panel-footer span{display:inline-flex;align-items:center;gap:6px;color:var(--muted);font-size:10px}
</style>
