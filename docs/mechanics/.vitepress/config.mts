import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vitepress'
import { deadLinksPlugin, getPageRefs } from './plugins/wiki-links'
import { readingModePlugin } from './plugins/reading-mode'
import { tokenizeSearchText } from './search-tokenizer'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const tokenizerImportPath = path.resolve(__dirname, 'search-tokenizer.ts').replace(/\\/g, '/')

function wikiEnhanceLocalSearchPlugin() {
  return {
    name: 'wiki-enhance-local-search',
    enforce: 'pre' as const,
    transform(code: string, id: string) {
      if (!id.endsWith('VPLocalSearchBox.vue')) return null
      let out = code
      // 1. Import shared CJK tokenizer & highlight regex builder
      out = out.replace(
        "import MiniSearch, { type SearchResult } from 'minisearch'",
        `import MiniSearch, { type SearchResult } from 'minisearch'\nimport { tokenizeSearchText, buildHighlightRegex } from '${tokenizerImportPath}'`
      )
      // 2. Wire CJK tokenizer & no-CJK-fuzzy search options into MiniSearch.loadJSON
      out = out.replace(
        'fuzzy: 0.2,',
        'fuzzy: (term: string) => (/[\\u3400-\\u9fff]/.test(term) ? false : 0.15),\n          combineWith: "AND",'
      )
      out = out.replace(
        "storeFields: ['title', 'titles'],",
        "storeFields: ['title', 'titles'],\n        tokenize: tokenizeSearchText,"
      )
      // 3. Default detailed body excerpts to ON (v2 key bypasses old cached false)
      out = out.replace(
        "'vitepress:local-search-detailed-list'",
        "'vitepress:local-search-detailed-list-v2'"
      )
      // 4. Highlight user's exact query phrase in modal excerpts
      out = out.replace(
        'mark.value?.markRegExp(formMarkRegex(terms), { done: r })',
        'const rx = buildHighlightRegex(filterTextValue, terms); if (rx) mark.value?.markRegExp(rx, { done: r }); else r(0)'
      )
      // 5. Notify SearchHighlighter on Enter / click so destination page highlights body hits
      out = out.replace(
        "router.go(selectedPackage.id)\n    emit('close')",
        "window.dispatchEvent(new CustomEvent('wiki:search-navigate', { detail: { query: filterText.value, id: selectedPackage.id } }))\n    router.go(selectedPackage.id)\n    emit('close')"
      )
      out = out.replace(
        '@click="$emit(\'close\')"',
        '@click="(() => { window.dispatchEvent(new CustomEvent(\'wiki:search-navigate\', { detail: { query: filterText, id: p.id } })); $emit(\'close\') })()"'
      )
      return out
    },
  }
}

export default defineConfig({
  lang: 'zh-CN',
  title: '明日方舟wiki',
  description: '基于客户端代码与原生数据的明日方舟核心战斗机制资料库',
  cleanUrls: false,
  lastUpdated: false,
  head: [
    [
      'script',
      {},
      `try{if(localStorage.getItem('ark-wiki-reading-mode')==='source')document.documentElement.classList.add('wiki-source-mode')}catch(e){}`,
    ],
  ],

  // Exclude bundled static assets (including archived original drafts) and legacy/internal files
  srcExclude: [
    'assets/**',
    'core/**',
    'guides/**',
    'catalogs/**',
    'PROGRESS.md',
    'CONTRIBUTING.md',
    'RUNTIME_BLOCKERS.md',
    'README.md',
  ],

  // Allow planned wiki links (marked red by deadLinksPlugin) and bundled static asset links
  ignoreDeadLinks: true,

  markdown: {
    math: true,
    lineNumbers: false,
    config: (md) => {
      md.use(deadLinksPlugin)
      md.use(readingModePlugin)
    },
  },

  transformPageData(pageData) {
    const refs = getPageRefs(pageData.relativePath)
    ;(pageData as any).wikiLinks = refs.wikiLinks
    ;(pageData as any).backlinks = refs.backlinks
  },

  vite: {
    plugins: [wikiEnhanceLocalSearchPlugin()],
    server: {
      allowedHosts: true,
    },
    preview: {
      allowedHosts: true,
    },
  },

  themeConfig: {
    siteTitle: '明日方舟wiki',
    outline: {
      level: [2, 3],
      label: '本页目录',
    },
    docFooter: {
      prev: '上一页',
      next: '下一页',
    },
    returnToTopLabel: '回到顶部',
    sidebarMenuLabel: '目录',
    darkModeSwitchLabel: '外观',
    search: {
      provider: 'local',
      options: {
        detailedView: true,
        _render(src, env, md) {
          const html = md.render(src, env)
          if (env.frontmatter?.search === false) return ''
          // Separate table cells / line breaks with spaces so Chinese words never glue across tags
          return html.replace(/<(?:br\s*\/?|\/(?:td|th|tr|li|p|div|code))>/gi, (m) => `${m} `)
        },
        miniSearch: {
          options: {
            tokenize: tokenizeSearchText,
          },
          searchOptions: {
            combineWith: 'AND',
            prefix: true,
            boost: { title: 4, text: 2, titles: 1 },
          },
        },
        translations: {
          button: {
            buttonText: '搜索词条 / 键名 / 符号',
            buttonAriaLabel: '搜索文档',
          },
          modal: {
            displayDetails: '显示正文摘要',
            noResultsText: '未找到相关条目',
            resetButtonTitle: '清除检索条件',
            footer: {
              selectText: '选择',
              navigateText: '切换',
              closeText: '关闭',
            },
          },
        },
      },
    },

    nav: [
      { text: '概览', link: '/' },
      { text: 'For Agent', link: '/FOR_AGENT' },
      { text: 'ID 速查', link: '/ID_LOOKUP' },
      { text: '术语表', link: '/GLOSSARY' },
      { text: 'Buff 键名', link: '/status/buff-keys-reference' },
      { text: '伤害管线', link: '/combat/damage' },
      { text: '系统架构', link: '/ARCHITECTURE' },
    ],

    sidebar: [
      {
        text: '概览与总索引',
        collapsed: false,
        items: [
          { text: '概览', link: '/' },
          { text: '机制速览（For Agent）', link: '/FOR_AGENT' },
          { text: '全量 ID 与名称速查表', link: '/ID_LOOKUP' },
          { text: '全量 Action.Nodes 节点速查表', link: '/status/action-nodes-catalog' },
          { text: '能力组件与环境管理器速查表', link: '/LONGTAIL_CATALOG' },
          { text: '核心战斗系统架构', link: '/ARCHITECTURE' },
          { text: '术语表', link: '/GLOSSARY' },
        ],
      },
      {
        text: '引擎基础',
        collapsed: false,
        items: [
          { text: '帧循环与单帧执行顺序', link: '/engine/frame-loop' },
          { text: '定点数与随机数', link: '/engine/fixed-point-and-rng' },
          { text: '2D 动态碰撞树（TPhysic2D）', link: '/engine/tphysic2d' },
          { text: '战斗加载与战前装配', link: '/engine/battle-loading' },
          { text: '全局事件总线与全局黑板', link: '/engine/event-bus-and-blackboard' },
          { text: '本地反作弊与战斗快照', link: '/engine/anticheat-and-snapshots' },
        ],
      },
      {
        text: '数值与结算',
        collapsed: false,
        items: [
          { text: '属性系统与面板四乘区', link: '/combat/attributes' },
          { text: '伤害计算与防护管线', link: '/combat/damage' },
          { text: '治疗与生命回复', link: '/combat/heal-and-recovery' },
          { text: '元素损伤与爆发机制', link: '/combat/elemental-damage' },
        ],
      },
      {
        text: '单位与行动',
        collapsed: false,
        items: [
          { text: '实体体系与单位状态机', link: '/unit/entity-and-states' },
          { text: '敌人机制', link: '/unit/enemy' },
          { text: '召唤物、装置与友方机制', link: '/unit/token-and-trap' },
          { text: '天赋体系与模组装配', link: '/unit/talents-and-equips' },
          { text: '能力组件与条件触发器', link: '/unit/ability-components' },
          { text: '攻击节拍、攻速取整与 Spine', link: '/unit/attack-rhythm' },
          {
            text: '技能系统',
            link: '/unit/skill/',
            collapsed: false,
            items: [
              { text: '技能配置、预制体装配与黑板', link: '/unit/skill/assembly' },
              { text: '技力（SP）与触发准入', link: '/unit/skill/sp-and-trigger' },
              { text: '技能生命周期、派生体系与形态', link: '/unit/skill/lifecycle-and-subclasses' },
              { text: '能力执行桥接与敌方技能', link: '/unit/skill/execution-and-enemy' },
              { text: '技能分析示例', link: '/unit/skill/cases' },
            ],
          },
        ],
      },
      {
        text: 'Buff 与状态',
        collapsed: false,
        items: [
          { text: 'Buff 生命周期与 ActionNode', link: '/status/buff-system' },
          { text: '高频 Action.Nodes 动作节点', link: '/status/action-nodes' },
          { text: '异常状态与抵抗免疫', link: '/status/abnormal-states' },
          { text: '常见 Buff 键名与通用 BSON 模板', link: '/status/buff-keys-reference' },
        ],
      },
      {
        text: '索敌与弹道',
        collapsed: false,
        items: [
          { text: '索敌、可选性与目标选择', link: '/targeting/target-selection' },
          { text: '攻击范围与盲区视野', link: '/targeting/range-and-vision' },
          { text: '弹道系统', link: '/targeting/projectiles' },
        ],
      },
      {
        text: '地图、阻挡与位移',
        collapsed: false,
        items: [
          { text: '地图地块、SPFA 寻路与多层地图', link: '/map/map-and-pathfinding' },
          { text: '阻挡机制与重平衡', link: '/map/blocking' },
          { text: '推拉位移、失衡物理与落穴', link: '/map/shift-physics' },
        ],
      },
      {
        text: '局内调度与玩法系统',
        collapsed: false,
        items: [
          { text: '费用、待部署区与再部署', link: '/stage/cost-and-deck' },
          { text: '波次调度、敌人组与胜负', link: '/stage/waves-and-enemies' },
          { text: '代理指挥与操作录制', link: '/stage/auto-replay' },
          { text: '关卡脚本、战中演出与剧情控制', link: '/stage/level-script-and-opera' },
          { text: '全局 Buff、环境系统与符文', link: '/stage/global-buff-and-runes' },
        ],
      },
      {
        text: '特殊模式',
        collapsed: false,
        items: [
          { text: '特殊玩法模式覆写', link: '/modes/README' },
          { text: '集成战略（肉鸽）战前管线', link: '/stage/roguelike-pipeline' },
          { text: '卫戍协议（自走棋模式）', link: '/modes/autochess' },
        ],
      },
      {
        text: '特殊机制',
        collapsed: false,
        items: [
          { text: '特殊机制专题', link: '/special/README' },
          { text: '视野与迷雾', link: '/special/vision-and-fog' },
          { text: '黑夜', link: '/special/night-map' },
          { text: '月光', link: '/special/moonlight' },
          { text: '高危污染', link: '/special/high-risk-pollution' },
          { text: '病害与田地', link: '/special/polluted-area' },
          { text: '溟痕', link: '/special/creep-tile' },
          { text: '沙尘暴', link: '/special/sandstorm' },
          { text: '雷暴与落雷', link: '/special/thunderstorm' },
          { text: '重整束流', link: '/special/reformed-flux' },
          { text: 'Fever 机制', link: '/special/fever-system' },
          { text: 'Spine 动画与 .skel 同步', link: '/special/spine-animation-and-skel' },
        ],
      },
    ],
  },
})
