import {icon} from './graphics.js'
import {t} from './i18n.js'

// Keep the select as the form value and dispatch its normal change event.
let openMenu
let nextId = 0

function dismiss() {
  if (!openMenu) return
  const {button, popup, events} = openMenu
  events.abort()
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
    if ((select.name==='source'||select.dataset.filter==='source') && option.value) {
      const logo=document.createElement('img')
      logo.alt=''
      logo.width=logo.height=20
      logo.src='/platforms/'+encodeURIComponent(option.value)+'.png'
      item.prepend(logo)
    }
    if (option.selected) item.insertAdjacentHTML('beforeend',icon('check',16))
    item.onpointermove = () => {
      if (openMenu?.index !== option.index) move(option.index)
    }
    item.onclick = () => choose(option.index)
    popup.append(item)
  }
  // The top layer keeps menus inside a modal clear of clipping and scrollbars.
  popup.setAttribute('popover','manual')
  const scope = button.getRootNode()
  const dialog = button.closest('dialog')
  const parent = dialog || (scope === document ? document.body : scope)
  parent.append(popup)
  popup.showPopover?.()
  const rect = button.getBoundingClientRect()
  const bottomSpace = window.innerHeight - rect.bottom - 16
  popup.style.minWidth = Math.min(window.innerWidth - 24, Math.max(146,rect.width))+'px'
  const above = bottomSpace < popup.offsetHeight && rect.top-16 > bottomSpace
  popup.style.maxHeight = Math.min(304, Math.max(80, above ? rect.top-16 : bottomSpace))+'px'
  const left = Math.min(window.innerWidth - popup.offsetWidth - 12, rect.left)
  popup.style.left = Math.max(12,left)+'px'
  popup.style.top = (above ? rect.top-popup.offsetHeight-6 : rect.bottom+6)+'px'
  // Native scroll and close events inside a shadow root do not reach document.
  const events = new AbortController()
  const options = {capture:true,signal:events.signal}
  if (scope !== document) scope.addEventListener('scroll',onScroll,options)
  dialog?.addEventListener('close',dismiss,options)
  openMenu = {select, button, popup, events}
  move(select.selectedIndex)
}

// Use the top layer so a long explanation also fits inside the detail dialog.
let activeTip
function hideTip() {
  if (!activeTip) return
  const {tip,events} = activeTip
  events.abort()
  if (tip.isConnected) tip.hidePopover?.()
  tip.hidden = true
  activeTip = null
}

function bindTip(button) {
  const tip = button.nextElementSibling
  let timer
  function show() {
    clearTimeout(timer)
    if (activeTip?.tip === tip) return
    hideTip()
    const events = new AbortController()
    activeTip = {tip,events}
    tip.hidden = false
    tip.showPopover?.()
    const box = button.getBoundingClientRect()
    const below = innerHeight-box.bottom-16
    const above = box.top-16
    tip.style.maxHeight = Math.max(below,above)+'px'
    const top = tip.offsetHeight>below && above>below ? box.top-tip.offsetHeight-5 : box.bottom+5
    const left = box.left+(box.width-tip.offsetWidth)/2
    tip.style.left = Math.max(12,Math.min(left,innerWidth-tip.offsetWidth-12))+'px'
    tip.style.top = top+'px'
    tip.scrollTop = 0
    const opts = {capture:true,signal:events.signal}
    const outside = e => {
      if (!tip.contains(e.target) && !button.contains(e.target)) hideTip()
    }
    document.addEventListener('pointerdown',outside,opts)
    document.addEventListener('focusin',outside,opts)
    // Tabbing to an off-screen button can deliver a pending scroll event
    // after focus. Only dismiss if the anchor moved since the tip opened.
    document.addEventListener('scroll',()=>{
      const now = button.getBoundingClientRect()
      if (now.top!==box.top || now.left!==box.left) hideTip()
    },opts)
    document.addEventListener('keydown',e=>{
      if (e.key==='Escape') {
        e.preventDefault()
        hideTip()
      } else if (e.target===button && tip.scrollHeight>tip.clientHeight) {
        const step = {ArrowDown:40,ArrowUp:-40,PageDown:tip.clientHeight,PageUp:-tip.clientHeight}[e.key]
        if (step) {
          e.preventDefault()
          tip.scrollTop += step
        }
      }
    },opts)
    window.addEventListener('resize',hideTip,opts)
    button.closest('dialog')?.addEventListener('close',hideTip,opts)
  }
  function leave(e) {
    if (e.pointerType==='touch') return
    // Give the pointer time to cross the small gap and scroll the explanation.
    timer = setTimeout(()=>{if (activeTip?.tip===tip) hideTip()},160)
  }
  button.onpointerenter = e=>{if(e.pointerType!=='touch') show()}
  button.onpointerleave = tip.onpointerleave = leave
  tip.onpointerenter = ()=>clearTimeout(timer)
  button.onfocus = ()=>{if(button.matches(':focus-visible')) show()}
  button.onclick = e=>{
    if (activeTip?.tip!==tip) show()
    else if (e.pointerType!=='mouse') hideTip()
  }
}

export function enhanceControls(container) {
  dismiss()
  hideTip()
  container.querySelectorAll('.analysisInfo').forEach(bindTip)
  for (const select of container.querySelectorAll('select:not([hidden])')) {
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'picker'
    button.setAttribute('role','combobox')
    button.setAttribute('aria-haspopup','listbox')
    button.setAttribute('aria-expanded','false')
    const label = select.getAttribute('aria-label') || select.closest('label')?.firstChild?.textContent.trim() || select.name
    button.setAttribute('aria-label',label)
    button.innerHTML = '<span></span>'+icon('down',15)
    const sync = () => {
      button.firstElementChild.textContent = select.selectedOptions[0]?.text || ''
      button.disabled = select.disabled || select.options.length === 0
      button.classList.toggle('filtered', select.hasAttribute('data-filter') && !!select.value)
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

function outside(event) {
  if (!openMenu) return
  const path = event.composedPath()
  if (!path.includes(openMenu.button) && !path.includes(openMenu.popup)) dismiss()
}
function onScroll(event) {
  if (openMenu && !event.composedPath().includes(openMenu.popup)) dismiss()
}
document.addEventListener('pointerdown',outside,true)
document.addEventListener('focusin',outside)
document.addEventListener('scroll',onScroll,true)
window.addEventListener('resize', dismiss)

// A dialog in the top layer keeps the same palette as its calling form.
export function confirmAction(message) {
  dismiss()
  const dialog = document.createElement('dialog')
  dialog.className = 'confirmAction'
  dialog.setAttribute('aria-label',message)
  const text = document.createElement('p')
  text.textContent = message
  const actions = document.createElement('div')
  const cancel = document.createElement('button')
  cancel.type = 'button'
  cancel.autofocus = true
  cancel.textContent = t('cancel')
  cancel.onclick = ()=>dialog.close()
  const ok = document.createElement('button')
  ok.type = 'button'
  ok.className = 'primary'
  ok.textContent = t('confirm')
  ok.onclick = ()=>dialog.close('ok')
  actions.append(cancel,ok)
  dialog.append(text,actions)
  document.body.append(dialog)
  return new Promise(resolve=>{
    dialog.onclose = ()=>{
      dialog.remove()
      resolve(dialog.returnValue === 'ok')
    }
    dialog.showModal()
  })
}
