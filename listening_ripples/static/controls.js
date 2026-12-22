import {icon} from './graphics.js'

// Keep the select as the form value and dispatch its normal change event.
let openMenu
let nextId = 0

function dismiss() {
  if (!openMenu) return
  const {button, popup} = openMenu
  button.setAttribute('aria-expanded', 'false')
  button.removeAttribute('aria-activedescendant')
  button.removeAttribute('aria-controls')
  popup.remove()
  openMenu = null
}

function move(index) {
  const {button, popup} = openMenu
  const options = popup.children
  const active = (index + options.length) % options.length
  openMenu.index = active
  for (const item of options) item.classList.toggle('current', item === options[active])
  button.setAttribute('aria-activedescendant', options[active].id)
  options[active].scrollIntoView({block:'nearest'})
}

function choose(index) {
  const {select,button} = openMenu
  dismiss()
  button.focus({preventScroll:true})
  if (index === select.selectedIndex) return
  select.selectedIndex = index
  select.dispatchEvent(new Event('change', {bubbles:true}))
}

function expand(select, button) {
  dismiss()
  const popup = document.createElement('div')
  const id = 'choices-'+(++nextId)
  popup.id = id
  popup.className = 'choices'
  // Keep focus on the combobox. In a dialog the browser otherwise focuses
  // the dialog on mousedown and the focusin handler removes the option before click.
  popup.onmousedown = e => e.preventDefault()
  popup.setAttribute('role','listbox')
  popup.setAttribute('aria-label', button.getAttribute('aria-label'))
  button.setAttribute('aria-controls',id)
  button.setAttribute('aria-expanded','true')
  button.focus({preventScroll:true})
  for (const option of select.options) {
    const item = document.createElement('div')
    item.id = id+'-'+option.index
    item.setAttribute('role','option')
    item.setAttribute('aria-selected', String(option.selected))
    item.textContent = option.text
    if (option.selected) item.insertAdjacentHTML('beforeend',icon('check',16))
    item.onpointermove = () => {
      if (openMenu?.index !== option.index) move(option.index)
    }
    item.onclick = () => choose(option.index)
    popup.append(item)
  }
  // The top layer keeps menus inside a modal clear of clipping and scrollbars.
  popup.setAttribute('popover','manual')
  ;(button.closest('dialog') || document.body).append(popup)
  popup.showPopover?.()
  const rect = button.getBoundingClientRect()
  const bottomSpace = window.innerHeight - rect.bottom - 16
  popup.style.minWidth = Math.min(window.innerWidth - 24, Math.max(146,rect.width))+'px'
  const above = bottomSpace < popup.offsetHeight && rect.top-16 > bottomSpace
  popup.style.maxHeight = Math.min(304, Math.max(80, above ? rect.top-16 : bottomSpace))+'px'
  const left = Math.min(window.innerWidth - popup.offsetWidth - 12, rect.left)
  popup.style.left = Math.max(12,left)+'px'
  popup.style.top = (above ? rect.top-popup.offsetHeight-6 : rect.bottom+6)+'px'
  openMenu = {select, button, popup}
  move(select.selectedIndex)
}

export function enhanceControls(container) {
  dismiss()
  for (const select of container.querySelectorAll('select:not([hidden])')) {
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'picker'
    button.setAttribute('role','combobox')
    button.setAttribute('aria-haspopup','listbox')
    button.setAttribute('aria-expanded','false')
    const label = select.getAttribute('aria-label') || select.closest('label')?.firstChild.textContent.trim() || select.name
    button.setAttribute('aria-label',label)
    button.innerHTML = '<span></span>'+icon('down',15)
    const sync = () => {
      button.firstElementChild.textContent = select.selectedOptions[0]?.text || ''
      button.classList.toggle('filtered', !!select.dataset.filter && !!select.value)
    }
    sync()
    select.addEventListener('change',sync)
    select.hidden = true
    select.after(button)
    button.onclick = () => openMenu?.button === button ? dismiss() : expand(select,button)
    button.onkeydown = e => {
      const {key} = e
      if (key === 'Tab') return dismiss()
      if (key === 'Escape' && openMenu) {
        e.preventDefault()
        e.stopPropagation()
        return dismiss()
      }
      if (!['ArrowDown','ArrowUp','Home','End',' ','Enter'].includes(key)) return
      e.preventDefault()
      if (openMenu?.button !== button) {
        expand(select,button)
        if (key!=='Home' && key!=='End') return
      }
      if (key==='Enter' || key===' ') return choose(openMenu.index)
      if (key==='Home') return move(0)
      if (key==='End') return move(select.length-1)
      move(openMenu.index + (key==='ArrowDown'?1:-1))
    }
  }
}

document.addEventListener('pointerdown', e => {
  if (openMenu && !openMenu.button.contains(e.target) && !openMenu.popup.contains(e.target)) dismiss()
}, true)
document.addEventListener('focusin', e => {
  if (openMenu && e.target !== openMenu.button && !openMenu.popup.contains(e.target)) dismiss()
})
document.addEventListener('scroll', e => {
  if (openMenu && e.target !== openMenu.popup) dismiss()
}, true)
window.addEventListener('resize', dismiss)
document.addEventListener('close', dismiss, true)
