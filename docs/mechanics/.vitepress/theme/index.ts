import type { Theme } from 'vitepress'
import DefaultTheme from 'vitepress/theme'
import Layout from './Layout.vue'
import IdLookupTable from './components/IdLookupTable.vue'
import ActionNodesCatalog from './components/ActionNodesCatalog.vue'
import LongtailCatalog from './components/LongtailCatalog.vue'
import './custom.css'

export default {
  extends: DefaultTheme,
  Layout,
  enhanceApp({ app }) {
    app.component('IdLookupTable', IdLookupTable)
    app.component('ActionNodesCatalog', ActionNodesCatalog)
    app.component('LongtailCatalog', LongtailCatalog)
  },
} satisfies Theme
