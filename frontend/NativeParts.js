import { defineComponent, h, resolveComponent } from 'vue'

// Render the existing AutoSignIn form and history schemas using the host's components.
export default defineComponent({
  props: {
    items: { type: Array, required: true },
    model: { type: Object, default: () => ({}) },
  },
  setup(props) {
    function render(item) {
      const component = resolveComponent(item.component)
      const { model, ...attributes } = item.props || {}
      if (model) {
        attributes.modelValue = props.model[model]
        attributes['onUpdate:modelValue'] = value => { props.model[model] = value }
      }
      if (item.html) {
        return h(component, { ...attributes, innerHTML: item.html })
      }
      const content = () => item.text || (item.content || []).map(render)
      return typeof component === 'string'
        ? h(component, attributes, content())
        : h(component, attributes, { default: content })
    }
    return () => props.items.map(render)
  },
})
