import {icon} from './graphics.js'
import {lang,t} from './i18n.js'

const metrics = {total:'volume',negative:'negative',alerts:'geoAlerts'}
const fmt = n=>n.toLocaleString(lang)
const pad = n=>String(n).padStart(2,'0')
const date = stamp=>new Date(stamp*1000).toISOString().slice(5,10).replace('-','/')
export const hourLabel = stamp=>date(stamp)+' '+pad(new Date(stamp*1000).getUTCHours())+':00'
export const metricName = metric=>t(metrics[metric])
const summary = h=>Object.keys(metrics).map(k=>metricName(k)+' '+fmt(h[k])).join(' · ')
let last, timer

export function heatPanel() {
  return `<article class="heatPanel">
    <div class="panelHead">
      <h3>${icon('heat')}${t('heatTitle')} <small>${t('utc')}</small></h3>
      <div class="heatOptions">
        <small class="heatLive">${icon('refresh',13)}${t('heatLive')}</small>
        <div class="heatModes" role="group" aria-label="${t('heatTitle')}">
          ${Object.keys(metrics).map(k=>`<button type="button" data-metric="${k}">${metricName(k)}</button>`).join('')}
        </div>
      </div>
    </div>
    <div class="heatIntro"><small>${t('heatInfo')}</small><span class="heatLegend"></span></div>
    <div class="heatScroll"><div class="heatGrid"></div></div>
    <div class="heatPlayer">
      <button type="button" class="heatPlay"></button>
      <input type="range" aria-label="${t('heatCursor')}" min="0" step="1">
      <div class="heatSummary"></div>
    </div>
  </article>`
}

// The dashboard may re-render on a poll. Preserve the cursor only for the same query.
export function bindHeatmap(root,data,scope,openHour) {
  clearInterval(timer)
  last?.observer?.disconnect()
  const panel=root.querySelector('.heatPanel')
  if (!panel) { last=null; return }
  const previous=last?.scope===scope?last:null
  const grid=panel.querySelector('.heatGrid')
  const scroll=panel.querySelector('.heatScroll')
  const range=panel.querySelector('input')
  const player=panel.querySelector('.heatPlay')
  const info=panel.querySelector('.heatSummary')
  const buckets=new Map(data.hours.map(h=>[h.timestamp,h]))
  const state=last={scope,buckets,metric:last?.metric||'total',stamp:previous?.stamp}
  let slots, cells, index, peak, selected, playing=false
  let positioned=previous?.playing||false

  function playback(enabled) {
    clearInterval(timer)
    playing=state.playing=enabled
    grid.classList.toggle('playing',enabled)
    player.innerHTML=icon(enabled?'pause':'run',15)+t(enabled?'heatPause':'heatPlay')
    if (enabled) timer=setInterval(()=>{
      if (!panel.isConnected) return clearInterval(timer)
      if (document.hidden || document.querySelector('dialog[open]')) return
      if (index+1<slots.length) seek(index+1,true)
      if (index===slots.length-1) playback(false)
    },1300)
  }
  function seek(i,follow=false,preview=false) {
    const h=slots[i]
    if (!h) return
    const cell=cells[i]
    if (!preview) {
      if (cells[index]) cells[index].tabIndex=-1
      cell.tabIndex=0
      state.stamp=h.timestamp
      index=i
      range.value=i
      range.style.setProperty('--played',(slots.length>1?100*i/(slots.length-1):0)+'%')
      range.setAttribute('aria-valuetext',hourLabel(h.timestamp)+' UTC · '+summary(h))
    }
    selected?.classList.remove('current')
    selected=cell
    cell.classList.add('current')
    const badge=h===peak?t('heatPeak'):i===slots.length-1?t('heatLatest'):''
    info.innerHTML=`<strong>${badge?'<em>'+badge+'</em>':''}${hourLabel(h.timestamp)}</strong><span>${summary(h)}</span>`
    if (!follow) return
    // Move only the internal scrollport so replay cannot pull the page away.
    if (cell.offsetTop<scroll.scrollTop+32 || cell.offsetTop+cell.offsetHeight>scroll.scrollTop+scroll.clientHeight)
      scroll.scrollTop=cell.offsetTop-scroll.clientHeight/2
    if (cell.offsetLeft<scroll.scrollLeft+52 || cell.offsetLeft+cell.offsetWidth>scroll.scrollLeft+scroll.clientWidth)
      scroll.scrollLeft=cell.offsetLeft-scroll.clientWidth/2
  }
  function draw(metric,initial=false) {
    state.metric=panel.dataset.heat=metric
    panel.querySelectorAll('[data-metric]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.metric===metric)))
    slots=data.hours.filter(h=>h[metric]>0)
    const byHour=new Map(slots.map((h,i)=>[h.timestamp,i]))
    peak=slots.reduce((p,h)=>!p||h[metric]>=p[metric]?h:p,null)
    const max=peak?.[metric]||0
    const header=Array.from({length:24},(_,h)=>`<span class="heatAxis">${pad(h)}</span>`).join('')
    const now=Date.now()/1000
    grid.innerHTML='<span class="heatAxis heatDate">UTC</span>'+header+data.trend.map(day=>{
      const cells=Array.from({length:24},(_,i)=>{
        const stamp=day.timestamp+i*3600
        const h=buckets.get(stamp)
        const n=h?.[metric]||0
        if (!n) return `<span aria-hidden="true" class="heatCell ${stamp>now?'future':''}"></span>`
        const level=Math.ceil(Math.sqrt(n/max)*5)
        const label=hourLabel(stamp)+' UTC · '+summary(h)
        const changed=initial&&previous&&previous.buckets.get(stamp)?.[metric]!==n
        return `<button type="button" tabindex="-1" data-hour="${stamp}" data-index="${byHour.get(stamp)}"
          aria-label="${label}" class="heatCell tone${level}${changed?' updated':''}"
          style="--level:${level*19}%;--delay:${i*14}ms">${fmt(n)}</button>`
      }).join('')
      return `<span class="heatDate">${date(day.timestamp)}</span>${cells}`
    }).join('')
    panel.querySelector('.heatLegend').innerHTML=max?`0 ${[0,1,2,3,4,5].map(i=>`<i style="--level:${19*i}%"></i>`).join('')} ${fmt(max)}`:''
    cells=grid.querySelectorAll('[data-hour]')
    range.style.removeProperty('--played')
    range.max=Math.max(0,slots.length-1)
    range.disabled=player.disabled=slots.length<2
    range.removeAttribute('aria-valuetext')
    index=byHour.get(state.stamp)??slots.indexOf(peak)
    playback(!!(initial&&previous?.playing&&slots.length>1&&index<slots.length-1))
    if (peak) seek(index,true)
    else {
      info.textContent=t('heatEmpty')
      scroll.scrollTop=scroll.scrollHeight
    }
  }
  panel.querySelector('.heatModes').onclick=e=>{
    const metric=e.target.closest('[data-metric]')?.dataset.metric
    if (!metric || metric===state.metric) return
    state.stamp=undefined
    positioned=false
    draw(metric)
  }
  player.onclick=()=>{
    if (playing) return playback(false)
    if (!positioned || index===slots.length-1) seek(0,true)
    positioned=true
    playback(true)
  }
  range.oninput=()=>{positioned=true;playback(false);seek(Number(range.value),true)}
  grid.onkeydown=e=>{
    const next={ArrowRight:index+1,ArrowLeft:index-1,Home:0,End:cells.length-1}[e.key]
    if (Number.isInteger(next)) {
      e.preventDefault()
      cells[next]?.focus({preventScroll:true})
    }
  }
  grid.onpointerover=e=>{
    const cell=e.target.closest('[data-hour]')
    if (cell && !playing && e.pointerType!=='touch') seek(Number(cell.dataset.index),false,true)
  }
  grid.onpointerleave=()=>{if(!playing) seek(index)}
  grid.addEventListener('focusin',e=>{
    if (e.target.dataset.hour) {
      positioned=true
      playback(false)
      seek(Number(e.target.dataset.index),true)
    }
  })
  grid.onclick=e=>{
    const cell=e.target.closest('[data-hour]')
    if (!cell) return
    playback(false)
    seek(Number(cell.dataset.index))
    openHour(state.stamp,state.metric)
  }
  draw(state.metric,true)
  state.observer=new ResizeObserver(()=>seek(index,true))
  state.observer.observe(scroll)
}
