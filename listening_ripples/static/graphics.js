import {t,lang} from './i18n.js'

const paths = {
  check:'M4 12l5 5L20 6',
  heat:'M12 3c1 5-5 6-4 11-2-1-3-3-3-4-3 7 1 11 7 11s10-6 6-13c0 2-1 3-2 4 1-4-1-7-4-9Z',
  pause:'M8 5v14M16 5v14',
  map:'M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2ZM9 3v16m6-14v16',
  info:'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0M12 11v5m0-9v.3',
  external:'M6 18 18 6M7 6h11v11',
  down:'M6 9l6 6 6-6',
  sun:'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
  moon:'M20.5 14A9 9 0 0 1 10 3.5 9 9 0 1 0 20.5 14Z',
  timer:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
  radio:'M14 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M8 7a7 7 0 0 0 0 10m8-10a7 7 0 0 1 0 10M5 4a11 11 0 0 0 0 16M19 4a11 11 0 0 1 0 16',
  circle:'M21 12a9 9 0 1 1-9-9v9ZM16 2.5v5.6h5.6a9 9 0 0 0-5.6-5.6Z',
  embedding:'M10 5a2 2 0 1 0 4 0 2 2 0 1 0-4 0M3 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0M17 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0M11 7l-5 9m7-9 5 9M7 18h10',
  model:'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  file:'M14 3H5v18h14V8L14 3v5h5M9 12h6m-6 4h6',
  user:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0',
  preferences: 'M3 5h10m4 0h4M3 12h4m4 0h10M3 19h10m4 0h4M17 5a2 2 0 1 1-4 0a2 2 0 0 1 4 0M11 12a2 2 0 1 1-4 0a2 2 0 0 1 4 0M17 19a2 2 0 1 1-4 0a2 2 0 0 1 4 0',
  lock: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3',
  overview: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  inbox: 'M18 8a6 6 0 0 0-12 0c0 6-3 7-3 9h18c0-2-3-3-3-9M10 21h4',
  sources: 'M3 6a9 3 0 1 0 18 0a9 3 0 1 0-18 0v12a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0',
  plus: 'M5 12h14M12 5v14', close: 'M6 6l12 12M6 18L18 6',
  refresh:'M21 11A9 9 0 0 0 5 6L3 9m0-6v6h6M3 13a9 9 0 0 0 16 5l2-3m0 6v-6h-6',
  run:'M6 4l13 8-13 8Z', report:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  import:'M12 15V3m-5 5 5-5 5 5M4 15v5h16v-5',
  print:'M6 9V3h12v6M6 17H3V9h18v8h-3M6 14h12v7H6zM17 11h1',
  edit:'M3 6h5m4 0h9M3 18h10m4 0h4M12 6a2 2 0 1 1-4 0a2 2 0 1 1 4 0M17 18a2 2 0 1 1-4 0a2 2 0 1 1 4 0',
  logout:'M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5', menu:'M3 5h18M3 12h18M3 19h18',
  total:'M2 12h5l3-9 4 18 3-9h5', posRate:'M3 17l6-6 4 4 8-9m-7 0h7v7',
  negRate:'M3 7l6 6 4-4 8 9m-7 0h7v-7', unread:'M12 3 2 20h20ZM12 9v4m0 3v.2',
  globe:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M3 12h18M12 3q-8 9 0 18 8-9 0-18',
  prev:'M14 6l-6 6 6 6', nextPage:'M10 6l6 6-6 6', arrow:'M5 12h14m-6-6 6 6-6 6',
  folder:'M3 6h7l2 2h9v12H3ZM12 11v6m-3-3h6',
}
export function icon(name, size = 18) {
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`
}


// The same waveform motif is used on sign-in and behind the monitor title.
export function waves() {
  // Move three ribbons as units, keeping their individual paths static.
  const ribbon = band => Array.from({length:14},(_,i)=>{
    const f=(band*14+i)/41
    const d=`M-65 ${151-62*f} C 153 ${181-153*f} 191 ${7+210*f} 363 ${87+40*f}
      S 561 ${212-270*f} 748 ${106-40*f} S 905 ${23+188*f} 1065 ${91-54*f}`
    return `<path d="${d}" opacity="${.36+.54*Math.sin(f*Math.PI)}" ${i%4?'stroke-dasharray="1.2 3.6"':''}/>`
  }).join('')
  return `<svg class="waves" viewBox="0 0 1000 210" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="ocean" gradientUnits="userSpaceOnUse" x2="1000">
      <stop stop-color="var(--end)"/><stop offset=".32" stop-color="var(--start)"/>
      <stop offset=".68" stop-color="var(--series0)"/><stop offset="1" stop-color="var(--start)"/>
    </linearGradient></defs>
    <g stroke="url(#ocean)" fill="none" stroke-width="1.15" stroke-linecap="round">
      ${[0,1,2].map(n=>`<g class="ribbon">${ribbon(n)}</g>`).join('')}
    </g></svg>`
}

const sum = d => d.negative + d.positive + d.neutral
const fmt = n => n.toLocaleString(lang)
const daysAt = d => new Date(d.timestamp*1000).toISOString().slice(5,10).replace('-', '/')

// Piecewise cubic curves pass through the observations without overshooting extrema.
function curve(values,scale) {
  const y = values.map(n=>100-100*n/scale)
  const slope = y.map((v,i)=>{
    const a=v-y[i-1], b=y[i+1]-v
    if (!i) return b
    if (i===y.length-1) return a
    return a*b>0 ? 2*a*b/(a+b) : 0
  })
  const dx=100/(y.length-1)
  let d=`M0 ${y[0]}`
  for(let i=1;i<y.length;i++) {
    d+=`C${(i-2/3)*dx} ${y[i-1]+slope[i-1]/3} ${(i-1/3)*dx} ${y[i]-slope[i]/3} ${i*dx} ${y[i]}`
  }
  return d
}

function spark(series,id) {
  const high=Math.max(...series)||1
  const path=curve(series,high)
  return `<svg class="spark" viewBox="0 -8 100 113" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="${id}Fade" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".31"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>
    <path d="${path} L100 105H0Z" fill="url(#${id}Fade)"/>
    <path d="${path}" stroke="currentColor" stroke-width="1.65" vector-effect="non-scaling-stroke" fill="none"/></svg>`
}

function metrics({total,unread,alerts,trend}) {
  const ratio = key => total ? (100*trend.reduce((n,d)=>n+d[key],0)/total).toFixed(1)+'<em>%</em>' : '—'
  const shares = key => trend.map(d=>d[key]/(sum(d)||1))
  const columns = [
    ['total',fmt(total),spark(trend.map(sum),'total')],
    ['posRate',ratio('positive'),spark(shares('positive'),'pos')],
    ['negRate',ratio('negative'),spark(shares('negative'),'neg')],
    ['unread',fmt(unread),`<span class="meter" title="${t('allAlerts')} · ${alerts}">
      ${Array.from({length:13},(_,n)=>`<i style="height:${24+n*6}%;--delay:${n*28}ms" class="${n<Math.round(13*unread/(alerts||1))?'filled':''}"></i>`).join('')}</span>`]
  ]
  return `<section class="metrics">${columns.map(([key,value,graph])=>
    `<div class="metric ${key}">
       <div>${icon(key,16)}${t(key)}</div><strong>${value}</strong>${graph}
    </div>`).join('')}</section>`
}

function distribution({total,sources},platforms) {
  let start=0
  const gap = Object.values(sources).filter(Boolean).length>1?1.3:0
  const slices=platforms.map((k,i)=>{
    const fraction=100*(sources[k]||0)/(total||1)
    const size=Math.max(fraction-gap, fraction*.6)
    const circle=`<circle data-series="${i}" cx="100" cy="100" r="79" pathLength="100" stroke="var(--series${i})"
      stroke-dasharray="${size} ${100-size}" stroke-dashoffset="${-start-(fraction-size)/2}"/>`
    start+=fraction
    return fraction ? circle : ''
  }).join('')
  const key=platforms.map((k,i)=>`<div class="sourceKey" data-series="${i}"><i style="background:var(--series${i})"></i>${t(k)}
    <b>${fmt(sources[k]||0)}</b><span>${total?(100*(sources[k]||0)/total).toFixed(1)+'%':'—'}</span></div>`).join('')
  return `<article class="distribution">
    <h3>${icon('circle')}${t('distribution')}</h3>
    <div class="donut"><div class="ring">
      <svg viewBox="0 0 200 200" aria-hidden="true" fill="none" transform="rotate(-90)">
        <circle cx="100" cy="100" r="95" stroke="var(--ticks)" stroke-width="4" pathLength="200" stroke-dasharray=".34 1.66"/>
        <g stroke-width="17"><circle cx="100" cy="100" r="79" stroke="var(--track)"/>${slices}</g>
        <circle cx="100" cy="100" r="62" stroke="var(--hairline)" stroke-width="1"/>
      </svg>
      <div><strong>${fmt(total)}</strong>${t('volume')}</div></div>
      <div class="sourceKeys">${key}</div></div>
  </article>`
}

function plot(trend) {
  const scale=Math.ceil(Math.max(...trend.map(sum),4)/4)*4
  const layer = (fn,key) => {
    const d=curve(trend.map(fn),scale)
    const stroke=key==='accent'?'url(#volumeLine)':'var(--red)'
    return `<path d="${d} L100 100H0Z" fill="url(#${key}Gradient)"/>
      <path d="${d}" stroke="${stroke}" fill="none" stroke-linejoin="round" vector-effect="non-scaling-stroke" stroke-width="2.3"/>`
  }
  const labels = new Set(Array.from({length:7},(_,i)=>Math.round(i*(trend.length-1)/6)))
  const x = i=>100*i/(trend.length-1)
  const gradient = (key,alpha)=>`<linearGradient id="${key}Gradient" x2="0" y2="1">
    <stop stop-color="var(--${key})" stop-opacity="${alpha}"/><stop offset="1" stop-color="var(--${key})" stop-opacity=".008"/></linearGradient>`
  return `<article class="timeline">
    <div class="panelHead"><h3>${icon('total')}${t('trend')}</h3>
      <div class="legend"><i></i>${t('volume')}<i></i>${t('negative')}</div></div>
    <div class="plot ${trend.length>14?'dense':''}">
      ${[0,1,2,3,4].map(i=>`<div class="gridLine" style="bottom:${i*25}%"><span>${fmt(i*scale/4)}</span></div>`).join('')}
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="${t('trend')}">
        <defs>${gradient('accent',.21)}${gradient('red',.14)}
          <linearGradient id="volumeLine" gradientUnits="userSpaceOnUse" x2="100">
            <stop stop-color="var(--lineStart)"/><stop offset="1" stop-color="var(--accent)"/>
          </linearGradient>
        </defs>
        ${layer(sum,'accent')}${layer(d=>d.negative,'red')}
      </svg>
      <div class="dates">${[...labels].map(i=>`<span style="left:${x(i)}%">${daysAt(trend[i])}</span>`).join('')}</div>
      ${trend.map((d,i)=>`<div class="point" style="--x:${x(i)}%;--delay:${x(i)*5}ms;width:${100/(trend.length-1)}%">
        <b style="bottom:${100*sum(d)/scale}%"></b>
        <b style="bottom:${100*d.negative/scale}%"></b>
        <aside style="${i>trend.length/2?'right':'left'}:50%">${daysAt(d)}<br>${t('volume')}　${sum(d)}<br>${t('negative')}　${d.negative}</aside>
      </div>`).join('')}
    </div></article>`
}

export function charts(data,platforms) {
  return `${metrics(data)}<section class="charts">${plot(data.trend)}${distribution(data,platforms)}</section>`
}
